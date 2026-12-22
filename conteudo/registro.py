"""
Registro das páginas de conteúdo.

Carrega todos os módulos em `conteudo/data/*.py` (cada um expõe uma lista
`PAGINAS`), valida ids únicos e expõe acessores. Equivale ao `lib/seo/index.ts`
do Gravô.

GATE DURO de publicação
-----------------------
Uma página Classe 2 (qualquer afirmação de direito, ou sobre concorrente) só é
considerada "publicável" se tiver `fontes` E `aprovado_por`. Essa trava é
aplicada em DOIS pontos, por defesa em profundidade:

1. `publicadas()` NUNCA devolve uma Classe 2 que viole o gate, mesmo que o dado
   diga `status="publicado"` — produção jamais vaza afirmação jurídica sem fonte
   e sem aprovação.
2. `erros_gate()` lista as violações para o `seo_check` FALHAR antes do push.

Rascunho em DEBUG
-----------------
`publicadas()` inclui `status="rascunho"` apenas quando `DEBUG` e a env
`SEO_PREVIEW=1` — é como se vê os pilotos em localhost antes da aprovação do
Peterson. `DEBUG` e a env são lidos a cada chamada (não no import), para os
testes poderem alterná-los com `override_settings`/`mock.patch.dict`.
"""

from __future__ import annotations

import importlib
import os
import pkgutil

from django.conf import settings

from . import data as _data_pkg
from .tipos import EIXOS, PaginaSEO, sem_acento

_cache: list[PaginaSEO] | None = None


# ── Carga ─────────────────────────────────────────────────────────────────────


def _carregar() -> list[PaginaSEO]:
    paginas: list[PaginaSEO] = []
    for mod_info in pkgutil.iter_modules(_data_pkg.__path__):
        if mod_info.name.startswith("_"):
            continue
        modulo = importlib.import_module(f"{_data_pkg.__name__}.{mod_info.name}")
        paginas.extend(getattr(modulo, "PAGINAS", []))

    # ids únicos
    vistos: dict[str, str] = {}
    for p in paginas:
        if p.id in vistos:
            raise ValueError(
                f"id duplicado no registro de conteúdo: {p.id} "
                f"(módulos {vistos[p.id]} e {p.eixo})"
            )
        vistos[p.id] = p.eixo
    return paginas


def todas() -> list[PaginaSEO]:
    """Todas as páginas conhecidas, em qualquer status."""
    global _cache
    if _cache is None:
        _cache = _carregar()
    return list(_cache)


def recarregar() -> None:
    """Invalida o cache (útil após mexer nos dados)."""
    global _cache
    _cache = None


# Hooks de teste: injetar/limpar um conjunto de páginas sintéticas.
def _set_para_teste(paginas: list[PaginaSEO]) -> None:
    global _cache
    _cache = list(paginas)


def _reset_para_teste() -> None:
    global _cache
    _cache = None


# ── Gate de publicação ────────────────────────────────────────────────────────


def gate_ok(p: PaginaSEO) -> bool:
    """
    True se a página pode, por regra, ser publicada. Classe 2 exige fontes E
    aprovado_por. Classe 1 e 3 não têm essa trava (3 é barrada por falta de
    insumo, não pelo gate jurídico).
    """
    if p.classe == 2:
        return bool(p.fontes) and bool(p.aprovado_por.strip())
    return True


def _preview_ativo() -> bool:
    return bool(settings.DEBUG) and os.environ.get("SEO_PREVIEW") == "1"


def visivel(p: PaginaSEO) -> bool:
    """
    A página deve ser servida publicamente agora?

    - "publicado": só com o gate satisfeito (Classe 2 exige fonte + aprovação).
      É a trava que impede produção de vazar afirmação jurídica não aprovada.
    - "rascunho": visível APENAS em preview (DEBUG + SEO_PREVIEW=1), e aí SEM
      exigir o gate — o preview existe justamente para ver o rascunho antes de o
      Peterson aprovar (quando ainda não há `aprovado_por`).
    """
    if p.status == "publicado":
        return gate_ok(p)
    if p.status == "rascunho":
        return _preview_ativo()
    return False


def erros_gate() -> list[str]:
    """Violações do gate duro (Classe 2 'publicado' sem fonte/aprovação)."""
    erros = []
    for p in todas():
        if p.status == "publicado" and p.classe == 2 and not gate_ok(p):
            faltando = []
            if not p.fontes:
                faltando.append("fontes")
            if not p.aprovado_por.strip():
                faltando.append("aprovado_por")
            erros.append(
                f"{p.id} ({p.path}): Classe 2 'publicado' sem {' e '.join(faltando)}."
            )
    return erros


# ── Acessores ─────────────────────────────────────────────────────────────────


def publicadas() -> list[PaginaSEO]:
    """Páginas visíveis publicamente (ver `visivel`)."""
    return [p for p in todas() if visivel(p)]


def get(eixo: str, slug: str) -> PaginaSEO | None:
    """Busca crua por eixo+slug (ignora status). O caller decide visibilidade."""
    for p in todas():
        if p.eixo == eixo and p.slug == slug:
            return p
    return None


def get_por_id(pid: str) -> PaginaSEO | None:
    for p in todas():
        if p.id == pid:
            return p
    return None


def do_eixo(eixo: str, *, apenas_visiveis: bool = True) -> list[PaginaSEO]:
    fonte = publicadas() if apenas_visiveis else todas()
    return [p for p in fonte if p.eixo == eixo]


def relacionadas(pagina: PaginaSEO, *, apenas_visiveis: bool = True) -> list[PaginaSEO]:
    """Resolve os ids em `pagina.relacionados` para páginas existentes."""
    out = []
    for rid in pagina.relacionados:
        alvo = get_por_id(rid) or get(pagina.eixo, rid)
        if alvo is None or alvo.id == pagina.id:
            continue
        if apenas_visiveis and not visivel(alvo):
            continue
        out.append(alvo)
    return out


def por_letra(eixo: str, *, apenas_visiveis: bool = True) -> list[tuple[str, list[PaginaSEO]]]:
    """Índice A-Z (sem acento) das páginas do eixo, para o hub."""
    paginas = sorted(
        do_eixo(eixo, apenas_visiveis=apenas_visiveis),
        key=lambda p: sem_acento(p.h1),
    )
    grupos: dict[str, list[PaginaSEO]] = {}
    for p in paginas:
        letra = (sem_acento(p.h1)[:1] or "#")
        if not letra.isalpha():
            letra = "#"
        grupos.setdefault(letra, []).append(p)
    return sorted(grupos.items())


def eixo_existe(eixo: str) -> bool:
    return eixo in EIXOS
