"""Dashboard de gestão de negócio/usuários — só superusuário ou can_view_global_stats."""

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponseForbidden
from django.shortcuts import render
from django.views.decorators.http import require_GET

from core.services import gestao_usuarios as g


def _pode_ver_gestao(user):
    if user.is_superuser:
        return True
    return bool(getattr(getattr(user, "profile", None), "can_view_global_stats", False))


@login_required
@require_GET
def gestao_usuarios_view(request):
    if not _pode_ver_gestao(request.user):
        return HttpResponseForbidden("Acesso negado.")

    q = request.GET.get("q", "")
    situacao = request.GET.get("situacao", "")
    lista = g.testers(q, situacao)
    return render(request, "core/gestao_usuarios.html", {
        "empresa": g.visao_empresa(),
        "saude": g.saude_produto(),
        "usuarios": g.atividade_usuarios(q),
        "testers": lista,
        "q": q,
        "situacao": situacao,
        "pagantes": g.pagantes(),
        "funil": g.funil(),
        "indicacoes": g.indicacoes(),
        "latencia": g.latencia(),
    })


@login_required
@require_GET
def gestao_usuario_detalhe_view(request, user_id):
    if not _pode_ver_gestao(request.user):
        return HttpResponseForbidden("Acesso negado.")
    detalhe = g.detalhe_usuario(user_id)
    if not detalhe:
        raise Http404("Usuário não encontrado.")
    return render(request, "core/gestao_usuario_detalhe.html", {
        "d": detalhe,
        "pode_entrar_como": settings.DEBUG and request.user.is_superuser,
    })
