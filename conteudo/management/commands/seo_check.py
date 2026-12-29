"""
`python manage.py seo_check` — qualidade da camada de conteúdo ANTES do push.

Roda LOCALMENTE, junto da suíte (nunca em CI pago do GitHub — regra do Samir).
Sai com código != 0 se algo estiver errado, para travar o push.

Verifica, por página:
  1. title: 1..60 caracteres.
  2. description: 120..160 caracteres.
  3. h1 presente; eixo válido.
  4. >= 5 links internos (breadcrumb + CTA + relacionados + links no corpo).
  5. relacionados resolvem (sem link órfão).
  6. JSON-LD parseável, com Organization (@id fixo) e BreadcrumbList.
E, globalmente:
  7. GATE DURO: Classe 2 'publicado' sem fontes/aprovado_por → FALHA.
  8. slug aleatório e eixo inexistente → 404 (via test client).
  9. sem título/descrição duplicados (anti-conteúdo-duplicado).
"""

from __future__ import annotations

import json
import re

from django.conf import settings
from django.core.management.base import BaseCommand
from django.test import Client

from conteudo import blocos, jsonld, registro
from conteudo.jsonld import ORG_ID
from conteudo.tipos import sem_acento

_HREF_INTERNO = re.compile(r'href="(/[^"]*)"')

TITLE_MAX = 60
DESC_MIN = 120
DESC_MAX = 160
MIN_LINKS = 5


class Command(BaseCommand):
    help = "Valida a qualidade das páginas de conteúdo (roda antes do push)."

    def handle(self, *args, **options):
        erros: list[str] = []
        avisos: list[str] = []
        paginas = registro.todas()

        self.stdout.write(f"seo_check: {len(paginas)} página(s) no registro.\n")

        for p in paginas:
            rotulo = f"{p.id} ({p.path})"

            # 1. title
            n = len(p.title)
            if not (0 < n <= TITLE_MAX):
                erros.append(f"{rotulo}: title com {n} caracteres (limite {TITLE_MAX}).")

            # 2. description
            d = len(p.description)
            if not (DESC_MIN <= d <= DESC_MAX):
                erros.append(
                    f"{rotulo}: description com {d} caracteres (faixa {DESC_MIN}-{DESC_MAX})."
                )

            # 3. h1 / eixo
            if not p.h1.strip():
                erros.append(f"{rotulo}: h1 ausente.")
            if not registro.eixo_existe(p.eixo):
                erros.append(f"{rotulo}: eixo inválido {p.eixo!r}.")

            # 4 + 5. links internos e relacionados
            corpo_html = blocos.render_corpo(p.corpo)
            links_corpo = len(_HREF_INTERNO.findall(corpo_html))
            relacionadas = registro.relacionadas(p, apenas_visiveis=False)
            orfaos = [
                rid
                for rid in p.relacionados
                if registro.get_por_id(rid) is None and registro.get(p.eixo, rid) is None
            ]
            if orfaos:
                erros.append(f"{rotulo}: relacionados inexistentes: {', '.join(orfaos)}.")

            internos = 2 + (1 if p.cta else 0) + len(relacionadas) + links_corpo
            if internos < MIN_LINKS:
                erros.append(
                    f"{rotulo}: {internos} links internos (mínimo {MIN_LINKS}): "
                    f"breadcrumb 2 + cta {1 if p.cta else 0} + relacionados "
                    f"{len(relacionadas)} + corpo {links_corpo}."
                )

            # 6. JSON-LD
            canonical = settings.SITE_URL.rstrip("/") + p.path
            try:
                data = json.loads(
                    jsonld.jsonld_folha(p, canonical).replace("\\u003c", "<")
                )
                grafo = data.get("@graph", [])
                tem_org = any(
                    no.get("@type") == "Organization" and no.get("@id") == ORG_ID
                    for no in grafo
                )
                tem_bc = any(no.get("@type") == "BreadcrumbList" for no in grafo)
                if not tem_org:
                    erros.append(f"{rotulo}: JSON-LD sem Organization @id {ORG_ID}.")
                if not tem_bc:
                    erros.append(f"{rotulo}: JSON-LD sem BreadcrumbList.")
            except (ValueError, TypeError) as e:
                erros.append(f"{rotulo}: JSON-LD não parseável: {e}.")

        # 7. GATE DURO
        for g in registro.erros_gate():
            erros.append(f"GATE: {g}")

        # 8. 404 de slug/eixo inexistente
        erros.extend(self._checar_404())

        # 9. duplicidade de title/description
        erros.extend(self._checar_duplicados(paginas))

        # Relatório
        if avisos:
            self.stdout.write(self.style.WARNING(f"\n{len(avisos)} aviso(s):"))
            for a in avisos:
                self.stdout.write(f"  • {a}")

        if erros:
            self.stdout.write(self.style.ERROR(f"\n{len(erros)} problema(s):"))
            for e in erros:
                self.stdout.write(f"  ✗ {e}")
            self.stderr.write(
                self.style.ERROR("\nseo_check FALHOU — corrija antes do push.")
            )
            # Código de saída != 0
            raise SystemExit(1)

        self.stdout.write(self.style.SUCCESS("\nseo_check OK — tudo verde."))

    # ── auxiliares ───────────────────────────────────────────────────────────

    def _checar_404(self) -> list[str]:
        erros = []
        c = Client()
        alvos = {
            "/prazos/__slug_que_nao_existe_999__/": "slug aleatório sob eixo real",
            "/__eixo_inexistente_999__/": "eixo inexistente (hub)",
            "/__eixo_inexistente_999__/qualquer/": "eixo inexistente (folha)",
        }
        for url, desc in alvos.items():
            try:
                r = c.get(url, SERVER_NAME="localhost")
            except Exception as e:  # noqa: BLE001 — qualquer erro aqui é falha do check
                erros.append(f"404-check: GET {url} levantou {e!r}.")
                continue
            if r.status_code != 404:
                erros.append(f"404-check ({desc}): GET {url} devolveu {r.status_code}, esperado 404.")
        return erros

    def _checar_duplicados(self, paginas) -> list[str]:
        erros = []
        por_title: dict[str, str] = {}
        por_desc: dict[str, str] = {}
        for p in paginas:
            t = sem_acento(p.title).strip()
            d = sem_acento(p.description).strip()
            if t in por_title:
                erros.append(f"title duplicado: {p.id} == {por_title[t]}.")
            else:
                por_title[t] = p.id
            if d in por_desc:
                erros.append(f"description duplicada: {p.id} == {por_desc[d]}.")
            else:
                por_desc[d] = p.id
        return erros
