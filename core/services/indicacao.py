"""Programa de indicação: link, conversão e concessão idempotente de créditos.

Regras fechadas com o dono:
- gatilho: o usuário precisa ter 3 processos criados para ter link de indicação;
- quando uma indicação converte, o indicado ganha +5 (boas-vindas) e o indicador +5;
- teto de 10 indicações premiadas por indicador (depois disso só o indicado ganha);
- nunca conceder duas vezes ao mesmo par.
"""

import logging
import secrets

from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from core.models import Indicacao, UserProfile

_log = logging.getLogger(__name__)

CREDITOS_INDICADOR = 5
CREDITOS_INDICADO = 5
TETO_INDICACOES_PREMIADAS = 10
PROCESSOS_PARA_DESTRAVAR = 3


def pode_indicar(user):
    """Gatilho: ter pelo menos 3 processos criados."""
    return user.processos.count() >= PROCESSOS_PARA_DESTRAVAR


def _gerar_codigo():
    for _ in range(10):
        codigo = secrets.token_urlsafe(6).replace("_", "x").replace("-", "y").lower()
        if not Indicacao.objects.filter(codigo=codigo).exists():
            return codigo
    raise RuntimeError("Não foi possível gerar código de indicação único")


def obter_convite(user):
    """Devolve o convite (linha pendente) do usuário, criando-o se preciso.

    Retorna None se o usuário ainda não destravou a indicação.
    """
    if not pode_indicar(user):
        return None
    convite = Indicacao.objects.filter(indicador=user, indicado__isnull=True).first()
    if convite:
        return convite
    # Reaproveita o código de conversões antigas, se houver
    existente = Indicacao.objects.filter(indicador=user).values_list("codigo", flat=True).first()
    try:
        with transaction.atomic():
            return Indicacao.objects.create(indicador=user, codigo=existente or _gerar_codigo())
    except IntegrityError:
        return Indicacao.objects.get(indicador=user, indicado__isnull=True)


def buscar_convite_por_codigo(codigo):
    if not codigo:
        return None
    return (
        Indicacao.objects.filter(codigo=str(codigo)[:32], indicado__isnull=True)
        .select_related("indicador")
        .first()
    )


def _creditar(user_id, quantidade):
    UserProfile.objects.filter(user_id=user_id).update(credits=F("credits") + quantidade)


def converter_indicacao(indicacao, indicado_user):
    """Amarra `indicado_user` ao convite e concede os créditos, uma única vez.

    Idempotente: repetir para o mesmo par não concede de novo. Devolve a linha
    convertida, ou None se a conversão não for permitida (autoindicação).
    """
    indicador_id = indicacao.indicador_id
    if indicador_id == indicado_user.pk:
        return None

    with transaction.atomic():
        # Serializa conversões do mesmo indicador (teto) e do mesmo indicado.
        list(User.objects.select_for_update().filter(pk__in=[indicador_id, indicado_user.pk]).order_by("pk"))

        existente = Indicacao.objects.filter(indicado=indicado_user).first()
        if existente is not None:
            # Já indicado (por este ou outro indicador): nada a conceder de novo.
            return existente if existente.indicador_id == indicador_id else None

        conv = Indicacao.objects.create(
            indicador_id=indicador_id,
            indicado=indicado_user,
            codigo=indicacao.codigo,
            status=Indicacao.STATUS_CONVERTIDO,
            converted_at=timezone.now(),
        )

        _creditar(indicado_user.pk, CREDITOS_INDICADO)
        conv.creditos_indicado_concedidos = True

        premiadas = Indicacao.objects.filter(
            indicador_id=indicador_id, creditos_indicador_concedidos=True
        ).count()
        if premiadas < TETO_INDICACOES_PREMIADAS:
            _creditar(indicador_id, CREDITOS_INDICADOR)
            conv.creditos_indicador_concedidos = True

        conv.save(update_fields=["creditos_indicado_concedidos", "creditos_indicador_concedidos"])
        _log.info(
            "Indicação convertida: indicador=%s indicado=%s premiou_indicador=%s",
            indicador_id, indicado_user.pk, conv.creditos_indicador_concedidos,
        )
        return conv
