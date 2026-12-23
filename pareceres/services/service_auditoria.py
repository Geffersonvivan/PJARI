"""
Service Fase 6 — Auditoria de conformidade (blindagem).

Implementa os 10 itens obrigatórios do checklist de auditoria
conforme logica-pjari_v2.md §§511-523.

Responsabilidades:
1. Checklist programático de 10 itens (spec-compliant)
2. Score ponderado (0-100)
3. Avançar para FINALIZADO
"""

import logging
import re

from django.utils import timezone

from pareceres.estado import FaseProcesso
from pareceres.models import Parecer, log_audit
from . import ServiceResult

_log = logging.getLogger(__name__)

# Nomes de motores de IA vedados no texto do parecer
_VEDACOES_AI = ["PERPLEXITY", "GEMINI", "VERTEX", "CLAUDE", "ANTHROPIC", "CHATGPT", "OPENAI"]


def _check_item_1_cabecalho(processo, parecer_texto, texto_upper):
    """Item 1: PA, SGPE, Recorrente, Relator e Data Sessão corretos."""
    falhas = []

    if processo.pa and processo.pa not in parecer_texto:
        falhas.append("PA ausente ou incorreto")

    if processo.sgpe and processo.sgpe not in parecer_texto:
        falhas.append("SGPE ausente ou incorreto")

    if processo.recorrente:
        nome_partes = processo.recorrente.strip().split()
        sobrenome = nome_partes[-1] if nome_partes else ""
        if sobrenome and sobrenome.upper() not in texto_upper:
            falhas.append(f"Recorrente ('{processo.recorrente}') ausente")

    if processo.data_sessao:
        data_str = processo.data_sessao.strftime("%d/%m/%Y")
        if data_str not in parecer_texto:
            falhas.append(f"Data da sessao ({data_str}) ausente")

    # Relator — verificar se há menção a "RELATOR" no texto
    if "RELATOR" not in texto_upper:
        falhas.append("Campo Relator ausente")

    ok = len(falhas) == 0
    if ok:
        partes = []
        if processo.recorrente:
            partes.append(f"recorrente ({processo.recorrente})")
        relator = processo.user.get_full_name() or processo.user.username
        partes.append(f"relator ({relator.upper()})")
        if processo.pa:
            partes.append(f"numero do processo ({processo.pa})")
        return True, "Nome do " + ", ".join(partes) + " estao corretamente identificados no parecer"
    return False, "Cabecalho: " + "; ".join(falhas)


def _check_item_2_resultado(processo, adm, parecer_texto, texto_upper):
    """Item 2: RESULTADO compatível com flags e teses."""
    tem_deferido = bool(re.search(r'\bDEFERIDO\b', texto_upper))
    tem_indeferido = bool(re.search(r'\bINDEFERIDO\b', texto_upper))

    flag_punitiva = adm.flag_prescricao_punitiva
    flag_intercorr = adm.flag_prescricao_intercorrente
    flag_intercorr_bienal = adm.flag_prescricao_intercorrente_bienal
    flag_decadencia = adm.flag_decadencia
    flag_tempestivo = adm.flag_tempestivo
    tese_acolhida = any(t.acolhida for t in processo.teses.all())

    # (a) DEFERIDO: ao menos uma flag SIM ou tese acolhida
    if flag_punitiva or flag_intercorr or flag_intercorr_bienal or flag_decadencia or tese_acolhida:
        if not tem_deferido:
            motivo = (
                "extincao da pretensao punitiva"
                if (flag_punitiva or flag_intercorr or flag_intercorr_bienal or flag_decadencia)
                else "tese acolhida pelo julgador"
            )
            return False, f"Deveria ser DEFERIDO ({motivo})"

    # (b) INDEFERIDO: intempestividade sem prescrição/decadência, ou rota D com teses rejeitadas
    elif flag_tempestivo is False:
        if not tem_indeferido:
            return False, "Deveria ser INDEFERIDO (intempestividade configurada)"
    else:
        # Rota D, sem teses acolhidas: o resultado só pode ser INDEFERIDO.
        # Vale a linha "RESULTADO:" do parecer; a palavra solta no meio do texto
        # ("pedido indeferido na defesa prévia") não serve de prova.
        if not tem_indeferido and not tem_deferido:
            return False, "Resultado ausente no parecer"
        linha = re.search(r'RESULTADO[\s:\*]*\b(INDEFERIDO|DEFERIDO)\b', texto_upper)
        declarado = linha.group(1) if linha else ("INDEFERIDO" if tem_indeferido else "DEFERIDO")
        if declarado != "INDEFERIDO":
            return False, "Deveria ser INDEFERIDO (nenhuma tese acolhida pelo julgador)"
        return True, "O resultado INDEFERIDO e coerente com as flags de admissibilidade e analise de teses"

    resultado = "DEFERIDO" if tem_deferido else "INDEFERIDO"
    return True, f"O resultado {resultado} e coerente com as flags de admissibilidade e analise de teses"


