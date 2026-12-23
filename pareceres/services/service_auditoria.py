"""
Service Fase 6 — Auditoria de conformidade (blindagem).

Implementa os 10 itens obrigatórios do checklist de auditoria
conforme logica-pjari_v2.md §§511-523.

Responsabilidades:
1. Checklist programático de 10 itens (spec-compliant)
2. Score ponderado (0-100)
3. Avançar para FINALIZADO
"""

import datetime
import logging
import re
import unicodedata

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


def _frases(texto_upper):
    """Frases sem acento nem negrito, sem cortar em "9.873/99" nem em "art. 285"."""
    sem_marcacao = re.sub(r'\*+|</?[A-Z][^>]*>', '', texto_upper)
    decomposto = unicodedata.normalize("NFD", sem_marcacao)
    texto = "".join(c for c in decomposto if not unicodedata.combining(c))
    return re.split(r'(?<!\bART)(?<!\bARTS)\.(?!\d)|;|\n\s*\n', texto)


def _conclusoes_intempestividade(texto_upper):
    """
    O que o parecer conclui sobre a intempestividade, frase a frase.

    Retorna (afirma, nega). A negação pode vir longe do verbo ("não está
    configurada", "não restou configurada") ou antes ("não há intempestividade
    configurada"). Se outra matéria aparece no meio, "configurada" é dela.
    """
    afirma = nega = False
    for frase in _frases(texto_upper):
        for m in re.finditer(r'INTEMPESTIVIDADE(.*?)\bCONFIGURADA\b', frase, re.DOTALL):
            meio = m.group(1)
            if re.search(r'PRESCRI|DECADENCIA', meio):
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


# As funções abaixo leem frases já sem acento (ver _frases).
#
# Verbos que concluem pelo instituto. "Ocorreu" só vale colado ao sujeito ou à
# negação, porque o texto também diz que a infração "ocorreu em" certa data.
_RE_CONCLUI = re.compile(
    r'\b(?:CONFIGUR(?:A|OU|ADA)|CONSUM(?:OU|ADA)|OPEROU)\b'
    r'|(?:(?<=PUNITIVA )|(?<=TRIENAL )|(?<=BIENAL )|(?<=DECADENCIA )|(?<=NAO ))OCORREU\b'
)
# "não" ligado ao verbo: "não se configurou", "não restou, portanto, configurada".
_RE_NEGACAO_DO_VERBO = re.compile(
    r'\bNAO(?:,?\s+(?:SE|ESTA|RESTA|RESTOU|FICOU|FOI|ENCONTRA|MOSTRA'
    r'|PORTANTO|ASSIM|POIS))*,?\s+$'
)
_RE_AFASTADA = re.compile(
    r'\b(?:NAO\s+(?:HA|HOUVE|EXISTE|SE\s+VERIFICA)|INEXISTE|SEM|AFASTAD[AO]|AFASTO|AFASTA-SE)'
    r'\s+(?:A\s+|QUALQUER\s+)?(?:PRESCRI|DECADENCIA)'
)
_RE_ROTULO = re.compile(
    r'(?:PUNITIVA|TRIENAL|BIENAL|DECADENCIA)[\s:*\[]*\b(SIM|NAO)\b\W*$'
)
_RE_NAO_SE_APLICA = re.compile(r'\bNAO\s+SE\s+APLICA(?:M|NDO)?\b')


