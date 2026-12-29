"""
Service Fase 5 — Geração do Parecer Técnico Final.

Responsabilidades:
1. Montar contexto completo (admissibilidade + teses + RAG)
2. Gerar parecer via Anthropic (Claude)
3. Salvar parecer e avançar para AUDITORIA
"""

import concurrent.futures
import logging
import re

from django.db import transaction

from pareceres.estado import FaseProcesso
from pareceres.models import Parecer, log_audit
from . import ServiceResult
from .falhas import MSG_BASE_NORMATIVA_FORA, resultado_util

_log = logging.getLogger(__name__)


def _run_in_thread(fn, *args):
    """Executa `fn` numa thread worker e fecha as conexões de BD que ela abriu.

    As conexões do Django são thread-local: cada thread do executor abre as suas
    próprias e precisa fechá-las ao terminar, senão vazam. Fechar a partir da
    thread principal (com close_old_connections) seria errado — derrubaria a
    conexão da própria requisição/transação (quebra dentro de TestCase).
    """
    from django.db import connections
    try:
        return fn(*args)
    finally:
        connections.close_all()

# Regex para localizar a seção "PRESCRIÇÃO E DECADÊNCIA" no parecer
_RE_PRESCRICAO_SECTION = re.compile(
    r'(\*{0,2}PRESCRI[ÇC][ÃA]O E DECAD[ÊE]NCIA\*{0,2})'  # título (com ou sem negrito/acentos)
    r'([\s\S]*?)'                                            # conteúdo da seção
    r'(?=\*{0,2}(?:MATERIALIDADE|GARANTIAS|PARECER FINAL|VOTO)\*{0,2})',  # próxima seção
    re.IGNORECASE,
)


def _inject_deterministic_prescricao(parecer_text: str, texto_deterministico: str) -> str:
    """Substitui a seção PRESCRIÇÃO E DECADÊNCIA do LLM pelo texto determinístico."""
    match = _RE_PRESCRICAO_SECTION.search(parecer_text)
    if not match:
        _log.warning("[PARECER] Seção PRESCRIÇÃO E DECADÊNCIA não encontrada para injeção")
        return parecer_text

    titulo = match.group(1)
    replacement = f"{titulo}\n\n{texto_deterministico}\n\n"
    result = parecer_text[:match.start()] + replacement + parecer_text[match.end():]
    _log.info("[PARECER] Seção PRESCRIÇÃO E DECADÊNCIA substituída pelo texto determinístico")
    return result


# O cabeçalho do parecer vai do início até a primeira destas linhas.
_RE_FIM_CABECALHO = re.compile(
    r'^[\s*#_>-]*(?:RESULTADO|EMENTA|RELAT[ÓO]RIO|FUNDAMENTA[ÇC][ÃA]O)\b', re.IGNORECASE)
_RE_LINHA_TITULO = re.compile(r'^[\s*#_>-]*PARECER JARI\b', re.IGNORECASE)
_RE_LINHA_RECORRENTE = re.compile(r'^[\s*#_>-]*RECORRENTE[\s*_]*:', re.IGNORECASE)

# Número do processo escrito pela IA: rótulo e valor. O valor para no próximo campo,
# para não levar junto o que estiver na mesma linha.
_RE_NUMERO_DA_IA = re.compile(
    r'^[\s*#_>-]*'
    r'(?:PROCESSO(?:\s+ADMINISTRATIVO)?|N[ÚU]MERO\s+DO\s+PROCESSO|PA)(?:\s*\(PA\))?'
    r'(?:(?:\s*N[º°o.]+)?[\s*_]*:|\s*N[º°])[\s*_]*'
    r'[^|\n]*?[\s*_]*'
    r'(?=$|\||\**\s*(?:SGPE|RECORRENTE|RELATOR|DATA DA SESS[ÃA]O|AUTO[^:|]*)[\s*_]*:)',
    re.IGNORECASE,
)


