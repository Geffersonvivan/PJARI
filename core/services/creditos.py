"""Extrato de créditos: registra cada movimento (+/−) e lê o extrato por período."""
import datetime

from django.utils import timezone

from core.models import MovimentoCredito, UserProfile

# Janelas de tempo (dias) para o filtro do extrato.
PERIODOS = {
    "mes": ("Último mês", 30),
    "trimestre": ("Últimos 3 meses", 90),
    "semestre": ("Últimos 6 meses", 180),
    "ano": ("Último ano", 365),
}
PERIODO_PADRAO = "mes"


def registrar_movimento(user_id, delta, motivo, descricao=""):
    """Grava um lançamento no extrato de créditos.

    Deve ser chamado DEPOIS de o saldo mudar, para que `saldo_depois` reflita o
    saldo já atualizado. delta 0 é ignorado.
    """
    if not delta:
        return None
    saldo = (
        UserProfile.objects.filter(user_id=user_id)
        .values_list("credits", flat=True)
        .first()
    )
    return MovimentoCredito.objects.create(
        user_id=user_id,
        delta=delta,
        motivo=motivo,
        descricao=(descricao or "")[:200],
        saldo_depois=saldo,
    )


def extrato(user, periodo=PERIODO_PADRAO):
    """Movimentos do período + totais (entrou, saiu, consumido)."""
    if periodo not in PERIODOS:
        periodo = PERIODO_PADRAO
    dias = PERIODOS[periodo][1]
    desde = timezone.now() - datetime.timedelta(days=dias)
    movimentos = list(
        user.movimentos_credito.filter(created_at__gte=desde).order_by("-created_at")
    )
    entrou = sum(m.delta for m in movimentos if m.delta > 0)
    saiu = -sum(m.delta for m in movimentos if m.delta < 0)
    consumido = -sum(
        m.delta
        for m in movimentos
        if m.delta < 0 and m.motivo == MovimentoCredito.MOTIVO_CONSUMO
    )
    return {
        "periodo": periodo,
        "periodos": PERIODOS,
        "movimentos": movimentos,
        "entrou": entrou,
        "saiu": saiu,
        "consumido": consumido,
    }
