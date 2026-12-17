"""Métricas de negócio para a dashboard de gestão (/gestao/usuarios/).

Só lê dados que existem de forma confiável. Não há contador de créditos usados
(o saldo inicial varia com bônus e indicações), então a tela mostra só o saldo.
"""

from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.db.models import Avg, Count, Max, Q, Sum
from django.utils import timezone

from core.billing import PLANS
from core.models import Indicacao, Subscription
from core.services.missoes import calcular_missoes


def _nome(user):
    return user.get_full_name().strip() or user.username


def _usuarios_base():
    return User.objects.filter(is_superuser=False).select_related("profile")


def testers(q="", situacao=""):
    """Usuários em trial: sem assinatura ativa (não-PRO), fora superusuários."""
    qs = (
        _usuarios_base()
        .filter(profile__is_pro=False)
        .annotate(n_processos=Count("processos", distinct=True))
        .order_by("-date_joined")
    )
    q = (q or "").strip()
    if q:
        qs = qs.filter(
            Q(username__icontains=q) | Q(email__icontains=q)
            | Q(first_name__icontains=q) | Q(last_name__icontains=q)
        )
    if situacao == "com_processo":
        qs = qs.filter(n_processos__gt=0)
    elif situacao == "sem_processo":
        qs = qs.filter(n_processos=0)
    return [
        {
            "nome": _nome(u),
            "email": u.email,
            "creditos": None if u.profile.creditos_infinitos else u.profile.credits,
            "creditos_infinitos": u.profile.creditos_infinitos,
            "entrada": u.date_joined,
            "ultimo_acesso": u.last_login,
            "processos": u.n_processos,
        }
        for u in qs
    ]


def _situacao(user, prof):
    if user.is_superuser:
        return "Admin"
    if prof and prof.is_pro:
        return "Assinante"
    return "Testador"


def saude_produto():
    """KPIs de produto + funil de ativação, a partir do AuditLog (atividade real)."""
    from pareceres.models import AuditLog, Processo

    agora = timezone.now()
    d7, d14, d30, d60 = (agora - timedelta(days=n) for n in (7, 14, 30, 60))

    logs = AuditLog.objects.filter(user__isnull=False)

    def ativos(desde, ate=None):
        qs = logs.filter(timestamp__gte=desde)
        if ate is not None:
            qs = qs.filter(timestamp__lt=ate)
        return qs.values("user").distinct().count()

    ativos_7d = ativos(d7)
    ativos_30d = ativos(d30)

    processos_7d = Processo.objects.filter(created_at__gte=d7).count()
    pareceres_7d = AuditLog.objects.filter(
        categoria="fase", fase="parecer_gerado", timestamp__gte=d7
    ).count()

    base = User.objects.filter(is_superuser=False)
    total = base.count()
    com_processo = base.filter(processos__isnull=False).distinct().count()
    com_parecer = base.filter(
        audit_logs__categoria="fase", audit_logs__fase="parecer_gerado"
    ).distinct().count()
    ativos_recentes = base.filter(audit_logs__timestamp__gte=d7).distinct().count()

    def pct(n):
        return round(100 * n / total) if total else 0

    funil = [
        {"titulo": "Cadastraram", "n": total, "pct": 100},
        {"titulo": "Criaram o 1º processo", "n": com_processo, "pct": pct(com_processo)},
        {"titulo": "Geraram o 1º parecer", "n": com_parecer, "pct": pct(com_parecer)},
        {"titulo": "Ativos nos últimos 7 dias", "n": ativos_recentes, "pct": pct(ativos_recentes)},
    ]
    return {
        "ativos_7d": ativos_7d,
        "ativos_7d_delta": ativos_7d - ativos(d14, d7),
        "ativos_30d": ativos_30d,
        "ativos_30d_delta": ativos_30d - ativos(d60, d30),
        "processos_7d": processos_7d,
        "pareceres_7d": pareceres_7d,
        "funil": funil,
    }


