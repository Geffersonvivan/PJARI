"""JARI do julgador: o nome que sai na assinatura do parecer."""
import re

from core.models import UserProfile

# O nome entra no roteiro da IA e no HTML do parecer: só letras, números e pontuação comum.
_RE_PERMITIDO = re.compile(r"(?:[^\W_]|[ .,'/()ºª°&–-])+")


class JariInvalida(ValueError):
    """Nome de JARI recusado; a mensagem é para o usuário."""


def normalizar(nome) -> str:
    nome = re.sub(r"\s+", " ", str(nome or "")).strip().upper()
    limite = UserProfile._meta.get_field("jari").max_length
    if not nome:
        raise JariInvalida("Informe o nome da sua JARI.")
    if len(nome) > limite:
        raise JariInvalida(f"O nome da JARI tem {len(nome)} caracteres e o limite é {limite}.")
    if not _RE_PERMITIDO.fullmatch(nome) or not re.search(r"[^\W\d_]", nome):
        raise JariInvalida("Use só letras, números e pontuação comum no nome da JARI.")
    return nome


def jari_do_usuario(user) -> str:
    return UserProfile.objects.filter(user=user).values_list("jari", flat=True).first() or ""


def salvar_jari(user, nome) -> str:
    """Valida e grava. Levanta JariInvalida sem gravar nada."""
    nome = normalizar(nome)
    UserProfile.objects.update_or_create(user=user, defaults={"jari": nome})
    return nome
