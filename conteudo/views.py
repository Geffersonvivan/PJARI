"""
Views da camada de conteúdo: hub de cada eixo e folha (<slug>).

- Só eixos conhecidos; qualquer outro → Http404 real.
- Slug inexistente ou página não visível (rascunho fora do preview, ou barrada
  pelo gate) → Http404 real. Nunca uma página 200 vazia.
"""

from __future__ import annotations

from django.conf import settings
from django.http import Http404, HttpResponse
from django.shortcuts import render

from . import blocos, jsonld, registro
from .tipos import EIXOS


def _canonical(path: str) -> str:
    return settings.SITE_URL.rstrip("/") + path


def _cta_href(eixo: str) -> str:
    return f"/app/?utm_source=conteudo&utm_medium=seo&utm_campaign={eixo}"


def folha(request, eixo, slug):
    if not registro.eixo_existe(eixo):
        raise Http404("Eixo desconhecido.")
    pagina = registro.get(eixo, slug)
    if pagina is None or not registro.visivel(pagina):
        raise Http404("Página de conteúdo inexistente.")

    canonical = _canonical(pagina.path)
    meta = EIXOS[eixo]
    breadcrumb = [
        ("Início", "/"),
        (meta["label"], f"/{eixo}/"),
        (pagina.h1, pagina.path),
    ]
    ctx = {
        "pagina": pagina,
        "eixo_meta": meta,
        "corpo_html": blocos.render_corpo(pagina.corpo),
        "relacionadas": registro.relacionadas(pagina),
        "canonical": canonical,
        "jsonld": jsonld.jsonld_folha(pagina, canonical),
        "breadcrumb": breadcrumb,
        "cta_href": _cta_href(eixo),
        "is_rascunho": pagina.status != "publicado",
    }
    return render(request, "conteudo/pagina.html", ctx)


def hub(request, eixo):
    if not registro.eixo_existe(eixo):
        raise Http404("Eixo desconhecido.")
    meta = EIXOS[eixo]
    canonical = _canonical(f"/{eixo}/")
    grupos = registro.por_letra(eixo)
    paginas = registro.do_eixo(eixo)
    ctx = {
        "eixo": eixo,
        "eixo_meta": meta,
        "grupos": grupos,
        "total": len(paginas),
        "canonical": canonical,
        "jsonld": jsonld.jsonld_hub(eixo, canonical, paginas),
        "breadcrumb": [("Início", "/"), (meta["label"], f"/{eixo}/")],
    }
    return render(request, "conteudo/hub.html", ctx)


def robots_txt(request):
    linhas = [
        "User-agent: *",
        "Allow: /",
        f"Sitemap: {settings.SITE_URL.rstrip('/')}/sitemap.xml",
        "",
    ]
    return HttpResponse("\n".join(linhas), content_type="text/plain")