def _inserir_numero_processo(texto: str, numero: str) -> str:
    """Põe a linha PROCESSO no cabeçalho do parecer, antes de RECORRENTE.

    O número vem sempre do banco: o que a IA tiver escrito nessa linha é descartado, e
    sem número no banco não fica linha nenhuma. O corpo do parecer nunca é alterado.
    Sem cabeçalho reconhecível, o texto volta como veio e a auditoria acusa a falta.
    """
    linhas = texto.split("\n")
    fim = next((i for i, linha in enumerate(linhas) if _RE_FIM_CABECALHO.match(linha)), None)
    cabecalho = linhas[:fim] if fim is not None else []
    if not any(_RE_LINHA_TITULO.match(li) or _RE_LINHA_RECORRENTE.match(li) for li in cabecalho):
        if numero:
            _log.warning("[PARECER] Cabeçalho não reconhecido — número do processo não inserido")
        return texto

    limpo = []
    for linha in cabecalho:
        achado = _RE_NUMERO_DA_IA.match(linha)
        if not achado:
            limpo.append(linha)
            continue
        resto = linha[achado.end():].lstrip(" |")
        if resto:
            limpo.append(resto)
        elif limpo and not limpo[-1].strip():
            limpo.pop()  # a linha removida não deixa parágrafo vazio em dobro

    if numero:
        pos = next((i for i, li in enumerate(limpo) if _RE_LINHA_RECORRENTE.match(li)), None)
        if pos is None:
            pos = next(i for i, li in enumerate(limpo) if _RE_LINHA_TITULO.match(li)) + 1
            limpo[pos:pos] = [f"**PROCESSO:** {numero}"]
        else:
            # Mesmo estilo da linha RECORRENTE: negrito, quebra no fim e linha em branco.
            modelo = limpo[pos]
            rotulo = "**PROCESSO:**" if "**" in modelo else "PROCESSO:"
            quebra = modelo[len(modelo.rstrip()):]
            nova = [f"{rotulo} {numero}{quebra}"]
            if any(li.strip() for li in limpo[pos + 1:]) and not limpo[pos + 1].strip():
                nova.append("")
            limpo[pos:pos] = nova

    return "\n".join(limpo + linhas[fim:])


def _trunc(texto: str, max_chars: int) -> str:
    if not texto or len(texto) <= max_chars:
        return texto or ""
    return texto[:max_chars] + f"\n... [truncado: {len(texto) - max_chars} chars omitidos]"


def determinar_resultado(adm, teses) -> str:
    """Resultado final, DETERMINÍSTICO pelas flags do julgador.

    DEFERIDO se prescrição (punitiva, trienal, bienal) ou decadência SIM, ou se
    ao menos uma tese foi acolhida na Fase 4. Intempestivo sem prescrição nem
    decadência é NAO_CONHECIDO. INDEFERIDO nos demais casos.
    """
    if any([
        adm.flag_prescricao_punitiva,
        adm.flag_prescricao_intercorrente,
        adm.flag_prescricao_intercorrente_bienal,
        adm.flag_decadencia,
    ]):
        return "DEFERIDO"
    if adm.flag_tempestivo is False:
        return "NAO_CONHECIDO"
    if teses and any(t.acolhida for t in teses):
        return "DEFERIDO"
    return "INDEFERIDO"


