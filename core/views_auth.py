from django.conf import settings as django_settings
from django.contrib.auth import logout as auth_logout
from django.shortcuts import redirect, render

from .middleware_indicacao import COOKIE_REF, gravar_cookie_ref, sanear_codigo
from .services.indicacao import buscar_convite_por_codigo


def _nome_indicador(codigo):
    """Nome de quem convidou, a partir de um código de convite pendente.

    Devolve '' quando não há convite válido (código inválido, inexistente ou já
    usado), para a landing não mostrar o banner de convite.
    """
    if not codigo:
        return ""
    convite = buscar_convite_por_codigo(codigo)
    if convite is None or not convite.indicador_id:
        return ""
    return convite.indicador.get_full_name().strip() or "Um colega"


def landing_view(request):
    """Landing page pública. Autenticados vão direto para o app."""
    if request.user.is_authenticated:
        return redirect("pareceres:home")
    # O código chega na URL (?ref=) ou no cookie gravado por /convite/<codigo>/.
    codigo_url = sanear_codigo(request.GET.get("ref"))
    codigo = codigo_url or sanear_codigo(request.COOKIES.get(COOKIE_REF))
    response = render(request, "landing.html", {
        "CLERK_PUBLISHABLE_KEY": getattr(django_settings, "CLERK_PUBLISHABLE_KEY", ""),
        "convite_indicador": _nome_indicador(codigo),
    })
    if codigo_url:
        gravar_cookie_ref(response, codigo_url)
    return response


def convite_view(request, codigo):
    """Link curto de indicação: grava o código e manda para a landing."""
    response = redirect("landing")
    codigo = sanear_codigo(codigo)
    if codigo and not request.user.is_authenticated:
        gravar_cookie_ref(response, codigo)
    return response


def auth_sync_view(request):
    """Página interceptora: grava cookie __session e redireciona para /app/."""
    return render(request, "auth_sync.html", {
        "CLERK_PUBLISHABLE_KEY": getattr(django_settings, "CLERK_PUBLISHABLE_KEY", ""),
    })


def logout_view(request):
    """Encerra sessão Django + Clerk e redireciona à LP."""
    auth_logout(request)
    response = render(request, "logout.html", {
        "CLERK_PUBLISHABLE_KEY": getattr(django_settings, "CLERK_PUBLISHABLE_KEY", ""),
    })
    response.delete_cookie("__session")
    return response
