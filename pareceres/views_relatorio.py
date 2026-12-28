"""
View para Relatório Mensal de Votos.

Consolida todos os processos finalizados de uma pasta mensal
e gera relatório padronizado: cabeçalho, síntese, votos e os campos
estruturados de cada parecer.
"""

import json
import logging
import re
from datetime import date, datetime

from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.template.loader import render_to_string
from django.views.decorators.http import require_POST

from .math import JariMath
from .models import Admissibilidade, Pasta, Processo
from .services.service_teses import is_placeholder_tese

_log = logging.getLogger(__name__)

NAO_CONSTA = "Não consta"

# Marcos dos filtros temporais da decadência (logica-pjari_v2.md, bloco E).
_INICIO_DECADENCIA_CTB = date(2021, 4, 12)
_INICIO_LEI_14229 = date(2021, 10, 22)

FUNDAMENTO_ANTES_DECADENCIA_CTB = (
    "Infração anterior a 12/04/2021: aplicam-se os prazos da Lei 9.873/1999, "
    "e não os 180/360 dias do art. 282 do CTB"
)

FUNDAMENTO_TRANSICAO_SUSPENSAO = (
    "Infração de 12/04/2021 a 21/10/2021: decadência não se aplica à suspensão e à cassação "
    "(Nota CETRAN/SC 02/03/2023); aplica-se a Lei 9.873/1999"
)

RESOLUCAO_PRAZO_SUSPENSAO = (
    "Resolução CONTRAN 723/2018, art. 8º, § 3º (redação da Resolução 844/2021)"
)

# (flag efetiva da Admissibilidade, tipo, rótulo, fundamento)
_PRESCRICOES = (
    ("flag_prescricao_intercorrente_bienal", "intercorrente_bienal", "Intercorrente bienal",
     "CTB art. 285, § 6º, c/c art. 289-A; Lei 14.229/2021"),
    ("flag_prescricao_intercorrente", "intercorrente_trienal", "Intercorrente trienal",
     "Lei 9.873/1999, art. 1º, § 1º"),
    ("flag_prescricao_punitiva", "punitiva_quinquenal", "Punitiva quinquenal",
     "Lei 9.873/1999, art. 1º"),
)

# resultado_final → (valor do campo, rótulo). Não conhecido não é deferimento
# nem indeferimento: tem valor próprio.
_RESULTADOS = {
    "DEFERIDO": ("deferido_penalidade_anulada", "Deferido, penalidade anulada"),
    "INDEFERIDO": ("indeferido_penalidade_mantida", "Indeferido, penalidade mantida"),
    "NAO_CONHECIDO": ("nao_conhecido", "Não conhecido"),
}

# Seção "Alternativa (b) – Não acolhimento" da análise da tese (formato definido
# em prompts/phase_4.py), até a tag de decisão ou o início de outra tese.
_RE_NAO_ACOLHIMENTO = re.compile(
    r"Alternativa\s*\(b\)\s*[–—-]\s*Não\s+acolhimento[\s:*]*"
    r"(.*?)(?=\[DECISAO_TESE|\n[\s*]*Tese\s+\d+\s*[–—-]|\Z)",
    re.IGNORECASE | re.DOTALL,
)


def _flag_label(valor, nome_positivo, nome_negativo):
    """Converte flag booleana em texto descritivo."""
    if valor is True:
        return nome_positivo
    if valor is False:
        return nome_negativo
    return ""


def _sim_nao(valor):
    """True → "sim", False → "nao", None → None (não consta)."""
    if valor is None:
        return None
    return "sim" if valor else "nao"


def _data_br(valor):
    return valor.strftime("%d/%m/%Y") if valor else None


def _titulo(tese):
    """Título da tese em uma linha, sem o negrito em markdown que a IA às vezes deixa."""
    return " ".join(tese.titulo.replace("**", "").split())


def _rebatimento(tese):
    """Motivo do não acolhimento da tese, sem corte nem reescrita.

    A fundamentação traz as duas alternativas (acolher e não acolher); aqui sai
    só a segunda, inteira. Tese sem decisão, ou texto fora do formato esperado,
    devolve None em vez de um trecho que pode não ser o rebatimento.
    """
    if tese.acolhida is not False:
        return None
    trechos = _RE_NAO_ACOLHIMENTO.findall(tese.fundamentacao or "")
    if len(trechos) != 1:
        return None
    texto = " ".join(trechos[0].replace("**", "").split())
    return texto.rstrip(" *-") or None


