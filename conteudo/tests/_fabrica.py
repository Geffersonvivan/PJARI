"""Helpers para construir páginas sintéticas nos testes."""

from conteudo.tipos import Fonte, P, PaginaSEO

_DESC_OK = (
    "Descrição de teste com comprimento válido entre cento e vinte e cento e "
    "sessenta caracteres para passar no seo_check sem qualquer problema aqui."
)


def pagina(
    *,
    id="PX-001",
    eixo="glossario",
    slug="termo-teste",
    title="Título de teste da página de conteúdo",
    description=_DESC_OK,
    h1="Título de teste",
    classe=1,
    status="publicado",
    fontes=None,
    aprovado_por="",
    corpo=None,
    **kw,
):
    return PaginaSEO(
        id=id,
        eixo=eixo,
        slug=slug,
        title=title,
        description=description,
        h1=h1,
        query="teste",
        classe=classe,
        status=status,
        updated_at="2026-12-22",
        corpo=corpo if corpo is not None else [P("Parágrafo de teste.")],
        fontes=fontes or [],
        aprovado_por=aprovado_por,
        **kw,
    )


def fonte():
    return Fonte(titulo="Fonte de teste", url="", verificado_em="2026-12-22")
