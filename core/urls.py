from django.urls import path

from . import views
from .views_dev import entrar_como_view, voltar_view
from .views_banco import banco_exportar_view, banco_view
from .views_gestao import gestao_usuario_admin_view, gestao_usuario_detalhe_view, gestao_usuarios_view

app_name = "core"

urlpatterns = [
    path("termos/", views.termos_visualizar, name="termos_visualizar"),
    path("termos/aceitar/", views.termos_aceitar, name="termos_aceitar"),
    path("api/tier-config/", views.api_tier_config, name="api_tier_config"),
    path("api/onboarding/status/", views.api_onboarding_status, name="api_onboarding_status"),
    path("api/onboarding/dismiss/", views.api_onboarding_dismiss, name="api_onboarding_dismiss"),
    path("api/indicacao/", views.api_indicacao, name="api_indicacao"),
    path("creditos/", views.creditos, name="creditos"),
    path("minha-jari/", views.minha_jari, name="minha_jari"),
    # Ferramentas de banco (superusuário)
    path("gestao/usuarios/", gestao_usuarios_view, name="gestao_usuarios"),
    path("gestao/usuarios/<int:user_id>/", gestao_usuario_detalhe_view, name="gestao_usuario_detalhe"),
    path("gestao/usuarios/<int:user_id>/admin/", gestao_usuario_admin_view, name="gestao_usuario_admin"),
    # Só local (DEBUG=True): navegar como outro usuário
    path("gestao/usuarios/<int:user_id>/entrar/", entrar_como_view, name="dev_entrar_como"),
    path("gestao/voltar/", voltar_view, name="dev_voltar"),
    path("gestao/banco/", banco_view, name="banco"),
    path("gestao/banco/exportar/", banco_exportar_view, name="banco_exportar"),
]