def _fundamento_decadencia(adm):
    """Base legal da decadência conforme a data da infração e a penalidade.

    Aparece com decadência "sim" ou "nao", para dar subsídio ao membro julgador.
    Sem data ou sem penalidade não se presume a base legal.
    """
    if adm is None or adm.data_infracao is None:
        return None
    if adm.data_infracao < _INICIO_DECADENCIA_CTB:
        return FUNDAMENTO_ANTES_DECADENCIA_CTB
    apos_14229 = adm.data_infracao >= _INICIO_LEI_14229
    if adm.tipo_penalidade in ("multa", "advertencia"):
        leis = "Leis 14.071/2020 e 14.229/2021" if apos_14229 else "Lei 14.071/2020"
        return f"CTB art. 282, §§ 6º e 7º; {leis}"
    if adm.tipo_penalidade in ("suspensao", "cassacao"):
        if not apos_14229:
            return FUNDAMENTO_TRANSICAO_SUSPENSAO
        base = "CTB art. 282, § 6º, II, e § 7º; Leis 14.071/2020 e 14.229/2021"
        # O § 3º da resolução trata só da suspensão do direito de dirigir.
        return f"{base}; {RESOLUCAO_PRAZO_SUSPENSAO}" if adm.tipo_penalidade == "suspensao" else base
    return None


def _infracao(adm):
    texto = (adm.infracao_documento or "").strip() if adm else ""
    # A extração grava só o que cabe no campo: texto no limite foi cortado.
    if len(texto) >= Admissibilidade._meta.get_field("infracao_documento").max_length:
        texto += "…"
    return texto or None


def _montar_campos(processo, adm, teses):
    """Campos estruturados do parecer, direto do banco e sem LLM.

    None significa "não consta": nada é presumido nem completado.
    """
    flags = [getattr(adm, flag, None) for flag, *_ in _PRESCRICOES]
    prescricoes = [
        {"tipo": tipo, "rotulo": rotulo, "fundamento": fundamento}
        for (_, tipo, rotulo, fundamento), configurada in zip(_PRESCRICOES, flags)
        if configurada
    ]
    if prescricoes:
        prescricao = "sim"
    elif None in flags:
        # Um tipo sem resposta impede afirmar que não houve prescrição.
        prescricao = None
    else:
        prescricao = "nao"

    tempestivo = getattr(adm, "flag_tempestivo", None)
    if tempestivo is not None:
        tempestivo = "tempestivo" if tempestivo else "intempestivo"

    campos = {
        "numero_processo": processo.pa.strip() or None,
        "infracao_penalidade": {
            "infracao": _infracao(adm),
            "penalidade": (adm.get_tipo_penalidade_display() or None) if adm else None,
        },
        "tempestivo": tempestivo,
        "prescricao": prescricao,
        "prescricoes": prescricoes,
        "decadencia": _sim_nao(getattr(adm, "flag_decadencia", None)),
        "decadencia_fundamento": _fundamento_decadencia(adm),
        "data_protocolo_recurso": _data_br(processo.data_protocolo),
        "data_julgamento_recurso": _data_br(processo.data_sessao),
        "resultado": _RESULTADOS.get(processo.resultado_final, (None, None))[0],
    }
    # Com prescrição ou decadência o mérito fica prejudicado: não há tese a rebater.
    recusadas = [
        {"tese": _titulo(t) or None, "rebatimento": _rebatimento(t)}
        for t in teses if not is_placeholder_tese(t.titulo)
        and (processo.resultado_final == "INDEFERIDO" or t.acolhida is False)
    ]
    if processo.resultado_final == "INDEFERIDO" or (
        processo.resultado_final == "DEFERIDO" and recusadas
        and prescricao != "sim" and campos["decadencia"] != "sim"
    ):
        campos["teses"] = recusadas
    return campos


# Base legal como o relator a lê no voto (tipo da prescrição → texto).
_LEI_NA_LEITURA = {
    "intercorrente_bienal": "ART. 285, § 6º, C/C ART. 289-A DO CTB. LEI 14.229/2021",
    "intercorrente_trienal": "ART. 1º, § 1º, DA LEI 9.873/1999",
    "punitiva_quinquenal": "ART. 1º DA LEI 9.873/1999",
}


def _transcurso(processo, tipos):
    """Tempo entre o protocolo e a sessão, só quando as datas confirmam a prescrição."""
    protocolo, sessao = processo.data_protocolo, processo.data_sessao
    if not (protocolo and sessao):
        return None
    for tipo, conferir, anos in (
        ("intercorrente_trienal", JariMath.check_prescription_intercorrente, "TRÊS"),
        ("intercorrente_bienal", JariMath.check_prescription_intercorrente_bienal, "DOIS"),
    ):
        if tipo in tipos and conferir(protocolo, sessao)[0] is True:
            return f"TRANSCURSO DE MAIS DE {anos} ANOS SEM JULGAMENTO"
    return None


