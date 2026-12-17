"""Tela do rastro de depuração da IA — só superusuário."""

from django.contrib.auth.decorators import login_required
from django.db.models import Count, Max
from django.http import HttpResponseForbidden
from django.contrib.auth.models import User
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST

from core.models import UserProfile

from .models import Processo, RastroIA


@login_required
@require_GET
def rastro_lista(request):
    if not request.user.is_superuser:
        return HttpResponseForbidden("Acesso negado.")
    processos = (
        Processo.objects.filter(rastros_ia__isnull=False)
        .annotate(chamadas=Count("rastros_ia"), ultima=Max("rastros_ia__criado_em"))
        .select_related("user")
        .order_by("-ultima")[:100]
    )
    usuarios = (
        User.objects.select_related("profile")
        .order_by("-profile__rastro_ia", "-last_login", "username")[:200]
    )
    return render(request, "pareceres/rastro_lista.html", {
        "processos": processos, "usuarios": usuarios,
    })


@login_required
@require_POST
def rastro_chave(request, user_id):
    """Liga/desliga o rastro (e o pedido de raciocínio) de um usuário."""
    if not request.user.is_superuser:
        return HttpResponseForbidden("Acesso negado.")
    alvo = get_object_or_404(User, pk=user_id)
    perfil, _ = UserProfile.objects.get_or_create(user=alvo)
    perfil.rastro_ia = request.POST.get("rastro") == "1"
    perfil.rastro_ia_raciocinio = perfil.rastro_ia and request.POST.get("raciocinio") == "1"
    perfil.save(update_fields=["rastro_ia", "rastro_ia_raciocinio"])
    return redirect("pareceres:rastro_lista")


@login_required
@require_GET
def rastro_processo(request, pk):
    if not request.user.is_superuser:
        return HttpResponseForbidden("Acesso negado.")
    processo = get_object_or_404(Processo, pk=pk)
    rastros = list(RastroIA.objects.filter(processo=processo))
    return render(request, "pareceres/rastro_processo.html", {
        "processo": processo,
        "rastros": rastros,
        "expira_em": min((r.expira_em for r in rastros), default=None),
    })
