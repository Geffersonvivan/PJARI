"""
Sitemaps nativos do Django: uma classe por eixo, só com páginas PUBLICADAS
(estritamente `status="publicado"` e aprovadas no gate — independe do preview).
O índice `/sitemap.xml` aponta para `/sitemap-<eixo>.xml`.
"""

from __future__ import annotations

from datetime import date

from django.contrib.sitemaps import Sitemap

from . import registro
from .tipos import EIXOS


class _EixoSitemap(Sitemap):
    protocol = "https"
    changefreq = "monthly"
    priority = 0.7
    eixo: str = ""

    def items(self):
        return [
            p
            for p in registro.todas()
            if p.eixo == self.eixo
            and p.status == "publicado"
            and registro.gate_ok(p)
        ]

    def location(self, obj):
        return obj.path

    def lastmod(self, obj):
        try:
            return date.fromisoformat(obj.updated_at)
        except (ValueError, TypeError):
            return None


def _make(eixo: str) -> type:
    return type(f"Sitemap_{eixo}", (_EixoSitemap,), {"eixo": eixo})


# {"prazos": Sitemap_prazos, ...}
SITEMAPS: dict[str, type] = {eixo: _make(eixo) for eixo in EIXOS}
