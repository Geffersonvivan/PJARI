"""Entrar como outro usuário — só na máquina local (DEBUG=True).

Serve para homologar com uma cópia do banco de produção: o superusuário abre o
sistema exatamente como um usuário vê, e volta para a própria conta depois.
Com DEBUG=False as duas views respondem 404.
"""

from django.conf import settings
from django.contrib.auth import get_user_model, login
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST

SESSAO_ORIGEM = "dev_entrar_como_origem"
BACKEND = "django.contrib.auth.backends.ModelBackend"


def _logar_sem_marcar_login(request, user):
    """login() sem alterar last_login, para não sujar a cópia do banco."""
    anterior = user.last_login
    login(request, user, backend=BACKEND)
    if user.last_login != anterior:
        type(user).objects.filter(pk=user.pk).update(last_login=anterior)
        user.last_login = anterior


@require_POST
def entrar_como_view(request, user_id):
    if not settings.DEBUG:
        raise Http404
    origem_id = request.session.get(SESSAO_ORIGEM)
    atual = request.user
    if not origem_id and not (atual.is_authenticated and atual.is_superuser):
        raise Http404
    origem_id = origem_id or atual.pk

    alvo = get_object_or_404(get_user_model(), pk=user_id)
    _logar_sem_marcar_login(request, alvo)  # login() troca a sessão
    if alvo.pk != origem_id:
        request.session[SESSAO_ORIGEM] = origem_id
    return redirect("pareceres:home")


@require_POST
def voltar_view(request):
    if not settings.DEBUG:
        raise Http404
    origem_id = request.session.get(SESSAO_ORIGEM)
    if not origem_id:
        return redirect("pareceres:home")
    origem = get_object_or_404(get_user_model(), pk=origem_id)
    _logar_sem_marcar_login(request, origem)
    request.session.pop(SESSAO_ORIGEM, None)
    return redirect("core:gestao_usuarios")
