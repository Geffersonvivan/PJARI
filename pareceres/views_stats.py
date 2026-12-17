"""
Dashboard de estatísticas — versão limpa para o novo P-JARI.
"""

import calendar
import json
from datetime import date, timedelta

from django.contrib.auth.decorators import login_required
from django.db.models import Avg, Count, Sum
from django.db.models.functions import TruncDate, TruncMonth
from django.http import HttpResponseForbidden
from django.shortcuts import render
from django.utils import timezone

from .models import AuditLog, Parecer, Processo


def _parse_mes_ano(request):
    hoje = timezone.localtime(timezone.now()).date()
    try:
        mes = int(request.GET.get("mes", hoje.month))
        ano = int(request.GET.get("ano", hoje.year))
    except (ValueError, TypeError):
        mes, ano = hoje.month, hoje.year
    if not (1 <= mes <= 12) or not (2000 <= ano <= 2100):
        mes, ano = hoje.month, hoje.year
    return mes, ano


MESES_ABREV = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
PERIODOS_MESES = {"3m": 3, "6m": 6, "12m": 12}
# Até este tamanho o gráfico mostra um bar por dia; acima, um por mês.
MAX_DIAS_GRAFICO_DIARIO = 62


def _primeiro_dia_meses_atras(ref, meses):
    """1º dia do mês que fica `meses - 1` meses antes de `ref` (inclui o mês de ref)."""
    total = ref.year * 12 + (ref.month - 1) - (meses - 1)
    return date(total // 12, total % 12 + 1, 1)


def _parse_data(valor):
    try:
        d = date.fromisoformat(valor or "")
    except ValueError:
        return None
    return d if 2000 <= d.year <= 2100 else None


def _parse_periodo(request):
    """Período do painel pessoal: um mês, os últimos 3/6/12 meses ou um intervalo livre.

    Devolve dict com periodo ('mes', '3m', '6m', '12m', 'intervalo'), inicio e fim
    (datas inclusivas) e mes/ano (o mês escolhido, usado pelo seletor de mês).
    """
    hoje = timezone.localtime(timezone.now()).date()
    periodo = request.GET.get("periodo", "mes")

    if periodo in PERIODOS_MESES:
        inicio = _primeiro_dia_meses_atras(hoje, PERIODOS_MESES[periodo])
        return {"periodo": periodo, "inicio": inicio, "fim": hoje,
                "mes": hoje.month, "ano": hoje.year}

    if periodo == "intervalo":
        inicio = _parse_data(request.GET.get("de"))
        fim = _parse_data(request.GET.get("ate"))
        if inicio and fim:
            if inicio > fim:
                inicio, fim = fim, inicio
            return {"periodo": "intervalo", "inicio": inicio, "fim": fim,
                    "mes": fim.month, "ano": fim.year}
        # intervalo incompleto ou inválido: cai no mês atual

    mes, ano = _parse_mes_ano(request)
    _, ultimo = calendar.monthrange(ano, mes)
    return {"periodo": "mes", "inicio": date(ano, mes, 1), "fim": date(ano, mes, ultimo),
            "mes": mes, "ano": ano}


def _rotulo_periodo(p):
    if p["periodo"] == "mes":
        return f"{MESES_ABREV[p['mes'] - 1]}/{p['ano']}"
    return f"{p['inicio'].strftime('%d/%m/%Y')} a {p['fim'].strftime('%d/%m/%Y')}"


def _barras(qs, inicio, fim):
    """Contagem de processos por dia (períodos curtos) ou por mês (longos).

    Devolve (granularidade, barras), cada barra com rotulo, total e pct da maior.
    """
    if (fim - inicio).days + 1 <= MAX_DIAS_GRAFICO_DIARIO:
        contagem = {
            i["data"]: i["total"]
            for i in qs.annotate(data=TruncDate("created_at")).values("data").annotate(total=Count("id"))
        }
        pontos = []
        d = inicio
        while d <= fim:
            pontos.append((d.strftime("%d/%m"), contagem.get(d, 0)))
            d += timedelta(days=1)
        granularidade = "dia"
    else:
        contagem = {}
        for i in qs.annotate(m=TruncMonth("created_at")).values("m").annotate(total=Count("id")):
            m = i["m"]
            m = timezone.localtime(m).date() if hasattr(m, "hour") else m
            contagem[(m.year, m.month)] = i["total"]
        pontos = []
        ano, mes = inicio.year, inicio.month
        while (ano, mes) <= (fim.year, fim.month):
            pontos.append((f"{MESES_ABREV[mes - 1]}/{str(ano)[2:]}", contagem.get((ano, mes), 0)))
            ano, mes = (ano + 1, 1) if mes == 12 else (ano, mes + 1)
        granularidade = "mes"
    maior = max((t for _, t in pontos), default=0)
    barras = [
        {"rotulo": r, "total": t, "pct": round(t * 100 / maior) if maior else 0}
        for r, t in pontos
    ]
    return granularidade, barras


# Estimativa fixa de tempo economizado por processo (não é medido de verdade).
MIN_POUPADO_POR_PROCESSO = 40


def _fmt_tempo_poupado(total_julgados):
    """Tempo poupado ESTIMADO (~40 min/processo), sem zerar com poucos processos."""
    minutos = total_julgados * MIN_POUPADO_POR_PROCESSO
    if minutos < 60:
        return f"{minutos} min"
    h, m = divmod(minutos, 60)
    return f"{h}h" if m == 0 else f"{h}h {m}min"


@login_required
def estatisticas_view(request):
    """Dashboard pessoal do usuário."""
    p = _parse_periodo(request)
    inicio, fim = p["inicio"], p["fim"]

    base = Processo.objects.filter(
        user=request.user,
        created_at__date__gte=inicio,
        created_at__date__lte=fim,
    )

    finalizados = base.exclude(resultado_final="")

    total_julgados = finalizados.count()
    tempo_poupado_fmt = _fmt_tempo_poupado(total_julgados)

    # Deferidos / Indeferidos
    deferidos = finalizados.filter(resultado_final="DEFERIDO").count()
    indeferidos = finalizados.filter(resultado_final="INDEFERIDO").count()
    total_finais = deferidos + indeferidos
    taxa_deferimento = round((deferidos / total_finais) * 100) if total_finais > 0 else 0
    taxa_indeferimento = 100 - taxa_deferimento if total_finais > 0 else 0

    # Gráfico: por dia em períodos curtos, por mês nos longos
    granularidade, barras = _barras(base, inicio, fim)
    datas = [b["rotulo"] for b in barras]
    totais = [b["total"] for b in barras]

    # Blindagem média
    score_medio = (
        Parecer.objects.filter(
            processo__user=request.user,
            processo__created_at__date__gte=inicio,
            processo__created_at__date__lte=fim,
            blindagem_score__isnull=False,
        ).aggregate(avg=Avg("blindagem_score"))["avg"]
    )
    score_medio = round(score_medio or 0, 1)

    # Infrações top 5
    radar = list(
        base.filter(admissibilidade__infracao_documento__gt="")
        .values("admissibilidade__infracao_documento")
        .annotate(total=Count("id"))
        .order_by("-total")[:5]
    )
    radar_infracoes = []
    if radar:
        max_val = radar[0]["total"]
        for item in radar:
            nome = item["admissibilidade__infracao_documento"].strip().upper()
            if len(nome) > 45:
                nome = nome[:42] + "..."
            pct = int((item["total"] / max_val) * 100) if max_val > 0 else 0
            radar_infracoes.append({"nome": nome, "total": item["total"], "pct": pct})

    # Créditos
    try:
        creditos = request.user.profile.credits
        is_pro = request.user.profile.is_pro
    except Exception:
        creditos = 0
        is_pro = False

    return render(request, "pareceres/dashboard.html", {
        "total_julgados": total_julgados,
        "tempo_poupado_fmt": tempo_poupado_fmt,
        "deferidos": deferidos,
        "indeferidos": indeferidos,
        "taxa_deferimento": taxa_deferimento,
        "taxa_indeferimento": taxa_indeferimento,
        "donut_series": json.dumps([deferidos, indeferidos]),
        "grafico_datas": json.dumps(datas),
        "grafico_totais": json.dumps(totais),
        "score_medio": score_medio,
        "radar_infracoes": radar_infracoes,
        "creditos": creditos,
        "is_pro": is_pro,
        "ano_selecionado": p["ano"],
        "mes_selecionado": p["mes"],
        "mes_ano_input": f"{p['ano']}-{p['mes']:02d}",
        "periodo": p["periodo"],
        "periodo_inicio": inicio,
        "periodo_fim": fim,
        "periodo_rotulo": _rotulo_periodo(p),
        "grafico_barras": barras,
        "grafico_granularidade": granularidade,
    })


@login_required
def estatisticas_gerais_view(request):
    """Dashboard global — apenas admin/superuser ou can_view_global_stats."""
    if not request.user.is_superuser:
        if not getattr(getattr(request.user, "profile", None), "can_view_global_stats", False):
            return HttpResponseForbidden("Acesso negado.")

    mes, ano = _parse_mes_ano(request)
    _, ultimo_dia = calendar.monthrange(ano, mes)

    base = Processo.objects.filter(created_at__year=ano, created_at__month=mes)
    finalizados = base.exclude(resultado_final="")

    total_julgados = finalizados.count()
    tempo_poupado_fmt = _fmt_tempo_poupado(total_julgados)

    from django.contrib.auth.models import User
    total_usuarios = User.objects.filter(is_superuser=False).count()

    # Deferidos / Indeferidos
    deferidos = finalizados.filter(resultado_final="DEFERIDO").count()
    indeferidos = finalizados.filter(resultado_final="INDEFERIDO").count()
    total_finais = deferidos + indeferidos
    taxa_deferimento = round((deferidos / total_finais) * 100) if total_finais > 0 else 0
    taxa_indeferimento = 100 - taxa_deferimento if total_finais > 0 else 0

    # Timeline
    por_dia = (
        base.annotate(data=TruncDate("created_at"))
        .values("data")
        .annotate(total=Count("id"))
        .order_by("data")
    )
    dados_dict = {item["data"]: item["total"] for item in por_dia}
    datas = []
    totais = []
    for dia in range(1, ultimo_dia + 1):
        d = date(ano, mes, dia)
        datas.append(d.strftime("%d/%m"))
        totais.append(dados_dict.get(d, 0))

    # Custos IA (do AuditLog)
    from datetime import datetime as dt

    from django.utils import timezone
    # Aware para filtrar AuditLog.timestamp (aware) sem RuntimeWarning/off-by-tz.
    inicio_mes = timezone.make_aware(dt(ano, mes, 1))
    fim_mes = timezone.make_aware(dt(ano, mes + 1, 1) if mes < 12 else dt(ano + 1, 1, 1))
    logs = AuditLog.objects.filter(
        categoria="ia_request",
        timestamp__gte=inicio_mes,
        timestamp__lt=fim_mes,
    )

    tokens_por_provider = {}
    for provider in ("gemini", "vertex", "perplexity", "anthropic"):
        agg = logs.filter(provider__icontains=provider).aggregate(
            in_t=Sum("input_tokens"),
            out_t=Sum("output_tokens"),
            count=Count("id"),
            avg_lat=Avg("latency_ms"),
        )
        tokens_por_provider[provider] = {
            "input": agg["in_t"] or 0,
            "output": agg["out_t"] or 0,
            "count": agg["count"] or 0,
            "avg_latency_ms": round(agg["avg_lat"] or 0),
        }

    # Blindagem
    score_medio = (
        Parecer.objects.filter(
            processo__created_at__year=ano,
            processo__created_at__month=mes,
            blindagem_score__isnull=False,
        ).aggregate(avg=Avg("blindagem_score"))["avg"]
    )
    score_medio = round(score_medio or 0, 1)

    inconsistencias = Parecer.objects.filter(
        processo__created_at__year=ano,
        processo__created_at__month=mes,
        blindagem_score__lt=100,
        blindagem_score__isnull=False,
    ).count()
    taxa_interceptacao = int((inconsistencias / total_julgados) * 100) if total_julgados > 0 else 0

    # Tempo médio de geração do parecer (medido): latency_s do log "parecer_gerado".
    tempos_ger = []
    for dados in AuditLog.objects.filter(
        categoria="fase", fase="parecer_gerado",
        timestamp__gte=inicio_mes, timestamp__lt=fim_mes,
    ).values_list("dados", flat=True):
        v = (dados or {}).get("latency_s")
        if isinstance(v, (int, float)) and v > 0:
            tempos_ger.append(v)
    tempo_medio_geracao = round(sum(tempos_ger) / len(tempos_ger), 1) if tempos_ger else None

    # Erros recentes
    ultimos_erros = list(
        AuditLog.objects.filter(
            categoria="erro",
            timestamp__gte=inicio_mes,
            timestamp__lt=fim_mes,
        ).order_by("-timestamp").values("timestamp", "fase", "dados")[:20]
    )

    return render(request, "pareceres/dashboard_global.html", {
        "total_julgados": total_julgados,
        "tempo_poupado_fmt": tempo_poupado_fmt,
        "total_usuarios": total_usuarios,
        "tempo_medio_geracao": tempo_medio_geracao,
        "deferidos": deferidos,
        "indeferidos": indeferidos,
        "taxa_deferimento": taxa_deferimento,
        "taxa_indeferimento": taxa_indeferimento,
        "donut_series": json.dumps([deferidos, indeferidos]),
        "grafico_datas": json.dumps(datas),
        "grafico_totais": json.dumps(totais),
        "tokens_por_provider": tokens_por_provider,
        "score_medio": score_medio,
        "taxa_interceptacao": taxa_interceptacao,
        "ultimos_erros": ultimos_erros,
        "ano_selecionado": ano,
        "mes_selecionado": mes,
        "mes_ano_input": f"{ano}-{mes:02d}",
    })