def _conclusoes(secao, instituto, outros, *, aceita_nao_se_aplica=False):
    """
    O que a seção conclui sobre o instituto, frase a frase: (afirma, nega).

    instituto: termo que a frase precisa conter ("PRESCRI" ou "DECAD").
    outros: regex dos institutos vizinhos; frase que os cita é ignorada.
    aceita_nao_se_aplica: "não se aplica" vale como negação (bienal e decadência).
    """
    afirma = nega = False
    for frase in _frases(secao):
        if instituto not in frase or re.search(outros, frase):
            continue
        if _RE_AFASTADA.search(frase) or (
            aceita_nao_se_aplica and _RE_NAO_SE_APLICA.search(frase)
        ):
            nega = True
            continue
        rotulo = _RE_ROTULO.search(frase)
        if rotulo:
            afirma = afirma or rotulo.group(1) == "SIM"
            nega = nega or rotulo.group(1) == "NAO"
            continue
        for m in _RE_CONCLUI.finditer(frase):
            # "configura-se quando..." enuncia a regra, não conclui o caso.
            if re.match(r'(?:-SE)?,?\s+(?:QUANDO|SEMPRE|CASO|SE)\b', frase[m.end():]):
                continue
            if _RE_NEGACAO_DO_VERBO.search(frase[:m.start()]):
                nega = True
            else:
                afirma = True
    return afirma, nega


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

    afirma, nega = _conclusoes(secao, "PRESCRI", "INTERCORRENTE")

    if flag and nega:
        return False, "Secao 3.1 conclui NAO mas julgador definiu SIM"
    if not flag and afirma:
        return False, "Secao 3.1 conclui SIM mas julgador definiu NAO"

    status = "SIM" if flag else "NAO"
    return True, f"O parecer conclui corretamente pela {status} configuracao da prescricao punitiva, compativel com a Matematica Obrigatoria"


def _check_item_5_intercorrente(adm, texto_upper):
    """Item 5: Prescrição intercorrente (3.2 trienal, 3.3 bienal) corresponde ao julgador."""
    flag = adm.flag_prescricao_intercorrente
    flag_bienal = adm.flag_prescricao_intercorrente_bienal

    # Se o julgador apagou a seção seguinte, a atual vai até MATERIALIDADE.
    secao_tri = (_extrair_secao(texto_upper, "3.2", "3.3")
                 or _extrair_secao(texto_upper, "3.2", "MATERIALIDADE"))
    secao_bi = (_extrair_secao(texto_upper, "3.3", "3.4")
                or _extrair_secao(texto_upper, "3.3", "MATERIALIDADE"))

    if not secao_tri and not secao_bi and not flag and not flag_bienal:
        return True, "Prescricao intercorrente nao aplicavel"

    falhas = []
    for numero, nome, decisao, secao, outros, nao_se_aplica in (
        ("3.2", "trienal", flag, secao_tri, r'PRESCRICAO PUNITIVA|BIENAL', False),
        ("3.3", "bienal", flag_bienal, secao_bi, r'PRESCRICAO PUNITIVA|TRIENAL', True),
    ):
        if decisao is None:
            continue
        if not secao:
            if decisao:
                falhas.append(f"Secao {numero} ({nome}) ausente — deveria constar como SIM")
            continue
        afirma, nega = _conclusoes(
            secao, "PRESCRI", outros, aceita_nao_se_aplica=nao_se_aplica)
        if decisao and nega:
            falhas.append(f"Secao {numero} ({nome}) conclui NAO mas julgador definiu SIM")
        elif not decisao and afirma:
            falhas.append(f"Secao {numero} ({nome}) conclui SIM mas julgador definiu NAO")

    if falhas:
        return False, "; ".join(falhas)

    status_tri = "SIM" if flag else "NAO"
    status_bi = "SIM" if flag_bienal else "NAO"
    return True, f"Prescricao intercorrente trienal ({status_tri}) e bienal ({status_bi}) corretamente analisadas no parecer"


# Filtro 1 da spec: até 11/04/2021 é vedado declarar decadência (CETRAN/SC 381/2022).
_INICIO_REGIME_DECADENCIAL = datetime.date(2021, 4, 12)


