"""
Tipos da fábrica de conteúdo SEO/AEO/GEO.

Equivale ao `lib/seo/types.ts` do Gravô, em Python/dataclasses.

As páginas são DADOS TIPADOS EM CÓDIGO (não CMS, não banco): cada página é uma
`PaginaSEO` cujo `corpo` é uma lista de blocos componíveis. Um template único
(`templates/conteudo/pagina.html`) renderiza qualquer página; o que muda entre
eixos é só a ordem dos blocos e o conjunto de JSON-LD.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field


# ── Eixos de conteúdo ─────────────────────────────────────────────────────────
# A CHAVE de cada eixo é EXATAMENTE o segmento de URL (`/<eixo>/<slug>/`), para
# que `PaginaSEO.path` seja simplesmente f"/{eixo}/{slug}/".
#
# Nota de reconciliação: a planilha-mestre usa a coluna `eixo` = "alternativas",
# mas tanto a tabela de rotas quanto a coluna `url` do CSV usam "/alternativa/"
# (singular). Adotamos "alternativa" como chave do eixo para a URL pública bater
# com as duas fontes e com o `path`. O arquivo de dados continua `alternativas.py`.
EIXOS: dict[str, dict] = {
    "prazos": {
        "label": "Prazos & admissibilidade",
        "titulo_hub": "Prazos e admissibilidade",
        "descricao_hub": (
            "Prescrição, decadência e tempestividade nos recursos de trânsito — "
            "a regra fixa de cada prazo, com a fonte primária."
        ),
        "schema": "Article",
    },
    "modelos": {
        "label": "Modelos",
        "titulo_hub": "Modelos de parecer e voto",
        "descricao_hub": (
            "Estruturas de parecer, voto e relatório de sessão da JARI, prontas "
            "para adaptar ao caso concreto."
        ),
        "schema": "Article",
    },
    "como": {
        "label": "Como fazer",
        "titulo_hub": "Como fazer",
        "descricao_hub": (
            "Passo a passo das rotinas do julgador: admissibilidade, cálculo de "
            "prazos e leitura de voto."
        ),
        "schema": "HowTo",
    },
    "infracoes": {
        "label": "Por infração",
        "titulo_hub": "Por infração e penalidade",
        "descricao_hub": (
            "O que examinar em cada tipo de recurso, por infração ou penalidade, "
            "com a norma que a disciplina."
        ),
        "schema": "Article",
    },
    "glossario": {
        "label": "Glossário",
        "titulo_hub": "Glossário da JARI",
        "descricao_hub": (
            "Os termos do julgamento administrativo de trânsito explicados de "
            "forma direta."
        ),
        "schema": "DefinedTerm",
    },
    "alternativa": {
        "label": "Comparativos",
        "titulo_hub": "Comparativos e posicionamento",
        "descricao_hub": (
            "P-JARI frente às alternativas — por que a regra determinística vence "
            "a IA genérica e o trabalho manual."
        ),
        "schema": "Article",
    },
}

STATUS_VALIDOS = ("backlog", "rascunho", "publicado")


def sem_acento(texto: str) -> str:
    """Normaliza para comparação/índice A-Z: sem acento, maiúsculo."""
    nfkd = unicodedata.normalize("NFKD", texto or "")
    sem = "".join(c for c in nfkd if not unicodedata.combining(c))
    return sem.upper()


# ── Blocos componíveis ────────────────────────────────────────────────────────
# Cada bloco é uma dataclass simples (dados). A renderização para HTML seguro
# vive em `blocos.py`; o JSON-LD derivado (HowTo a partir de `Passos`) vive em
# `jsonld.py`. Mantê-los como dados puros deixa o conteúdo testável e serializável.


@dataclass(frozen=True)
class P:
    """Parágrafo. `texto` pode conter marcação inline mínima (ver blocos.py)."""

    texto: str


@dataclass(frozen=True)
class H2:
    """Subtítulo nível 2, com âncora (id) para AEO/deep links."""

    texto: str
    id: str = ""


@dataclass(frozen=True)
class H3:
    """Subtítulo nível 3, com âncora (id)."""

    texto: str
    id: str = ""


@dataclass(frozen=True)
class UL:
    """Lista não ordenada."""

    itens: list


@dataclass(frozen=True)
class OL:
    """Lista ordenada."""

    itens: list


@dataclass(frozen=True)
class Nota:
    """Destaque/aviso (callout)."""

    texto: str
    variante: str = "info"  # info | sucesso | alerta


@dataclass(frozen=True)
class TabelaComparativa:
    """Tabela de comparação (eixo alternativa)."""

    cabecalho: list          # list[str]
    linhas: list             # list[list[str]]
    rodape: str = ""


@dataclass(frozen=True)
class BlocoCopiavel:
    """Modelo/prompt copiável (eixo modelos)."""

    titulo: str
    texto: str
    variante: str = "modelo"  # modelo | prompt


@dataclass(frozen=True)
class BlocoRegulatorio:
    """
    Afirmação de direito. SEMPRE acompanhada da fonte primária — é o coração do
    "zero direito inventado". Sem `fonte`, nem instancia.
    """

    texto: str
    fonte: str

    def __post_init__(self):
        if not (self.fonte and self.fonte.strip()):
            raise ValueError(
                "BlocoRegulatorio exige `fonte` primária (afirmação de direito "
                "sem fonte é proibida)."
            )


@dataclass(frozen=True)
class Passo:
    """Um passo de um procedimento (vira HowToStep no JSON-LD)."""

    titulo: str
    texto: str


@dataclass(frozen=True)
class Passos:
    """Sequência de passos → vira `HowTo` no JSON-LD (eixo como/modelos)."""

    passos: list  # list[Passo]


# ── Fonte primária citável ────────────────────────────────────────────────────


@dataclass(frozen=True)
class Fonte:
    """Fonte primária de uma afirmação de direito, com data de verificação."""

    titulo: str
    url: str = ""
    verificado_em: str = ""  # "YYYY-MM-DD"


# ── A página ──────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class PaginaSEO:
    id: str              # casa com a planilha, ex. "P1-002"
    eixo: str            # chave em EIXOS (== segmento de URL)
    slug: str
    title: str           # <title>, <= 60 caracteres
    description: str     # meta description, 120-160 caracteres
    h1: str
    query: str           # a busca-alvo (responder no 1º parágrafo)
    classe: int          # 1 | 2 | 3 (matriz de autonomia)
    status: str          # "backlog" | "rascunho" | "publicado"
    updated_at: str      # "YYYY-MM-DD" -> vira o <lastmod> real
    corpo: list          # list[bloco]
    faq: list = field(default_factory=list)          # list[(pergunta, resposta)]
    cta: str = ""        # texto do CTA (link vai para o app)
    relacionados: list = field(default_factory=list)  # ids de outras páginas
    fontes: list = field(default_factory=list)        # list[Fonte] (obrig. Classe 2 publicada)
    aprovado_por: str = ""                            # revisor (obrig. Classe 2 publicada)

    def __post_init__(self):
        if self.eixo not in EIXOS:
            raise ValueError(f"Eixo desconhecido em {self.id}: {self.eixo!r}")
        if self.status not in STATUS_VALIDOS:
            raise ValueError(f"Status inválido em {self.id}: {self.status!r}")
        if self.classe not in (1, 2, 3):
            raise ValueError(f"Classe inválida em {self.id}: {self.classe!r}")

    @property
    def path(self) -> str:
        return f"/{self.eixo}/{self.slug}/"

    @property
    def eixo_meta(self) -> dict:
        return EIXOS[self.eixo]