def atividade_usuarios(q=""):
    """Todos os usuários + o que cada um fez (derivado do AuditLog e dos Processos).

    'Última atividade' é o evento mais recente registrado, não presença online.
    """
    from pareceres.models import AuditLog, Processo

    qs = User.objects.select_related("profile").order_by("-date_joined")
    q = (q or "").strip()
    if q:
        qs = qs.filter(
            Q(username__icontains=q) | Q(email__icontains=q)
            | Q(first_name__icontains=q) | Q(last_name__icontains=q)
        )
    users = list(qs)
    ids = [u.id for u in users]
    agora = timezone.now()

    proc_map = {
        r["user_id"]: r
        for r in Processo.objects.filter(user_id__in=ids).values("user_id").annotate(
            n=Count("id"),
            finalizados=Count("id", filter=~Q(resultado_final="")),
        )
    }
    audit = AuditLog.objects.filter(user_id__in=ids)
    ult = {r["user_id"]: r["u"] for r in audit.values("user_id").annotate(u=Max("timestamp"))}
    pareceres = {
        r["user_id"]: r["n"]
        for r in audit.filter(categoria="fase", fase="parecer_gerado")
        .values("user_id").annotate(n=Count("id"))
    }
    decisoes = {
        r["user_id"]: r["n"]
        for r in audit.filter(categoria="decisao").values("user_id").annotate(n=Count("id"))
    }
    creditos_cons = {
        r["user_id"]: r["n"]
        for r in audit.filter(categoria="credito").values("user_id").annotate(n=Count("id"))
    }
    ia = {
        r["user_id"]: r
        for r in audit.filter(categoria="ia_request").values("user_id").annotate(
            chamadas=Count("id"), tin=Sum("input_tokens"), tout=Sum("output_tokens")
        )
    }

    out = []
    for u in users:
        prof = getattr(u, "profile", None)
        pm = proc_map.get(u.id, {})
        iam = ia.get(u.id, {})
        ultima = ult.get(u.id) or u.last_login
        miss = calcular_missoes(u)
        out.append({
            "id": u.id,
            "nome": _nome(u),
            "email": u.email,
            "situacao": _situacao(u, prof),
            "ultima_atividade": ultima,
            "frio": bool(ultima and (agora - ultima).days > 14),
            "tour": bool(prof and prof.has_seen_tour),
            "guia": bool(prof and prof.guia_concluido),
            "missoes_feitas": miss["feitas"],
            "missoes_total": miss["total"],
            "onboarding_completo": bool(prof and prof.has_seen_tour
                                        and prof.guia_concluido and miss["completo"]),
            "processos": pm.get("n", 0),
            "finalizados": pm.get("finalizados", 0),
            "pareceres": pareceres.get(u.id, 0),
            "decisoes": decisoes.get(u.id, 0),
            "creditos_consumidos": creditos_cons.get(u.id, 0),
            "ia_chamadas": iam.get("chamadas", 0),
            "ia_tokens": (iam.get("tin") or 0) + (iam.get("tout") or 0),
            "creditos": None if (prof and prof.creditos_infinitos) else (prof.credits if prof else 0),
            "creditos_infinitos": bool(prof and prof.creditos_infinitos),
            "ultimo_login": u.last_login,
            "entrada": u.date_joined,
        })
    return out


def detalhe_usuario(user_id):
    """Drill-down de um usuário: KPIs, timeline de eventos e processos."""
    from pareceres.estado import FaseProcesso
    from pareceres.models import AuditLog, Processo

    user = User.objects.select_related("profile").filter(id=user_id).first()
    if not user:
        return None
    prof = getattr(user, "profile", None)
    audit = AuditLog.objects.filter(user=user)
    procs = Processo.objects.filter(user=user).order_by("-updated_at")
    ia = audit.filter(categoria="ia_request").aggregate(
        chamadas=Count("id"), tin=Sum("input_tokens"),
        tout=Sum("output_tokens"), lat=Avg("latency_ms"),
    )
    kpis = {
        "processos": procs.count(),
        "finalizados": procs.exclude(resultado_final="").count(),
        "pareceres": audit.filter(categoria="fase", fase="parecer_gerado").count(),
        "decisoes": audit.filter(categoria="decisao").count(),
        "creditos_consumidos": audit.filter(categoria="credito").count(),
        "ia_chamadas": ia["chamadas"] or 0,
        "ia_tokens": (ia["tin"] or 0) + (ia["tout"] or 0),
        "ia_latencia_s": round(ia["lat"] / 1000, 1) if ia["lat"] else None,
        "ultima_atividade": audit.aggregate(u=Max("timestamp"))["u"] or user.last_login,
    }
    timeline = [
        {"quando": l.timestamp, "categoria": l.get_categoria_display(),
         "fase": l.fase, "processo_id": l.processo_id}
        for l in audit.order_by("-timestamp")[:50]
    ]
    processos = [
        {"id": p.id, "ref": p.pa or p.sgpe or f"#{p.id}", "fase": FaseProcesso.label(p.fase),
         "resultado": p.get_resultado_final_display() if p.resultado_final else "",
         "criado": p.created_at, "atualizado": p.updated_at}
        for p in procs[:100]
    ]
    miss = calcular_missoes(user)
    onboarding = {
        "tour": bool(prof and prof.has_seen_tour),
        "guia": bool(prof and prof.guia_concluido),
        "missoes": miss["missoes"],
        "feitas": miss["feitas"],
        "total": miss["total"],
        "completo": bool(prof and prof.has_seen_tour
                         and prof.guia_concluido and miss["completo"]),
    }
    return {
        "onboarding": onboarding,
        "user": {
            "id": user.id, "nome": _nome(user), "email": user.email,
            "situacao": _situacao(user, prof), "entrada": user.date_joined,
            "ultimo_login": user.last_login,
            "creditos": None if (prof and prof.creditos_infinitos) else (prof.credits if prof else 0),
            "creditos_infinitos": bool(prof and prof.creditos_infinitos),
        },
        "kpis": kpis,
        "timeline": timeline,
        "processos": processos,
    }