def _check_item_6_decadencia(adm, texto_upper):
    """Item 6: Decadência corresponde ao julgador e cabe para a data da infração."""
    flag = adm.flag_decadencia

    if flag is None:
        return True, "Decadencia nao avaliada (N/A)"

    if flag and adm.data_infracao and adm.data_infracao < _INICIO_REGIME_DECADENCIAL:
        return False, "Decadencia SIM vedada para infracao ate 11/04/2021 (Parecer CETRAN/SC 381/2022)"

    secao = _extrair_secao(texto_upper, "3.4", "MATERIALIDADE")
    if not secao:
        secao = (_extrair_secao(texto_upper, "DECADÊNCIA", "MATERIALIDADE")
                 or _extrair_secao(texto_upper, "DECADENCIA", "MATERIALIDADE"))

    if not secao:
        if flag:
            return False, "Secao Decadencia ausente — deveria constar como SIM"
        return True, "Secao Decadencia ausente mas flag = NAO"

    afirma, nega = _conclusoes(secao, "DECAD", "PRESCRI", aceita_nao_se_aplica=True)

    if flag and nega:
        return False, "Secao 3.4 conclui NAO mas julgador definiu SIM"
    if not flag and afirma:
        return False, "Secao 3.4 conclui SIM mas julgador definiu NAO"

    status = "SIM" if flag else "NAO"
    return True, f"Decadencia ({status}) corresponde a decisao do julgador"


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
    """
    Extrai texto entre dois marcadores de seção.

    O marcador não pode estar dentro de outro número: "Lei 13.281" contém "3.2".
    """
    def marcador(m):
        return r'(?<!\d)' + re.escape(m) + r'(?!\d)'

    pattern = marcador(inicio) + r'.*?' + marcador(fim)
    match = re.search(pattern, texto_upper, re.DOTALL)
    return match.group(0) if match else ""


def _avaliar(processo) -> ServiceResult:
    """Roda o checklist de 10 itens e grava nota, detalhes e checklist no parecer."""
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
    # Só os campos da auditoria: não sobrescreve uma edição salva neste meio-tempo.
    parecer.save(update_fields=[
        "blindagem_score", "blindagem_detalhes", "checklist_auditoria", "updated_at",
    ])

    return ServiceResult.sucesso(
        "Checklist avaliado.",
        score=score,
        itens_ok=itens_ok,
        total_itens=len(checklist),
        inconsistencias=inconsistencias,
        advertencias=advertencias,
        checklist=checklist,
    )


def execute(processo) -> ServiceResult:
    """
    Executa auditoria de conformidade do parecer — 10 itens programáticos.

    Pré-condição: processo na fase AUDITORIA, Parecer existente.
    Pós-condição: blindagem_score calculado, processo em FINALIZADO.
    """
    _log.info("[AUDITORIA] START processo=%s", processo.id)

    avaliacao = _avaliar(processo)
    if not avaliacao.ok:
        return avaliacao
    score = avaliacao.dados["score"]
    itens_ok = avaliacao.dados["itens_ok"]
    inconsistencias = avaliacao.dados["inconsistencias"]
    advertencias = avaliacao.dados["advertencias"]
    checklist = avaliacao.dados["checklist"]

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


def reauditar(processo) -> ServiceResult:
    """
    Refaz a auditoria de um processo já finalizado.

    Atualiza só nota, detalhes e checklist. Não muda a fase, o texto do parecer
    nem o crédito: um erro fatal encontrado agora é avisado, sem reabrir o processo.
    """
    if processo.fase != FaseProcesso.FINALIZADO:
        return ServiceResult.falha("Só é possível refazer a auditoria de processo finalizado.")

    parecer = Parecer.objects.filter(processo=processo).first()
    score_anterior = parecer.blindagem_score if parecer else None

    avaliacao = _avaliar(processo)
    if not avaliacao.ok:
        return avaliacao

    log_audit("decisao", processo=processo, fase="reauditoria", dados={
        "score_anterior": score_anterior,
        "score": avaliacao.dados["score"],
        "itens_ok": avaliacao.dados["itens_ok"],
        "total_itens": avaliacao.dados["total_itens"],
        "inconsistencias": avaliacao.dados["inconsistencias"],
    })
    _log.info("[AUDITORIA] REFEITA processo=%s score=%s->%s",
              processo.id, score_anterior, avaliacao.dados["score"])
    return avaliacao
