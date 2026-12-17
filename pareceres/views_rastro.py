"""Tela do rastro de depuração da IA — só superusuário."""

from django.contrib.auth.decorators import login_required
from django.db.models import Count, Max
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_GET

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
    return render(request, "pareceres/rastro_lista.html", {"processos": processos})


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
