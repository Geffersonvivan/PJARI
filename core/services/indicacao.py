"""Programa de indicação: link, conversão e concessão idempotente de créditos.

Regras fechadas com o dono:
- gatilho: o usuário precisa ter 2 processos resolvidos (deferido ou indeferido) para ter link de indicação;
- quando uma indicação converte, o indicado ganha +5 (boas-vindas) e o indicador +5;
- sem teto: o indicador ganha +5 em toda conversão;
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
PROCESSOS_PARA_DESTRAVAR = 2
RESULTADOS_RESOLVIDOS = ("DEFERIDO", "INDEFERIDO")


def processos_resolvidos(user):
    return user.processos.filter(resultado_final__in=RESULTADOS_RESOLVIDOS).count()


def pode_indicar(user):
    """Gatilho: ter pelo menos 2 processos resolvidos."""
    return processos_resolvidos(user) >= PROCESSOS_PARA_DESTRAVAR


def extrato_indicacoes(user):
    """Extrato das indicações que converteram (quem se cadastrou pelo link).

    Retorna a lista de cadastros (mais recentes primeiro) e o total de créditos
    que o indicador já ganhou com eles.
    """
    qs = (
        Indicacao.objects.filter(indicador=user, status=Indicacao.STATUS_CONVERTIDO)
        .select_related("indicado")
        .order_by("-converted_at", "-created_at")
    )
    itens = []
    total = 0
    for ind in qs:
        creditos = CREDITOS_INDICADOR if ind.creditos_indicador_concedidos else 0
        total += creditos
        nome = (ind.indicado.get_full_name().strip() if ind.indicado_id else "") or "Um colega"
        itens.append({
            "nome": nome,
            "data": ind.converted_at or ind.created_at,
            "creditos": creditos,
        })
    return {"itens": itens, "total_creditos": total}


def avisos_indicador_pendentes(user):
    """Conversões cujo crédito o indicador ganhou mas ainda não foi avisado.

    Marca as linhas como avisadas e devolve o resumo para o banner (mostrado uma
    única vez por conversão). Retorna None quando não há nada novo a avisar.
    """
    pendentes = list(
        Indicacao.objects.filter(
            indicador=user,
            status=Indicacao.STATUS_CONVERTIDO,
            creditos_indicador_concedidos=True,
            indicador_avisado=False,
        )
        .select_related("indicado")
        .order_by("converted_at", "created_at")
    )
    if not pendentes:
        return None
    Indicacao.objects.filter(pk__in=[i.pk for i in pendentes]).update(indicador_avisado=True)
    nomes = [
        (ind.indicado.get_full_name().strip() if ind.indicado_id else "") or "Um colega"
        for ind in pendentes
    ]
    return {
        "quantidade": len(pendentes),
        "creditos": len(pendentes) * CREDITOS_INDICADOR,
        "primeiro_nome": nomes[0],
    }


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


def _creditar(user_id, quantidade, descricao="Indicação"):
    UserProfile.objects.filter(user_id=user_id).update(credits=F("credits") + quantidade)
    from core.models import MovimentoCredito
    from core.services.creditos import registrar_movimento

    registrar_movimento(user_id, quantidade, MovimentoCredito.MOTIVO_INDICACAO, descricao)


def converter_indicacao(indicacao, indicado_user):
    """Amarra `indicado_user` ao convite e concede os créditos, uma única vez.

    Idempotente: repetir para o mesmo par não concede de novo. Devolve a linha
    convertida, ou None se a conversão não for permitida (autoindicação).
    """
    indicador_id = indicacao.indicador_id
    if indicador_id == indicado_user.pk:
        return None

    with transaction.atomic():
        # Serializa conversões do mesmo indicador e do mesmo indicado.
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

        _creditar(indicador_id, CREDITOS_INDICADOR)
        conv.creditos_indicador_concedidos = True

        conv.save(update_fields=["creditos_indicado_concedidos", "creditos_indicador_concedidos"])
        _log.info(
            "Indicação convertida: indicador=%s indicado=%s premiou_indicador=%s",
            indicador_id, indicado_user.pk, conv.creditos_indicador_concedidos,
        )
        return conv
