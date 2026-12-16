"""Captura do código de indicação (?ref) e conversão no primeiro acesso do novo usuário.

O cadastro acontece no Clerk (modal na landing), então o código viaja num cookie
próprio, gravado quando o visitante chega por /?ref=<codigo> ou /convite/<codigo>/.
Como o usuário Django pode ser criado por dois caminhos (JIT em ClerkAuthMiddleware
ou webhook user.created do Clerk), a conversão não depende de nenhum dos dois:
ela roda na primeira requisição autenticada que traz o cookie.
"""

import datetime
import logging
import re

from django.utils import timezone

from .services.indicacao import buscar_convite_por_codigo, converter_indicacao

_log = logging.getLogger(__name__)

COOKIE_REF = "pjari_ref"
COOKIE_REF_MAX_AGE = 30 * 24 * 3600
# Só conta como indicado quem acabou de se cadastrar; evita que um usuário
# antigo use um link para ganhar créditos.
JANELA_NOVO_USUARIO = datetime.timedelta(days=2)

_CODIGO_RE = re.compile(r"^[a-z0-9]{1,32}$")


def sanear_codigo(valor):
    valor = (valor or "").strip().lower()
    return valor if _CODIGO_RE.match(valor) else ""


def gravar_cookie_ref(response, codigo):
    response.set_cookie(
        COOKIE_REF, codigo, max_age=COOKIE_REF_MAX_AGE,
        httponly=True, samesite="Lax", secure=not _debug(),
    )


def _debug():
    from django.conf import settings
    return settings.DEBUG


class IndicacaoRefMiddleware:
    """Converte a indicação pendente no cookie quando o usuário novo se autentica."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        codigo = sanear_codigo(request.COOKIES.get(COOKIE_REF))
        consumir = False
        premiou = False
        user = getattr(request, "user", None)
        if codigo and user is not None and user.is_authenticated:
            consumir = True  # autenticado: usa (ou descarta) o código, nunca repete
            premiou = self._tentar_converter(user, codigo)
        if premiou:
            # Sinaliza para a home mostrar o banner de boas-vindas uma única vez.
            try:
                request.session["indicacao_boas_vindas"] = True
            except Exception:
                pass
        response = self.get_response(request)
        if consumir or (request.COOKIES.get(COOKIE_REF) and not codigo):
            response.delete_cookie(COOKIE_REF)
        return response

    @staticmethod
    def _tentar_converter(user, codigo):
        """Converte a indicação. Devolve True só quando premia AGORA (1ª vez)."""
        try:
            if user.date_joined < timezone.now() - JANELA_NOVO_USUARIO:
                return False
            convite = buscar_convite_por_codigo(codigo)
            if convite is None:
                return False
            from .models import Indicacao
            ja_era_indicado = Indicacao.objects.filter(indicado=user).exists()
            conv = converter_indicacao(convite, user)
            return bool(conv) and conv.indicado_id == user.pk and not ja_era_indicado
        except Exception:
            # Indicação nunca pode derrubar a requisição do usuário.
            _log.exception("Falha ao converter indicação (código=%s)", codigo)
            return False
