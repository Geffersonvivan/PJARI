"""Dashboard de gestão de negócio/usuários — só superusuário ou can_view_global_stats."""

from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden
from django.shortcuts import render
from django.views.decorators.http import require_GET

from core.services import gestao_usuarios as g


@login_required
@require_GET
def gestao_usuarios_view(request):
    if not request.user.is_superuser:
        if not getattr(getattr(request.user, "profile", None), "can_view_global_stats", False):
            return HttpResponseForbidden("Acesso negado.")

    q = request.GET.get("q", "")
    situacao = request.GET.get("situacao", "")
    lista = g.testers(q, situacao)
    return render(request, "core/gestao_usuarios.html", {
        "empresa": g.visao_empresa(),
        "usuarios": g.todos_usuarios(q),
        "testers": lista,
        "q": q,
        "situacao": situacao,
        "pagantes": g.pagantes(),
        "funil": g.funil(),
        "indicacoes": g.indicacoes(),
        "latencia": g.latencia(),
    })