def _sintese_leitura(processo, adm, campos, teses):
    """Resumo no formato em que o relator lê o voto na sessão.

    Segue os resumos escritos pelo julgador: número, infração, prescrição com a lei,
    datas, consequência e resultado. Só usa dado gravado; o que falta não aparece.
    """
    resultado = processo.resultado_final
    prescricoes = campos["prescricoes"]
    tipos = [p["tipo"] for p in prescricoes]
    decadencia = campos["decadencia"] == "sim"
    extinta = bool(prescricoes) or decadencia

    infracao = " ".join((campos["infracao_penalidade"]["infracao"] or "").split()).rstrip(" .;,-")
    penalidade = campos["infracao_penalidade"]["penalidade"] or "penalidade de trânsito"
    inicio = [infracao.upper() or f"RECURSO CONTRA {penalidade.upper()}"]
    if campos["numero_processo"]:
        inicio.insert(0, f"Número {campos['numero_processo']}")
    if adm and adm.tipo_penalidade == "suspensao" and adm.data_totalizacao_pontos:
        inicio.append("ACÚMULO DE PONTOS")

    frases = []
    if campos["tempestivo"] == "intempestivo":
        frases.append("INTEMPESTIVIDADE CONFIGURADA")
    elif campos["tempestivo"] and not extinta:
        frases.append("RECURSO TEMPESTIVO")

    for p in prescricoes:
        frases += [f"PRESCRIÇÃO {p['rotulo'].upper()} CONFIGURADA", _LEI_NA_LEITURA[p["tipo"]]]
    if decadencia:
        frases.append("DECADÊNCIA CONFIGURADA")
        # Fora do regime do CTB o fundamento diz que a decadência não se aplica.
        if (campos["decadencia_fundamento"] or "").startswith("CTB"):
            incisos = "§ 6º, II, E § 7º" if adm.tipo_penalidade in ("suspensao", "cassacao") else "§§ 6º E 7º"
            frases.append(f"ART. 282, {incisos}, DO CTB")

    if campos["data_protocolo_recurso"]:
        frases.append(f"PROTOCOLO DO RECURSO EM {campos['data_protocolo_recurso']}")
    if campos["data_julgamento_recurso"]:
        frases.append(f"SESSÃO DE JULGAMENTO EM {campos['data_julgamento_recurso']}")
    frases.append(_transcurso(processo, tipos))

    if not extinta:
        nao = [nome for nome, valor in (
            ("PRESCRIÇÃO", campos["prescricao"]), ("DECADÊNCIA", campos["decadencia"]),
        ) if valor == "nao"]
        if nao:
            frases.append(f"{' E '.join(nao)} NÃO CONFIGURADA{'S' if len(nao) > 1 else ''}")
    elif resultado == "DEFERIDO":
        frases += ["EXTINÇÃO DA PRETENSÃO PUNITIVA", "TESES DE MÉRITO PREJUDICADAS"]

    if not extinta:
        reais = [t for t in teses if not is_placeholder_tese(t.titulo)]
        frases += [
            f"TESE ACOLHIDA: {_titulo(t).rstrip(' .').upper()}"
            for t in reais if t.acolhida and _titulo(t)
        ]
        recusadas = sum(t.acolhida is False for t in reais)
        if recusadas and resultado == "INDEFERIDO":
            frases.append("TESES DEFENSIVAS NÃO ACOLHIDAS" if recusadas > 1 else "TESE DEFENSIVA NÃO ACOLHIDA")

    # Mesmos verbos do voto no parecer: cancela na prescrição, anula nos demais casos.
    frases += {
        "DEFERIDO": [f"PENALIDADE {'CANCELADA' if prescricoes else 'ANULADA'}", "RECURSO DEFERIDO"],
        "INDEFERIDO": ["PENALIDADE MANTIDA", "RECURSO INDEFERIDO"],
        "NAO_CONHECIDO": ["PENALIDADE MANTIDA", "RECURSO NÃO CONHECIDO"],
    }.get(resultado, [])
    return " - ".join([*inicio, ". ".join(f for f in frases if f)]) + "."


