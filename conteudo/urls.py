"""
Rotas da camada de conteúdo.

robots.txt e sitemap(s) ficam ANTES dos catch-all de eixo/folha (e, por terem
ponto no nome, nem seriam capturados pelo conversor `slug`). Incluir este módulo
por último no `config/urls.py` garante que as rotas do core/pareceres tenham
precedência; só paths não resolvidos chegam aqui, e eixo desconhecido vira 404.
"""

from django.contrib.sitemaps.views import index, sitemap
from django.urls import path

from . import views
from .sitemaps import SITEMAPS

app_name = "conteudo"

urlpatterns = [
    path("robots.txt", views.robots_txt, name="robots"),
    path(
        "sitemap.xml",
        index,
        {"sitemaps": SITEMAPS, "sitemap_url_name": "conteudo:sitemap-secao"},
        name="sitemap-indice",
    ),
    path(
        "sitemap-<section>.xml",
        sitemap,
        {"sitemaps": SITEMAPS},
        name="sitemap-secao",
    ),
    path("<slug:eixo>/", views.hub, name="hub"),
    path("<slug:eixo>/<slug:slug>/", views.folha, name="folha"),
]
