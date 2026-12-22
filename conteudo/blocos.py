"""
Renderização de cada bloco para HTML seguro.

Regra de ouro: `mark_safe` só sobre HTML que NÓS montamos. Todo texto vindo dos
dados passa por `escape()`. Para permitir links internos e negrito dentro do
corpo (sem abrir XSS), há uma marcação inline mínima, processada DEPOIS do
escape:

    **negrito**                → <strong>negrito</strong>
    [[/prazos/slug/|rótulo]]   → <a href="/prazos/slug/">rótulo</a>  (só paths internos "/")

Como o escape roda primeiro, qualquer "<", ">", "&" do dado vira entidade; os
marcadores são ASCII puro e sobrevivem para a substituição controlada.
"""

from __future__ import annotations

import re

from django.utils.html import escape
from django.utils.safestring import mark_safe
from django.utils.text import slugify

from . import tipos

_LINK_RE = re.compile(r"\[\[(/[^\]|]*)\|([^\]]*)\]\]")
_BOLD_RE = re.compile(r"\*\*([^*]+)\*\*")


def _inline(texto: str) -> str:
    """Escapa o texto e aplica a marcação inline controlada. Devolve str HTML."""
    s = escape(texto or "")
    # Links internos (o path já está escapado; "/" é preservado pelo escape).
    s = _LINK_RE.sub(lambda m: f'<a href="{m.group(1)}">{m.group(2)}</a>', s)
    # Negrito
    s = _BOLD_RE.sub(lambda m: f"<strong>{m.group(1)}</strong>", s)
    return s


def _anchor(texto: str, id_: str) -> str:
    return id_ or slugify(tipos.sem_acento(texto))


def render_bloco(bloco) -> str:
    """Renderiza um bloco. Devolve HTML seguro (mark_safe)."""
    if isinstance(bloco, tipos.P):
        return mark_safe(f"<p>{_inline(bloco.texto)}</p>")

    if isinstance(bloco, tipos.H2):
        aid = _anchor(bloco.texto, bloco.id)
        return mark_safe(
            f'<h2 id="{escape(aid)}" class="c-h2">'
            f'<a class="c-anchor" href="#{escape(aid)}" aria-label="Link para esta seção">#</a>'
            f"{_inline(bloco.texto)}</h2>"
        )

    if isinstance(bloco, tipos.H3):
        aid = _anchor(bloco.texto, bloco.id)
        return mark_safe(f'<h3 id="{escape(aid)}" class="c-h3">{_inline(bloco.texto)}</h3>')

    if isinstance(bloco, tipos.UL):
        itens = "".join(f"<li>{_inline(i)}</li>" for i in bloco.itens)
        return mark_safe(f"<ul class='c-list'>{itens}</ul>")

    if isinstance(bloco, tipos.OL):
        itens = "".join(f"<li>{_inline(i)}</li>" for i in bloco.itens)
        return mark_safe(f"<ol class='c-list'>{itens}</ol>")

    if isinstance(bloco, tipos.Nota):
        var = {"info", "sucesso", "alerta"}
        v = bloco.variante if bloco.variante in var else "info"
        return mark_safe(
            f'<aside class="c-nota c-nota--{v}">{_inline(bloco.texto)}</aside>'
        )

    if isinstance(bloco, tipos.TabelaComparativa):
        thead = "".join(f"<th scope='col'>{_inline(c)}</th>" for c in bloco.cabecalho)
        linhas = []
        for linha in bloco.linhas:
            celulas = []
            for i, cel in enumerate(linha):
                tag = "th scope='row'" if i == 0 else "td"
                fim = "th" if i == 0 else "td"
                celulas.append(f"<{tag}>{_inline(cel)}</{fim}>")
            linhas.append("<tr>" + "".join(celulas) + "</tr>")
        rodape = (
            f"<figcaption class='c-tabela__cap'>{_inline(bloco.rodape)}</figcaption>"
            if bloco.rodape
            else ""
        )
        return mark_safe(
            "<figure class='c-tabela-wrap'><table class='c-tabela'>"
            f"<thead><tr>{thead}</tr></thead>"
            f"<tbody>{''.join(linhas)}</tbody>"
            f"</table>{rodape}</figure>"
        )

    if isinstance(bloco, tipos.BlocoCopiavel):
        v = "prompt" if bloco.variante == "prompt" else "modelo"
        return mark_safe(
            f'<figure class="c-copy c-copy--{v}">'
            f'<figcaption class="c-copy__head">'
            f"<span>{_inline(bloco.titulo)}</span>"
            f'<button type="button" class="c-copy__btn" data-copy>Copiar</button>'
            f"</figcaption>"
            f'<pre class="c-copy__body">{escape(bloco.texto)}</pre>'
            f"</figure>"
        )

    if isinstance(bloco, tipos.BlocoRegulatorio):
        return mark_safe(
            '<aside class="c-reg">'
            f'<p class="c-reg__texto">{_inline(bloco.texto)}</p>'
            f'<p class="c-reg__fonte"><span>Fonte primária:</span> {_inline(bloco.fonte)}</p>'
            "</aside>"
        )

    if isinstance(bloco, tipos.Passos):
        itens = []
        for passo in bloco.passos:
            itens.append(
                '<li class="c-passo">'
                f'<h3 class="c-passo__t">{_inline(passo.titulo)}</h3>'
                f'<p class="c-passo__p">{_inline(passo.texto)}</p>'
                "</li>"
            )
        return mark_safe(f'<ol class="c-passos">{"".join(itens)}</ol>')

    # Bloco desconhecido: nada vai para a página.
    return ""


def render_corpo(corpo: list) -> str:
    """Renderiza a lista de blocos do corpo."""
    return mark_safe("".join(render_bloco(b) for b in corpo))