def execute(processo) -> ServiceResult:
    """
    Gera o parecer técnico final.

    Pré-condição: processo na fase PARECER ou PARECER_GERANDO.
    Pós-condição: Parecer criado, processo na fase AUDITORIA.
    """
    import time as _time
    from core.services.jari import jari_do_usuario
    from pareceres.integrations.anthropic import AnthropicClient, SONNET_MODEL
    from pareceres.integrations.vertex import VertexRAGClient
    from pareceres.integrations.perplexity import PerplexityClient
    from pareceres.prompts.phase_5 import (
        INSTRUCAO_DECISOES_TESES,
        INSTRUCAO_TESES_RESUMIDAS,
        build_system_instruction,
    )

    _log.info("[PARECER] START processo=%s", processo.id)
    t0 = _time.time()

    # Avançar para PARECER_GERANDO se ainda não está
    if processo.fase == FaseProcesso.PARECER:
        processo.avancar_fase(FaseProcesso.PARECER_GERANDO)

    # Buscar dados das fases anteriores
    try:
        adm = processo.admissibilidade
    except Exception:
        return ServiceResult.falha("Admissibilidade não encontrada.")

    teses = list(processo.teses.order_by("ordem"))

    # Determinar a tese e o resultado esperado
    _rota = adm.rota
    if _rota in ("A", "B", "C"):
        # Mérito prejudicado
        motivos = []
        if adm.flag_prescricao_punitiva:
            motivos.append("PRESCRIÇÃO PUNITIVA")
        if adm.flag_prescricao_intercorrente:
            motivos.append("PRESCRIÇÃO INTERCORRENTE TRIENAL")
        if adm.flag_prescricao_intercorrente_bienal:
            motivos.append("PRESCRIÇÃO INTERCORRENTE BIENAL")
        if adm.flag_decadencia:
            motivos.append("DECADÊNCIA")
        if adm.flag_tempestivo is False:
            motivos.append("INTEMPESTIVIDADE")
        tese_texto = f"MÉRITO PREJUDICADO ({' / '.join(motivos)})."
        vertex_result = "Não aplicável."
        perplexity_result = "Não aplicável por ausência de mérito."
    else:
        # Rota D — mérito com teses
        tese_texto = "\n".join(f"Tese {t.ordem}: {t.titulo}" for t in teses) if teses else "Sem teses."
        vertex_result = teses[0].vertex_resultado if teses else ""
        perplexity_result = teses[0].perplexity_resultado if teses else ""
        # Processos antigos podem ter guardado a frase de indisponibilidade
        # como se fosse resultado: descarta e busca de novo.
        if not resultado_util(vertex_result):
            vertex_result = ""
        if not resultado_util(perplexity_result):
            perplexity_result = ""

        # Buscar RAG se ainda não temos
        if not vertex_result or not perplexity_result:
            vertex = VertexRAGClient()
            perplexity = PerplexityClient()
            executor = concurrent.futures.ThreadPoolExecutor(max_workers=2)
            try:
                v_future = executor.submit(_run_in_thread, vertex.search, processo, tese_texto) if not vertex_result else None
                p_future = executor.submit(_run_in_thread, perplexity.search_tese, processo, tese_texto) if not perplexity_result else None

                if v_future:
                    try:
                        vertex_result = v_future.result(timeout=90)
                    except Exception as e:
                        _log.error("[PARECER] Base normativa erro/timeout: %s — processo=%s", e, processo.id)
                        vertex_result = ""
                if p_future:
                    try:
                        perplexity_result = p_future.result(timeout=90)
                    except Exception as e:
                        _log.warning("[PARECER] Jurisprudência erro/timeout: %s — processo=%s", e, processo.id)
                        perplexity_result = ""
            finally:
                executor.shutdown(wait=False)

            if not resultado_util(vertex_result):
                vertex_result = ""
            if not resultado_util(perplexity_result):
                perplexity_result = ""

        # Com tese de mérito a analisar e sem base normativa, o parecer não é
        # gerado: a spec manda pausar e avisar o julgador.
        if teses and not vertex_result:
            _log.error("[PARECER] Base normativa sem resposta — processo=%s", processo.id)
            processo.fase = FaseProcesso.PARECER
            processo.save(update_fields=["fase"])
            return ServiceResult.falha(MSG_BASE_NORMATIVA_FORA)

    # Buscar análise de teses (se existir)
    # Todas as teses, não só a primeira: sem isto o parecer escrevia sobre as
    # teses 2 em diante conhecendo apenas o título delas.
    analise_tese_texto = "\n\n".join(
        t.fundamentacao.strip() for t in teses if (t.fundamentacao or "").strip()
    )

    # Nome do relator (usuário logado)
    relator_name = ""
    try:
        profile = processo.user.profile
        relator_name = profile.user.get_full_name() or profile.user.username
    except Exception:
        relator_name = processo.user.get_full_name() or processo.user.username

    system_instruction = build_system_instruction(relator_name, jari_do_usuario(processo.user))

    # ── Flags efetivas (julgador prevalece sobre automático) ────────────
    _flags_txt = (
        f"- Tempestividade: {'TEMPESTIVO' if adm.flag_tempestivo else 'INTEMPESTIVO'}\n"
        f"- Prescrição Punitiva: {'SIM' if adm.flag_prescricao_punitiva else 'NÃO'}\n"
        f"- Prescrição Intercorrente Trienal: {'SIM' if adm.flag_prescricao_intercorrente else 'NÃO'}\n"
        f"- Prescrição Intercorrente Bienal: {'SIM' if adm.flag_prescricao_intercorrente_bienal else 'NÃO'}\n"
        f"- Decadência: {'SIM' if adm.flag_decadencia else 'NÃO'}\n"
    )

    # ── Texto determinístico de Prescrição e Decadência (Fase 3) ────────
    _texto_prescricao = ""
    if adm.fundamentacoes and adm.fundamentacoes.get("texto_prescricao_decadencia"):
        _texto_prescricao = adm.fundamentacoes["texto_prescricao_decadencia"]

    # ── Resultado e forma da seção de teses ─────────────────────────────
    resultado_final = determinar_resultado(adm, teses)
    _bloco_teses = ""
    if _rota == "D" and teses:
        _decisoes = "\n".join(
            f"- Tese {t.ordem} ({t.titulo}): {'ACOLHIDA' if t.acolhida else 'NÃO ACOLHIDA'}"
            for t in teses
        )
        _bloco_teses = INSTRUCAO_DECISOES_TESES.format(
            decisoes=_decisoes, resultado=resultado_final
        ) + "\n\n"
        if resultado_final == "INDEFERIDO":
            _bloco_teses += f"{INSTRUCAO_TESES_RESUMIDAS}\n\n"

    # ── Montar prompt ─────────────────────────────────────────────────────
    prompt_user = (
        f"DADOS DO PROCESSO:\n"
        f"PA: {processo.pa}\n"
        f"SGPE: {processo.sgpe}\n"
        f"Recorrente: {processo.recorrente}\n"
        f"Data da Sessão: {processo.data_sessao.strftime('%d/%m/%Y') if processo.data_sessao else 'N/A'}\n"
        f"Relator: {relator_name}\n\n"
        f"FLAGS DO JULGADOR (resultado escolhido — PREVALECEM sobre qualquer cálculo automático):\n"
        f"{_flags_txt}\n"
        f"ROTA: {_rota}\n\n"
        f"ADMISSIBILIDADE (análise técnica de referência):\n{_trunc(adm.texto_resultado, 10_000)}\n\n"
        f"SEÇÃO PRESCRIÇÃO E DECADÊNCIA (TEXTO PRONTO — COPIE IPSIS LITERIS, NÃO ALTERE):\n"
        f"{_texto_prescricao}\n\n"
        f"TESE DA DEFESA:\n{_trunc(tese_texto, 3_000)}\n\n"
        f"ANÁLISE DE TESES:\n{_trunc(analise_tese_texto, 12_000)}\n\n"
        f"RESULTADO RAG NORMATIVO (Vertex):\n{_trunc(vertex_result, 6_000) or 'Não disponível.'}\n\n"
        f"PESQUISA JURISPRUDENCIAL (Perplexity):\n{_trunc(perplexity_result, 6_000) or 'Não disponível.'}\n\n"
        f"{_bloco_teses}"
        f"Gere o PARECER TÉCNICO FINAL conforme as regras do SYSTEM."
    )

    # ── Geração: Anthropic (primário) com fallback Gemini (#8) ──────────────
    from pareceres.services.llm import chamar_com_fallback

    def _anthropic_parecer():
        return AnthropicClient().generate_text(
            processo, prompt_user, system_prompt=system_instruction,
            max_tokens=8192, temperature=0.3, fase_label="Parecer F5",
        )

    def _gemini_parecer():
        import time as _tp
        from pareceres.integrations.gemini import GeminiClient
        g = GeminiClient()
        _t0g = _tp.time()
        resp, model_used = g.generate(
            model="gemini-2.5-flash", contents=[prompt_user],
            config={"temperature": 0.3, "max_output_tokens": 8192,
                    "system_instruction": system_instruction},
            timeout_per_call=120,
            processo=processo, etapa="Parecer F5 (fallback)",
        )
        g.log_usage(processo, resp, "Parecer F5 (fallback)", model_used, _t0g)
        return (resp.text or "").strip() or None

    parecer_text = chamar_com_fallback(
        _anthropic_parecer, _gemini_parecer, label=f"parecer processo={processo.id}",
        etapa="Parecer F5", provedor_primario="Anthropic",
        provedor_secundario="Gemini", processo=processo,
    )

    if not parecer_text:
        _log.error("[PARECER] Anthropic e Gemini falharam — processo=%s", processo.id)
        processo.fase = FaseProcesso.PARECER
        processo.save(update_fields=["fase"])
        return ServiceResult.falha("Erro ao gerar parecer: LLMs indisponíveis.")

    parecer_text = parecer_text.strip()

    # ── Pós-processamento: forçar texto determinístico na seção Prescrição ──
    if _texto_prescricao:
        parecer_text = _inject_deterministic_prescricao(parecer_text, _texto_prescricao)

    if not parecer_text or len(parecer_text) < 200:
        processo.fase = FaseProcesso.PARECER
        processo.save(update_fields=["fase"])
        return ServiceResult.falha("Parecer gerado está vazio ou muito curto.")

    # ── Extrair Dossiê de Fontes (se presente) ────────────────────────────
    dossie = ""
    match_start = re.search(r'\*?\*?\*?DOSSIE_START\*?\*?\*?', parecer_text)
    match_end = re.search(r'\*?\*?\*?DOSSIE_END\*?\*?\*?', parecer_text)
    if match_start and match_end:
        dossie = parecer_text[match_start.end():match_end.start()].strip()
        parecer_text = parecer_text[:match_start.start()].rstrip().rstrip("-").rstrip()

    parecer_text = _inserir_numero_processo(parecer_text, processo.pa.strip())

    processo.resultado_final = resultado_final

    # Texto do parecer, resultado e fase entram juntos ou não entram.
    with transaction.atomic():
        parecer_obj, _ = Parecer.objects.get_or_create(processo=processo)
        parecer_obj.texto_ia = parecer_text
        parecer_obj.provider = "Anthropic"
        parecer_obj.save()

        processo.fase = FaseProcesso.AUDITORIA
        processo.save(update_fields=["fase", "resultado_final"])

    log_audit("fase", processo=processo, fase="parecer_gerado", dados={
        "provider": "Anthropic",
        "model": SONNET_MODEL,
        "chars": len(parecer_text),
        "rota": _rota,
        "latency_s": round(_time.time() - t0, 1),
    })

    _log.info("[PARECER] OK processo=%s chars=%d rota=%s %.1fs",
              processo.id, len(parecer_text), _rota, _time.time() - t0)
    return ServiceResult.sucesso(
        "Parecer gerado.",
        texto=parecer_text,
        dossie=dossie,
        rota=_rota,
    )
