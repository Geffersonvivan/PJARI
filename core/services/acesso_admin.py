"""Quem é administrador do P-JARI (is_superuser), alterado pela Gestão de usuários."""

from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.db import transaction


class AcessoNegado(Exception):
    """A mudança não pode ser feita; a mensagem explica por quê."""


@transaction.atomic
def definir_admin(autor, alvo_id, tornar_admin):
    """Dá ou retira o acesso de administrador e registra quem mudou.

    Ninguém altera o próprio acesso: quem faz a mudança continua administrador,
    então o sistema nunca fica sem nenhum. As duas contas são travadas na mesma
    consulta para dois administradores não se removerem ao mesmo tempo.
    """
    contas = {u.pk: u for u in User.objects.select_for_update()
              .filter(pk__in=(autor.pk, alvo_id)).order_by("pk")}
    if not contas[autor.pk].is_superuser:
        raise AcessoNegado("Apenas administradores podem mudar este acesso.")
    alvo = contas.get(alvo_id)
    if alvo is None:
        raise User.DoesNotExist
    if alvo.pk == autor.pk:
        raise AcessoNegado("Você não pode mudar o seu próprio acesso. Peça a outro administrador.")
    if alvo.is_superuser == tornar_admin:
        return alvo

    alvo.is_superuser = tornar_admin
    campos = ["is_superuser"]
    if not tornar_admin:
        alvo.is_staff = False  # sem isso a conta ainda entraria no /admin/ do Django
        campos.append("is_staff")
    alvo.save(update_fields=campos)
    LogEntry.objects.create(
        user=autor, content_type=ContentType.objects.get_for_model(User),
        object_id=str(alvo.pk), object_repr=str(alvo)[:200], action_flag=CHANGE,
        change_message="Tornou administrador" if tornar_admin else "Removeu o acesso de administrador",
    )
    return alvo