def _linhas_campos(processo, campos):
    """Converte os campos em linhas {rotulo, valores} legíveis (tela e PDF)."""
    rotulos = {
        "sim": "Sim", "nao": "Não",
        "tempestivo": "Tempestivo", "intempestivo": "Intempestivo",
    }

    def linha(rotulo, valor, *detalhes):
        return {"rotulo": rotulo, "valores": [valor or NAO_CONSTA, *detalhes]}

    fundamento = campos["decadencia_fundamento"]
    if fundamento is None and campos["decadencia"] is not None:
        fundamento = NAO_CONSTA.lower()

    return [
        linha("Número do processo", campos["numero_processo"]),
        linha("Infração", campos["infracao_penalidade"]["infracao"]),
        linha("Penalidade", campos["infracao_penalidade"]["penalidade"]),
        linha("Tempestividade", rotulos.get(campos["tempestivo"])),
        linha(
            "Prescrição", rotulos.get(campos["prescricao"]),
            *(f"{p['rotulo']}: {p['fundamento']}" for p in campos["prescricoes"]),
        ),
        linha(
            "Decadência", rotulos.get(campos["decadencia"]),
            *([f"Fundamento: {fundamento}"] if fundamento else []),
        ),
        linha("Protocolo do recurso", campos["data_protocolo_recurso"]),
        linha("Julgamento do recurso", campos["data_julgamento_recurso"]),
        linha("Resultado", _RESULTADOS.get(processo.resultado_final, (None, None))[1]),
    ]


def _montar_item(processo):
    """Monta o item do relatório: cabeçalho + síntese + votos + campos.

    Tudo determinístico — sai direto das flags de Admissibilidade e do
    resultado_final. Sem LLM.
    """
    # Admissibilidade
    try:
        adm = processo.admissibilidade
    except Exception:
        adm = None

    # .all() usa o cache do prefetch_related("teses") do _contexto_relatorio;
    # a ordenação já vem de AnaliseTese.Meta.ordering = ["ordem"]. Evita N+1 (#5).
    teses = list(processo.teses.all())
    resultado = processo.resultado_final

    # ── Cabeçalho: PARECER: NOME / RESULTADO ────────────────────────────────
    numero = f"Processo nº {processo.pa.strip()}" if processo.pa.strip() else f"#{processo.pk}"
    recorrente = processo.recorrente or "Sem nome"
    # Label do resultado a partir dos próprios choices do model (#10) — não
    # duplica o enum; um novo resultado_final aparece automaticamente.
    resultado_label = (processo.get_resultado_final_display() or "—").upper()
    cabecalho = f"PARECER: {recorrente} / {resultado_label}"

    campos = _montar_campos(processo, adm, teses)

    # ── Síntese para leitura do voto ────────────────────────────────────────
    sintese = _sintese_leitura(processo, adm, campos, teses)

    # Override manual da síntese (editado inline no relatório) prevalece.
    sintese_editada = (processo.relatorio_sintese_editada or "").strip()
    editado = bool(sintese_editada)
    if editado:
        sintese = sintese_editada

    # ── Votos (conhecimento + mérito) ───────────────────────────────────────
    if resultado == "NAO_CONHECIDO":
        voto_principal = "Voto pelo não conhecimento."
        voto_subsidiario = "Subsidiariamente, voto pelo indeferimento."
    else:
        voto_principal = "Voto pelo conhecimento."
        if resultado == "DEFERIDO":
            efeito = "o cancelamento" if campos["prescricoes"] else "a anulação"
            voto_subsidiario = f"Voto pelo deferimento, com {efeito} da penalidade."
        else:
            voto_subsidiario = "Voto pelo indeferimento, com a manutenção da penalidade."

    return {
        "processo": processo,
        "campos": campos,
        "linhas_campos": _linhas_campos(processo, campos),
        "numero": numero,
        "cabecalho": cabecalho,
        "sintese": sintese,
        "editado": editado,
        "voto_principal": voto_principal,
        "voto_subsidiario": voto_subsidiario,
        "resultado": resultado,
    }


def _parse_sessao(valor):
    """Interpreta o ?sessao= da URL.

    None → mês inteiro; "sem-data" → processos sem data_sessao;
    "YYYY-MM-DD" → data. Qualquer outra coisa → 404.
    """
    if valor is None:
        return None
    if valor == "sem-data":
        return "sem-data"
    try:
        return datetime.strptime(valor, "%Y-%m-%d").date()
    except ValueError:
        raise Http404


