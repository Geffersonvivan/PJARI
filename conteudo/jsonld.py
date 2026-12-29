"""
Montagem do JSON-LD por página (Schema.org), em um único `@graph`.

- `Organization` global, com `@id` fixo, referenciada como `publisher` pelos
  demais nós.
- Folha: `BreadcrumbList` sempre + nó principal conforme o eixo
  (`Article` | `HowTo` | `DefinedTerm`) + `FAQPage` quando há `faq`.
- Hub: `CollectionPage` + `BreadcrumbList`.

O JSON-LD entra no `<head>` (bloco `head_extra`), FORA do `<article>`.
"""

from __future__ import annotations

import json

from django.conf import settings

from . import tipos
from .tipos import EIXOS, PaginaSEO

ORG_ID = "https://www.pjarisc.com.br/#organization"


def _site() -> str:
    return settings.SITE_URL.rstrip("/")


def _abs(path: str) -> str:
    return _site() + path


def organizacao() -> dict:
    return {
        "@type": "Organization",
        "@id": ORG_ID,
        "name": "P-JARI",
        "url": _site() + "/",
        "description": (
            "Assessoria determinística para membros julgadores da JARI — "
            "recursos de trânsito em Santa Catarina."
        ),
    }


def _publisher_ref() -> dict:
    return {"@id": ORG_ID}


def _breadcrumb(pagina: PaginaSEO, canonical: str) -> dict:
    meta = EIXOS[pagina.eixo]
    return {
        "@type": "BreadcrumbList",
        "itemListElement": [
            {
                "@type": "ListItem",
                "position": 1,
                "name": "Início",
                "item": _site() + "/",
            },
            {
                "@type": "ListItem",
                "position": 2,
                "name": meta["label"],
                "item": _abs(f"/{pagina.eixo}/"),
            },
            {
                "@type": "ListItem",
                "position": 3,
                "name": pagina.h1,
                "item": canonical,
            },
        ],
    }


def _faqpage(pagina: PaginaSEO) -> dict:
    return {
        "@type": "FAQPage",
        "mainEntity": [
            {
                "@type": "Question",
                "name": pergunta,
                "acceptedAnswer": {"@type": "Answer", "text": resposta},
            }
            for (pergunta, resposta) in pagina.faq
        ],
    }


def _passos_do_corpo(pagina: PaginaSEO) -> list:
    for b in pagina.corpo:
        if isinstance(b, tipos.Passos):
            return b.passos
    return []


def _no_principal(pagina: PaginaSEO, canonical: str) -> dict:
    base = {
        "description": pagina.description,
        "inLanguage": "pt-BR",
        "datePublished": pagina.updated_at,
        "dateModified": pagina.updated_at,
        "publisher": _publisher_ref(),
        "mainEntityOfPage": canonical,
        "url": canonical,
    }

    if pagina.eixo == "glossario":
        return {
            "@type": "DefinedTerm",
            "name": pagina.h1,
            "inDefinedTermSet": _site() + "/glossario/",
            **{k: base[k] for k in ("description", "inLanguage", "url")},
        }

    passos = _passos_do_corpo(pagina)
    if pagina.eixo == "como" or passos:
        return {
            "@type": "HowTo",
            "name": pagina.h1,
            "step": [
                {
                    "@type": "HowToStep",
                    "position": i + 1,
                    "name": passo.titulo,
                    "text": passo.texto,
                }
                for i, passo in enumerate(passos)
            ],
            **base,
        }

    return {
        "@type": "Article",
        "headline": pagina.h1[:110],
        "author": _publisher_ref(),
        **base,
    }


def _dump(graph: list) -> str:
    """Serializa com `<` escapado, para nunca fechar o <script> cedo."""
    txt = json.dumps({"@context": "https://schema.org", "@graph": graph},
                     ensure_ascii=False)
    return txt.replace("<", "\\u003c")


def jsonld_folha(pagina: PaginaSEO, canonical: str) -> str:
    graph = [organizacao(), _no_principal(pagina, canonical), _breadcrumb(pagina, canonical)]
    if pagina.faq:
        graph.append(_faqpage(pagina))
    return _dump(graph)


def jsonld_hub(eixo: str, canonical: str, paginas: list) -> str:
    meta = EIXOS[eixo]
    colecao = {
        "@type": "CollectionPage",
        "name": meta["titulo_hub"],
        "description": meta["descricao_hub"],
        "url": canonical,
        "inLanguage": "pt-BR",
        "publisher": _publisher_ref(),
        "hasPart": [
            {"@type": "WebPage", "name": p.h1, "url": _abs(p.path)} for p in paginas
        ],
    }
    breadcrumb = {
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "Início", "item": _site() + "/"},
            {"@type": "ListItem", "position": 2, "name": meta["label"], "item": canonical},
        ],
    }
    return _dump([organizacao(), colecao, breadcrumb])
