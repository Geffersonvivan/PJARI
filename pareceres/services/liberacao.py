"""Liberação do parecer: o ponto único onde o crédito do processo é cobrado.

Regra: nenhum parecer é lido, copiado, editado ou baixado em PDF sem que o
processo tenha pago o seu crédito. O débito acontece na primeira vez que o
texto vai ser entregue (ou na finalização, o que vier primeiro) e nunca se
repete: a marca `Processo.parecer_liberado_em` é gravada na mesma transação do
débito e do lançamento em `MovimentoCredito`.

Como a cobrança só ocorre com o parecer já gerado, não há estorno a fazer
quando a geração falha.
"""
import logging

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from core.models import MovimentoCredito, UserProfile
from core.services.creditos import registrar_movimento
from pareceres.estado import FaseProcesso
from pareceres.models import Processo, log_audit

_log = logging.getLogger(__name__)

MSG_SEM_CREDITO = (
    "Você não tem crédito disponível para liberar este parecer. "
    "Adquira créditos na página de planos para continuar."
)


class SemCredito(Exception):
    """O usuário não tem saldo para liberar o parecer deste processo."""


def _isento(processo):
    """Quem não paga: créditos infinitos, superusuário, processo sem dono/perfil."""
    user = processo.user
    if user is None or user.is_superuser:
        return True
    infinitos = (
        UserProfile.objects.filter(user_id=user.pk)
        .values_list("creditos_infinitos", flat=True)
        .first()
    )
    # Sem perfil não há saldo a debitar (mesmo comportamento da cobrança antiga).
    return infinitos is None or bool(infinitos)


def parecer_liberado(processo):
    """True se o processo já pagou (ou foi finalizado no fluxo antigo)."""
    return bool(processo.parecer_liberado_em) or processo.fase == FaseProcesso.FINALIZADO


def pode_liberar(processo):
    """Consulta sem efeito: o parecer deste processo poderá ser liberado?

    Usada antes de disparar a geração, para não gastar IA com quem está sem saldo.
    """
    if parecer_liberado(processo) or _isento(processo):
        return True
    return UserProfile.objects.filter(user_id=processo.user_id, credits__gt=0).exists()


def liberar_parecer(processo):
    """Garante que o processo pagou o crédito. Idempotente e atômico.

    Retorna True se debitou agora, False se já estava liberado ou é isento.
    Levanta SemCredito (sem alterar nada) quando não há saldo.
    """
    if parecer_liberado(processo):
        return False

    isento = _isento(processo)
    agora = timezone.now()
    with transaction.atomic():
        # A marca vem primeiro: o UPDATE condicional trava a linha do processo,
        # então duas requisições simultâneas não cobram duas vezes.
        marcou = Processo.objects.filter(
            pk=processo.pk, parecer_liberado_em__isnull=True
        ).update(parecer_liberado_em=agora)
        if not marcou:
            processo.parecer_liberado_em = (
                Processo.objects.filter(pk=processo.pk)
                .values_list("parecer_liberado_em", flat=True)
                .first()
            )
            return False

        if not isento:
            debitou = UserProfile.objects.filter(
                user_id=processo.user_id, credits__gt=0
            ).update(credits=F("credits") - 1)
            if not debitou:
                # Sai do bloco atômico desfazendo a marca.
                raise SemCredito(MSG_SEM_CREDITO)
            registrar_movimento(
                processo.user_id,
                -1,
                MovimentoCredito.MOTIVO_CONSUMO,
                f"Processo {processo.recorrente or processo.pk}",
            )

    processo.parecer_liberado_em = agora
    if not isento:
        log_audit("credito", processo=processo, fase="credito_consumido")
        _log.info("[CREDITO] Parecer liberado com débito — processo=%s", processo.pk)
    return not isento