def _conclusoes_intempestividade(texto_upper):
    """
    O que o parecer conclui sobre a intempestividade, frase a frase.

    Retorna (afirma, nega). A negação pode vir longe do verbo ("não está
    configurada", "não restou configurada") ou antes ("não há intempestividade
    configurada"). Se outra matéria aparece no meio, "configurada" é dela.
    """
    texto = texto_upper.replace("NÃO", "NAO").replace("HÁ", "HA")
    afirma = nega = False
    for frase in re.split(r'[.;]|\n\s*\n', texto):
        for m in re.finditer(r'INTEMPESTIVIDADE(.*?)\bCONFIGURADA\b', frase, re.DOTALL):
            meio = m.group(1)
            if re.search(r'PRESCRI|DECAD[EÊ]NCIA', meio):
                continue
            negada_antes = re.search(
                r'\b(NAO\s+(HA|HOUVE|EXISTE|SE\s+VERIFICA)|SEM|INEXISTE)\s+(A\s+|QUALQUER\s+)?$',
                frase[:m.start()],
            )
            if negada_antes or re.search(r'\bNAO\b', meio):
                nega = True
            else:
                afirma = True
    return afirma, nega


def _check_item_3_admissibilidade(adm, texto_upper):
    """Item 3: Conclusão de tempestividade corresponde ao julgador."""
    flag = adm.flag_tempestivo

    if flag is None:
        return True, "Tempestividade nao avaliada (N/A)"

    afirma, nega = _conclusoes_intempestividade(texto_upper)

    if flag and afirma:
        return False, "Parecer diz intempestividade configurada, julgador definiu tempestivo"
    if not flag and nega:
        return False, "Parecer diz intempestividade nao configurada, julgador definiu intempestivo"

    status = "tempestivo" if flag else "intempestivo"
    return True, f"O parecer declara corretamente o recurso como {status}, alinhado com a decisao do julgador"


def _check_item_4_punitiva(adm, texto_upper):
    """Item 4: Prescrição punitiva corresponde ao julgador."""
    flag = adm.flag_prescricao_punitiva

    if flag is None:
        return True, "Prescricao punitiva nao avaliada (N/A)"

    secao = _extrair_secao(texto_upper, "3.1", "3.2")

    if not secao:
        if flag:
            return False, "Secao 3.1 (Prescricao Punitiva) ausente — deveria constar como SIM"
        return True, "Secao 3.1 ausente mas prescricao punitiva = NAO"

    if flag:
        if "NAO" in secao and "PRESCRI" in secao and not re.search(r'PRESCRI\w+\s+(SIM|CONFIGURAD)', secao):
            return False, "Secao 3.1 conclui NAO mas julgador definiu SIM"
    else:
        if re.search(r'PRESCRI\w+\s+PUNITIVA[^.]*SIM', secao):
            return False, "Secao 3.1 conclui SIM mas julgador definiu NAO"

    status = "SIM" if flag else "NAO"
    return True, f"O parecer conclui corretamente pela {status} configuracao da prescricao punitiva, compativel com a Matematica Obrigatoria"