def _contexto_relatorio(user, pasta_id, sessao=None):
    """Monta contexto compartilhado entre view HTML e PDF.

    sessao: None (mês inteiro), "sem-data" ou um date (data_sessao).
    """
    pasta = Pasta.objects.filter(pk=pasta_id, user=user).first()
    if not pasta:
        raise Http404

    processos = (
        pasta.processos
        .exclude(resultado_final="")
        .select_related("admissibilidade")
        .prefetch_related("teses")
        .order_by("created_at")
    )

    # Sessões existentes (entre os finalizados da pasta), mais recente primeiro;
    # "sem data" por último. Uma consulta só, sem N+1.
    datas = set(
        pasta.processos.exclude(resultado_final="")
        .values_list("data_sessao", flat=True)
    )
    sessoes = [
        {"valor": d.isoformat(), "rotulo": d.strftime("%d/%m/%Y")}
        for d in sorted((d for d in datas if d), reverse=True)
    ]
    if None in datas:
        sessoes.append({"valor": "sem-data", "rotulo": "Sem data de sessão"})

    sessao_valor = ""
    sessao_rotulo = ""
    if sessao == "sem-data":
        processos = processos.filter(data_sessao__isnull=True)
        sessao_valor = "sem-data"
        sessao_rotulo = "Sem data de sessão"
    elif sessao is not None:
        processos = processos.filter(data_sessao=sessao)
        sessao_valor = sessao.isoformat()
        sessao_rotulo = f"Sessão {sessao.strftime('%d/%m/%Y')}"

    itens = [_montar_item(p) for p in processos]

    total = len(itens)
    deferidos = sum(1 for i in itens if i["resultado"] == "DEFERIDO")
    indeferidos = sum(1 for i in itens if i["resultado"] == "INDEFERIDO")
    nao_conhecidos = sum(1 for i in itens if i["resultado"] == "NAO_CONHECIDO")

    nome_mes = pasta.nome
    partes = nome_mes.split(" - ", 1)
    mes_label = partes[1] if len(partes) > 1 else nome_mes
    ano = sessao.year if isinstance(sessao, date) else date.today().year

    return {
        "pasta": pasta,
        "mes_label": mes_label,
        "ano": ano,
        "sessao": sessao_valor,
        "sessao_rotulo": sessao_rotulo,
        "sessoes": sessoes,
        "itens": itens,
        "total": total,
        "deferidos": deferidos,
        "indeferidos": indeferidos,
        "nao_conhecidos": nao_conhecidos,
    }


@login_required
def relatorio_mensal(request, pasta_id):
    """Gera relatório mensal de votos (HTML)."""
    ctx = _contexto_relatorio(
        request.user, pasta_id, _parse_sessao(request.GET.get("sessao"))
    )
    return render(request, "pareceres/relatorio_mensal.html", ctx)


@login_required
def relatorio_mensal_pdf(request, pasta_id):
    """Gera relatório mensal de votos (PDF via WeasyPrint)."""
    ctx = _contexto_relatorio(
        request.user, pasta_id, _parse_sessao(request.GET.get("sessao"))
    )

    html = render_to_string("pareceres/relatorio_mensal_pdf.html", ctx)

    try:
        from weasyprint import HTML
        pdf_bytes = HTML(string=html).write_pdf()
    except Exception as e:
        _log.error("[RELATORIO-PDF] Erro WeasyPrint: %s", e, exc_info=True)
        return HttpResponse("Erro ao gerar PDF.", status=500)

    if ctx["sessao"] and ctx["sessao"] != "sem-data":
        filename = f"relatorio_sessao_{ctx['sessao']}.pdf"
    elif ctx["sessao"]:
        filename = f"relatorio_{ctx['mes_label'].lower()}_{ctx['ano']}_sem_data.pdf"
    else:
        filename = f"relatorio_{ctx['mes_label'].lower()}_{ctx['ano']}.pdf"
    response = HttpResponse(pdf_bytes, content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


@login_required
@require_POST
def api_relatorio_sintese_editar(request, pk):
    """Salva (ou limpa) o override manual da síntese do relatório do processo.

    texto vazio → remove o override e o relatório volta a gerar a síntese
    automática. Retorna {ok, editado}.
    """
    processo = get_object_or_404(Processo, pk=pk, user=request.user)
    try:
        body = json.loads(request.body) if request.body else {}
    except json.JSONDecodeError:
        return JsonResponse({"error": "JSON inválido"}, status=400)
    texto = (body.get("sintese") or "").strip()
    processo.relatorio_sintese_editada = texto
    processo.save(update_fields=["relatorio_sintese_editada"])
    return JsonResponse({"ok": True, "editado": bool(texto)})