def valor_mensal(plano):
    """Valor mensal equivalente do plano, a partir de core.billing.PLANS
    (o mesmo preço enviado ao Stripe no checkout). Semestral ÷ 6."""
    cfg = PLANS.get(plano)
    if not cfg:
        return None
    return Decimal(str(cfg["price"])) / cfg.get("interval_count", 1)


def pagantes():
    agora = timezone.now()
    ativas = list(
        Subscription.objects.filter(is_active=True, data_expiracao__gt=agora)
        .select_related("user").order_by("data_expiracao")
    )
    por_plano = {}
    mrr = Decimal("0")
    for s in ativas:
        info = por_plano.setdefault(
            s.plano,
            {"plano": s.plano, "titulo": PLANS.get(s.plano, {}).get("title", s.plano),
             "assinantes": 0, "mrr": Decimal("0")},
        )
        info["assinantes"] += 1
        v = valor_mensal(s.plano)
        if v is not None:
            info["mrr"] += v
            mrr += v
    cancelados = (
        _usuarios_base().filter(profile__subscription_status="canceled")
        .order_by("-profile__subscription_expires_at")
    )
    return {
        "ativos": len(ativas),
        "por_plano": sorted(por_plano.values(), key=lambda i: -i["assinantes"]),
        "assinaturas": [
            {"nome": _nome(s.user), "email": s.user.email,
             "plano": PLANS.get(s.plano, {}).get("title", s.plano),
             "inicio": s.data_inicio, "expira": s.data_expiracao}
            for s in ativas
        ],
        "cancelados": [
            {"nome": _nome(u), "email": u.email, "expirou": u.profile.subscription_expires_at}
            for u in cancelados
        ],
        "mrr": mrr,
    }


def funil():
    """Funil de onboarding: tour + as 5 missões, por usuário (baixo tráfego)."""
    usuarios = list(_usuarios_base())
    total = len(usuarios)
    tour = sum(1 for u in usuarios if u.profile.has_seen_tour)
    contagem = {}
    titulos = {}
    completos = 0
    for u in usuarios:
        r = calcular_missoes(u)
        completos += r["completo"]
        for m in r["missoes"]:
            titulos.setdefault(m["chave"], m["titulo"])
            contagem[m["chave"]] = contagem.get(m["chave"], 0) + (1 if m["feita"] else 0)

    def pct(n):
        return round(100 * n / total) if total else 0

    etapas = [{"titulo": "Viu o tour de boas-vindas", "n": tour, "pct": pct(tour)}]
    for chave, n in contagem.items():
        # título sem o contador "(x/3)" que é específico de cada usuário
        etapas.append({"titulo": titulos[chave].split(" (")[0], "n": n, "pct": pct(n)})
    etapas.append({"titulo": "Completou as 5 missões", "n": completos, "pct": pct(completos)})
    return {"total": total, "etapas": etapas}


def indicacoes():
    convertidas = Indicacao.objects.filter(status=Indicacao.STATUS_CONVERTIDO)
    ranking = (
        convertidas.values("indicador_id", "indicador__username", "indicador__first_name",
                           "indicador__last_name", "indicador__email")
        .annotate(n=Count("id"), ultima=Max("converted_at"))
        .order_by("-n", "indicador__username")[:20]
    )
    com_link = Indicacao.objects.values("indicador_id").distinct().count()
    indicadores_que_converteram = convertidas.values("indicador_id").distinct().count()
    return {
        "links_gerados": com_link,
        "convertidas": convertidas.count(),
        "indicadores_com_conversao": indicadores_que_converteram,
        "indicadores_sem_conversao": com_link - indicadores_que_converteram,
        "taxa": round(100 * indicadores_que_converteram / com_link) if com_link else 0,
        "ranking": [
            {
                "nome": f"{r['indicador__first_name']} {r['indicador__last_name']}".strip()
                or r["indicador__username"],
                "email": r["indicador__email"],
                "convertidas": r["n"],
                "ultima": r["ultima"],
            }
            for r in ranking
        ],
    }