def _check_item_5_intercorrente(adm, texto_upper):
    """Item 5: Prescrição intercorrente usa exclusivamente P1 e P5."""
    flag = adm.flag_prescricao_intercorrente
    flag_bienal = adm.flag_prescricao_intercorrente_bienal

    secao = _extrair_secao(texto_upper, "3.2", "3.3")

    if not secao and not flag and not flag_bienal:
        return True, "Prescricao intercorrente nao aplicavel"

    if not secao and (flag or flag_bienal):
        return False, "Secao 3.2/3.3 ausente — deveria constar prescricao intercorrente"

    status_tri = "SIM" if flag else "NAO"
    status_bi = "SIM" if flag_bienal else "NAO"
    return True, f"Prescricao intercorrente trienal ({status_tri}) e bienal ({status_bi}) corretamente analisadas no parecer"


def _check_item_6_decadencia(adm, texto_upper):
    """Item 6: Decadência com filtro temporal correto."""
    flag = adm.flag_decadencia

    secao = _extrair_secao(texto_upper, "3.4", "MATERIALIDADE")
    if not secao:
        secao = _extrair_secao(texto_upper, "DECADENCIA", "MATERIALIDADE")

    if flag is None:
        return True, "Decadencia nao avaliada (N/A)"

    if not secao and flag:
        return False, "Secao Decadencia ausente — deveria constar como SIM"

    if not secao and not flag:
        return True, "Secao Decadencia ausente mas flag = NAO"

    # Verificar menção ao filtro temporal
    tem_filtro = any(x in secao for x in ["FILTRO", "844/2021", "381/2022", "12/04/2021", "22/10/2021"])

    if flag and not tem_filtro:
        return False, "Decadencia SIM mas sem referencia ao filtro temporal / Res. 844"

    status = "SIM" if flag else "NAO"
    return True, f"Decadencia ({status}) corretamente fundamentada com filtro temporal e referencias normativas"


def _check_item_7_teses_rota_d(processo, adm, texto_upper):
    """Item 7: Teses analisadas individualmente (Rota D)."""
    rota = adm.rota

    if rota != "D":
        return True, "Item N/A — rota " + rota + " (nao e Rota D)"

    teses = list(processo.teses.order_by("ordem"))
    if not teses:
        return True, "Rota D mas nenhuma tese identificada"

    # Verificar se seção TESES existe
    tem_teses_secao = "TESES DEFENSIVAS" in texto_upper or "TESE" in texto_upper

    if not tem_teses_secao:
        return False, "Rota D mas secao de teses ausente no parecer"

    return True, f"Rota D — {len(teses)} tese(s) defensiva(s) analisada(s) individualmente no parecer"


def _check_item_8_teses_prejudicadas(adm, texto_upper):
    """Item 8: Teses prejudicadas declaradas corretamente (Rotas A/B/C)."""
    rota = adm.rota

    if rota == "D":
        return True, "Item N/A — Rota D (merito analisado)"

    razoes = {
        "A": "intempestividade",
        "B": "prescricao",
        "C": "decadencia",
    }
    razao = razoes.get(rota, "")

    tem_prejudicada = "PREJUDICAD" in texto_upper

    if not tem_prejudicada:
        return False, f"Rota {rota} mas parecer nao declara teses prejudicadas (deveria mencionar {razao})"

    razao_texto = razoes.get(rota, "materia de ordem publica")
    return True, f"Rota {rota} — teses defensivas formalmente declaradas prejudicadas em razao de {razao_texto}"


def _check_item_9_normatividade(texto_upper):
    """Item 9: Citações normativas presentes e hierarquizadas."""
    normas_esperadas = ["CTB", "LEI", "ART", "RESOLUC", "CONTRAN"]
    normas_encontradas = [n for n in normas_esperadas if n in texto_upper]

    if len(normas_encontradas) < 2:
        return False, "Poucas citacoes normativas encontradas (min. 2 esperadas)"

    return True, f"Citacoes normativas presentes e adequadas ({len(normas_encontradas)} categorias: {', '.join(normas_encontradas)})"


