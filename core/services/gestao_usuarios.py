"""Métricas de negócio para a dashboard de gestão (/gestao/usuarios/).

Só lê dados que existem de forma confiável. Não há contador de créditos usados
(o saldo inicial varia com bônus e indicações), então a tela mostra só o saldo.
"""

from decimal import Decimal

from django.contrib.auth.models import User
from django.db.models import Avg, Count, Max, Q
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


def todos_usuarios(q=""):
    """Lista TODOS os usuários cadastrados (inclui administradores, marcados)."""
    qs = (
        User.objects.select_related("profile")
        .annotate(n_processos=Count("processos", distinct=True))
        .order_by("-date_joined")
    )
    q = (q or "").strip()
    if q:
        qs = qs.filter(
            Q(username__icontains=q) | Q(email__icontains=q)
            | Q(first_name__icontains=q) | Q(last_name__icontains=q)
        )
    out = []
    for u in qs:
        prof = getattr(u, "profile", None)
        if u.is_superuser:
            situacao = "Admin"
        elif prof and prof.is_pro:
            situacao = "Assinante"
        else:
            situacao = "Testador"
        out.append({
            "nome": _nome(u),
            "email": u.email,
            "situacao": situacao,
            "creditos": None if (prof and prof.creditos_infinitos) else (prof.credits if prof else 0),
            "creditos_infinitos": bool(prof and prof.creditos_infinitos),
            "entrada": u.date_joined,
            "ultimo_acesso": u.last_login,
            "processos": u.n_processos,
        })
    return out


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