def visao_empresa():
    """KPIs de saúde do negócio (topo da Gestão). Baixo tráfego: itera usuários.

    Cobre: testadores, vida média da conta, créditos em poder dos testers,
    onboarding por etapa (tour, guia, missões), convidados que se cadastraram,
    conversão em assinatura, ticket médio mensal e tempo até virar cliente.
    """
    agora = timezone.now()
    usuarios = list(_usuarios_base())
    total = len(usuarios)
    testadores = [u for u in usuarios if not u.profile.is_pro]

    def pct(n):
        return round(100 * n / total) if total else 0

    # Vida da conta (dias desde o cadastro)
    idades = [(agora - u.date_joined).days for u in usuarios]
    vida_media_dias = round(sum(idades) / total) if total else 0

    # Créditos em poder dos testers (saldo atual; infinitos à parte)
    cred_vals = [u.profile.credits for u in testadores if not u.profile.creditos_infinitos]
    total_creditos = sum(cred_vals)
    media_creditos = round(total_creditos / len(cred_vals), 1) if cred_vals else 0
    infinitos = sum(1 for u in testadores if u.profile.creditos_infinitos)

    # Onboarding: as 3 etapas que configuramos
    tour = sum(1 for u in usuarios if u.profile.has_seen_tour)
    guia = sum(1 for u in usuarios if u.profile.guia_concluido)
    missoes = sum(1 for u in usuarios if calcular_missoes(u)["completo"])
    onboard_etapas = [
        {"titulo": "Viu o tour de boas-vindas", "n": tour, "pct": pct(tour)},
        {"titulo": "Concluiu o guia (simulação)", "n": guia, "pct": pct(guia)},
        {"titulo": "Completou as 5 missões", "n": missoes, "pct": pct(missoes)},
    ]

    # Convidados que se cadastraram (indicações convertidas)
    convidados_cadastrados = Indicacao.objects.filter(
        status=Indicacao.STATUS_CONVERTIDO
    ).count()

    # Assinatura: quem já virou cliente e ticket médio mensal (ARPU)
    converteram = Subscription.objects.values("user_id").distinct().count()
    taxa_conversao = pct(converteram)
    ativas = list(Subscription.objects.filter(is_active=True, data_expiracao__gt=agora))
    assinantes_ativos = len(ativas)
    mrr = sum((valor_mensal(s.plano) or Decimal("0")) for s in ativas)
    ticket_medio = (mrr / assinantes_ativos) if assinantes_ativos else None

    # Tempo entre cadastrar (testar) e a 1ª assinatura (virar cliente)
    primeira = {}
    for s in Subscription.objects.select_related("user").order_by("user_id", "data_inicio"):
        primeira.setdefault(s.user_id, (s.data_inicio, s.user.date_joined))
    dias_conv = [
        (ini - entrada).days
        for ini, entrada in primeira.values()
        if ini and entrada and (ini - entrada).days >= 0
    ]
    tempo_ate_cliente_dias = round(sum(dias_conv) / len(dias_conv), 1) if dias_conv else None

    return {
        "total_usuarios": total,
        "testadores": len(testadores),
        "vida_media_dias": vida_media_dias,
        "total_creditos": total_creditos,
        "media_creditos": media_creditos,
        "infinitos": infinitos,
        "onboard_etapas": onboard_etapas,
        "convidados_cadastrados": convidados_cadastrados,
        "converteram": converteram,
        "taxa_conversao": taxa_conversao,
        "assinantes_ativos": assinantes_ativos,
        "mrr": mrr,
        "ticket_medio": ticket_medio,
        "tempo_ate_cliente_dias": tempo_ate_cliente_dias,
    }


def latencia():
    """Tempo médio das chamadas de IA (AuditLog.latency_ms), geral e por fase."""
    from pareceres.models import AuditLog

    base = AuditLog.objects.filter(categoria="ia_request", latency_ms__gt=0)
    geral = base.aggregate(media=Avg("latency_ms"), n=Count("id"))
    por_fase = (
        base.values("fase", "model_name").annotate(media=Avg("latency_ms"), n=Count("id"))
        .order_by("fase", "model_name")
    )
    return {
        "media_s": round(geral["media"] / 1000, 1) if geral["media"] else None,
        "chamadas": geral["n"],
        "por_fase": [
            {"fase": r["fase"] or "—", "modelo": r["model_name"] or "—",
             "media_s": round(r["media"] / 1000, 1), "n": r["n"]}
            for r in por_fase
        ],
    }