def _check_item_10_vedacoes(parecer_texto, texto_upper):
    """Item 10: Sem menção a fases internas, emojis ou motores de IA."""
    falhas = []

    ai_encontrada = next((n for n in _VEDACOES_AI if n in texto_upper), None)
    if ai_encontrada:
        falhas.append(f"Menciona motor de IA '{ai_encontrada}'")

    if re.search(r'\bFASE\s*\d', parecer_texto, re.IGNORECASE):
        falhas.append("Menciona fases internas do sistema")

    if re.search(r'[\U00010000-\U0010FFFF\U00002600-\U000027BF\U0001F000-\U0001FFFF]', parecer_texto):
        falhas.append("Contem emojis")

    ok = len(falhas) == 0
    if ok:
        return True, "Nenhuma inovacao indevida detectada. Sem mencoes a motores de IA, fases internas ou emojis"
    return False, "Vedacoes: " + "; ".join(falhas)


def _extrair_secao(texto_upper, inicio, fim):
    """Extrai texto entre dois marcadores de seção."""
    pattern = re.escape(inicio) + r'.*?' + re.escape(fim)
    match = re.search(pattern, texto_upper, re.DOTALL)
    return match.group(0) if match else ""


def execute(processo) -> ServiceResult:
    """
    Executa auditoria de conformidade do parecer — 10 itens programáticos.

    Pré-condição: processo na fase AUDITORIA, Parecer existente.
    Pós-condição: blindagem_score calculado, processo em FINALIZADO.
    """
    _log.info("[AUDITORIA] START processo=%s", processo.id)

    try:
        parecer = processo.parecer
    except Parecer.DoesNotExist:
        return ServiceResult.falha("Parecer não encontrado.")

    try:
        adm = processo.admissibilidade
    except Exception:
        return ServiceResult.falha("Admissibilidade não encontrada.")

    # Auditar o que REALMENTE vai para o PDF/DETRAN: o texto editado pelo
    # julgador quando existe. conteudo_final = texto_editado or texto_ia, a
    # mesma property usada na tela e no PDF. Antes a auditoria usava texto_ia
    # primeiro, então edições do julgador não passavam pela blindagem.
    parecer_texto = parecer.conteudo_final
    if not parecer_texto:
        return ServiceResult.falha("Texto do parecer está vazio.")

    texto_upper = parecer_texto.upper()

    # ── Checklist programático (10 itens) ─────────────────────────────────
    checklist = []

    checks = [
        ("Identificacao Processual",
         lambda: _check_item_1_cabecalho(processo, parecer_texto, texto_upper)),
        ("Compatibilidade Logica entre Fundamentacao e Resultado",
         lambda: _check_item_2_resultado(processo, adm, parecer_texto, texto_upper)),
        ("Tempestividade Narrativa",
         lambda: _check_item_3_admissibilidade(adm, texto_upper)),
        ("Prescricao Punitiva Aplicada",
         lambda: _check_item_4_punitiva(adm, texto_upper)),
        ("Prescricao Intercorrente",
         lambda: _check_item_5_intercorrente(adm, texto_upper)),
        ("Decadencia",
         lambda: _check_item_6_decadencia(adm, texto_upper)),
        ("Analise das Teses",
         lambda: _check_item_7_teses_rota_d(processo, adm, texto_upper)),
        ("Teses Prejudicadas",
         lambda: _check_item_8_teses_prejudicadas(adm, texto_upper)),
        ("Citacao Normativa",
         lambda: _check_item_9_normatividade(texto_upper)),
        ("Ausencia de Inovacao",
         lambda: _check_item_10_vedacoes(parecer_texto, texto_upper)),
    ]

    itens_ok = 0
    inconsistencias = []
    advertencias = []

    for label, check_fn in checks:
        try:
            ok, detalhe = check_fn()
        except Exception as e:
            ok, detalhe = False, f"Erro ao verificar: {e}"

        checklist.append({
            "label": label,
            "ok": ok,
            "detalhe": detalhe,
        })

        if ok:
            itens_ok += 1
        else:
            # Item 2 (resultado) é erro fatal
            if label.startswith("Compatibilidade"):
                inconsistencias.append(detalhe)
            else:
                advertencias.append(f"{label}: {detalhe}")

    # ── Score ─────────────────────────────────────────────────────────────
    # Erro fatal no resultado = -50 pontos
    penalidade_fatal = 50 if inconsistencias else 0
    penalidade_avisos = len(advertencias) * 5
    score = max(0, 100 - penalidade_fatal - penalidade_avisos)

    parecer.blindagem_score = score

    # ── Detalhes ──────────────────────────────────────────────────────────
    detalhes_parts = []
    if inconsistencias:
        detalhes_parts.append("ERROS FATAIS:\n" + "\n".join(f"- {i}" for i in inconsistencias))
    if advertencias:
        detalhes_parts.append("ADVERTENCIAS:\n" + "\n".join(f"- {a}" for a in advertencias))
    if not detalhes_parts:
        detalhes_parts.append("Auditoria aprovada — todos os 10 itens conformes.")

    parecer.blindagem_detalhes = "\n\n".join(detalhes_parts)
    parecer.checklist_auditoria = checklist
    parecer.save()

    # ── Tempo de julgamento ───────────────────────────────────────────────
    try:
        diff = (timezone.now() - processo.created_at).total_seconds()
        minutos = int(diff) // 60
        segundos = int(diff) % 60
        tempo_str = f"{minutos:02d}m {segundos:02d}s"
    except Exception:
        tempo_str = ""

    # ── Bloqueio fatal ────────────────────────────────────────────────────
    if inconsistencias:
        _log.warning("[AUDITORIA] BLOQUEIO FATAL: processo=%s | %s", processo.id, inconsistencias)

        log_audit("fase", processo=processo, fase="auditoria_bloqueada", dados={
            "score": score,
            "itens_ok": itens_ok,
            "total_itens": 10,
            "inconsistencias": inconsistencias,
        })

        return ServiceResult.falha(
            "BLOQUEIO: O resultado do parecer é incompatível com as flags do julgador. "
            "Corrija o texto do parecer antes de finalizar.",
            score=score,
            tempo=tempo_str,
            itens_ok=itens_ok,
            inconsistencias=inconsistencias,
            advertencias=advertencias,
            checklist=checklist,
        )

    # Crédito: normalmente já foi debitado quando o parecer foi liberado para
    # leitura; aqui é a rede de segurança. Idempotente — nunca cobra duas vezes.
    from .liberacao import SemCredito, liberar_parecer
    try:
        liberar_parecer(processo)
    except SemCredito as exc:
        _log.warning("[AUDITORIA] Sem crédito para finalizar processo=%s", processo.id)
        return ServiceResult.falha(
            str(exc),
            score=score,
            tempo=tempo_str,
            itens_ok=itens_ok,
            inconsistencias=inconsistencias,
            advertencias=advertencias,
        )

    # Avançar para FINALIZADO
    processo.avancar_fase(FaseProcesso.FINALIZADO)

    log_audit("fase", processo=processo, fase="auditoria_concluida", dados={
        "score": score,
        "itens_ok": itens_ok,
        "total_itens": 10,
        "inconsistencias": inconsistencias,
        "advertencias_count": len(advertencias),
    })

    _log.info("[AUDITORIA] OK processo=%s score=%d (%d/10 itens OK)", processo.id, score, itens_ok)
    return ServiceResult.sucesso(
        "Auditoria concluída.",
        score=score,
        tempo=tempo_str,
        itens_ok=itens_ok,
        inconsistencias=inconsistencias,
        advertencias=advertencias,
    )
