# P-JARI — Conteúdo SEO: spec técnica (Django)

> Como construir a "fábrica" de páginas no P-JARI. Equivale ao `lib/seo/` do Gravô, mas em Django.
> Ler o `00-LEIA-PRIMEIRO.md` antes.

## 1. App novo: `conteudo/`

Um app Django dedicado, registrado em `INSTALLED_APPS`, incluído no `config/urls.py`:

```python
# config/urls.py
path("", include("conteudo.urls")),
```

Estrutura:

```
conteudo/
  data/            # os textos, um arquivo por eixo
    prazos.py
    modelos.py
    como.py
    infracoes.py
    glossario.py
    alternativas.py
  tipos.py         # dataclasses PaginaSEO + blocos (equivale a lib/seo/types.ts)
  registro.py      # carrega todos os data/*.py e indexa (equivale a lib/seo/index.ts)
  blocos.py        # renderização de cada tipo de bloco → HTML seguro
  jsonld.py        # monta o JSON-LD por eixo
  sitemaps.py      # classes do django.contrib.sitemaps, uma por eixo
  views.py         # hub de cada eixo + folha (<slug>)
  urls.py
  templates/conteudo/
    pagina.html    # TEMPLATE ÚNICO de folha (equivale a SeoLeaf.tsx)
    hub.html       # índice do eixo (A-Z)
  management/commands/
    seo_check.py   # checagem de qualidade (roda antes do push)
```

## 2. Modelo de dados (não é banco — é código)

Como no Gravô, as páginas são **dados tipados em código**, não CMS. Uma `dataclass`:

```python
# conteudo/tipos.py
from dataclasses import dataclass, field

@dataclass(frozen=True)
class PaginaSEO:
    id: str              # casa com a planilha, ex. "P1-003"
    eixo: str            # "prazos" | "modelos" | "como" | "infracoes" | "glossario" | "alternativas"
    slug: str
    title: str           # <title>, <= 60 caracteres
    description: str      # meta description, 120-160 caracteres
    h1: str
    query: str           # a busca-alvo (responder no 1º parágrafo)
    classe: int          # 1 | 2 | 3 (matriz de autonomia)
    status: str          # "backlog" | "rascunho" | "publicado"
    updated_at: str      # "YYYY-MM-DD" -> vira o <lastmod> real
    corpo: list          # list[Bloco]
    faq: list = field(default_factory=list)      # list[(pergunta, resposta)]
    cta: str = ""
    relacionados: list = field(default_factory=list)   # ids/slugs do mesmo eixo
    fontes: list = field(default_factory=list)   # fontes primárias (obrigatório na Classe 2)
    aprovado_por: str = ""   # Peterson, obrigatório para publicar Classe 2

    @property
    def path(self) -> str:
        return f"/{self.eixo}/{self.slug}/"
```

Blocos componíveis (começar simples, crescer conforme a necessidade):

- `P(texto)` — parágrafo
- `H2(texto, id=...)`, `H3(...)` — subtítulos com âncora
- `UL(itens)`, `OL(itens)` — listas
- `Nota(texto)` — destaque
- `TabelaComparativa(cabecalho, linhas, rodape)` — comparativos (eixo 6)
- `BlocoCopiavel(titulo, texto, variante)` — modelo/prompt copiável (eixo 2)
- `BlocoRegulatorio(texto, fonte)` — afirmação de direito **sempre com `fonte`** (Classe 2)
- `Passos(passos)` — vira `HowTo` no JSON-LD (eixo 3)

## 3. Registro e gate de publicação

`conteudo/registro.py` carrega todos os `data/*.py`, valida ids únicos e expõe acessores:

- `publicadas()` — só `status == "publicado"` (em DEBUG, mostra `rascunho` se `SEO_PREVIEW=1`).
- `get(eixo, slug)` — a página ou `None`.
- `do_eixo(eixo)`, `relacionadas(pagina)`, `por_letra(eixo)` (índice A-Z sem acento).
- Regra dura: uma Classe 2 **não pode** ter `status="publicado"` sem `fontes` e `aprovado_por`.

## 4. Roteamento

```python
# conteudo/urls.py
app_name = "conteudo"
urlpatterns = [
    path("<slug:eixo>/", views.hub, name="hub"),
    path("<slug:eixo>/<slug:slug>/", views.folha, name="folha"),
]
```

- `trailing slash` sempre (canônico com barra; `APPEND_SLASH=True`).
- Slug inexistente → `Http404` real (nunca uma página 200 vazia).
- Só eixos conhecidos; outro valor → 404.

## 5. Template único + renderização de blocos

`templates/conteudo/pagina.html` (equivale ao `SeoLeaf.tsx`): breadcrumb → H1 → corpo (loop nos
blocos, cada um renderizado por `blocos.py` com `mark_safe` só sobre HTML que nós mesmos montamos) →
FAQ (acordeão) → relacionados → CTA. O JSON-LD entra no `{% block head_extra %}` do `base`, **fora**
do `<article>`.

O que muda entre eixos é só a **ordem dos blocos** (nos dados) e o **conjunto de JSON-LD**; o markup é
o mesmo. Reaproveitar o design system `pj-*` (sem Tailwind CDN).

## 6. SEO/AEO/GEO na página

**Head** (novo bloco no `base.html`, preenchido por cada view):
- `<title>` e `<meta name="description">` por página.
- `<link rel="canonical">` absoluto autorreferente (com barra final).
- Open Graph completo (`og:type=article`, url, title, description) + Twitter card.
- `lang="pt-BR"` (já existe).

**JSON-LD** (`conteudo/jsonld.py`), por eixo:
- `Organization` global uma vez (com `@id` fixo `https://www.pjarisc.com.br/#organization`),
  referenciado como `publisher` pelos demais nós.
- `Article` (eixos 1, 2, 4, 6), `HowTo` (eixo 3 e eixo 2 quando tem `Passos`),
  `FAQPage` (todos que têm `faq`), `DefinedTerm` (eixo 5), **`BreadcrumbList` em toda folha**,
  `CollectionPage` nos hubs.

**AEO:** FAQ estruturado em toda página; responder a `query` no 1º parágrafo; headings com âncora.

**GEO (motores de IA):** resposta direta no topo; dados estruturados ricos (tabelas, blocos
regulatórios **com fonte primária + data de verificação**); IndexNow no deploy para reindexação rápida.

**Linkagem interna:** breadcrumb até o hub, bloco "Relacionados" (4–6 irmãs), 1 CTA com UTM por
eixo. Mínimo de 5 links internos por página (validado no `seo_check`).

## 7. Sitemaps e robots (nativo do Django)

Usar `django.contrib.sitemaps`:
- Uma classe `Sitemap` por eixo (lê de `registro.publicadas()`), com `lastmod = updated_at`.
- Índice em `/sitemap.xml` apontando para `/sitemap-prazos.xml`, `/sitemap-modelos.xml`, etc.
- `robots.txt` por view simples, liberando tudo e apontando o sitemap.

## 8. `manage.py seo_check` (qualidade antes do push)

Comando que falha (exit != 0) se algo estiver errado — rodado **localmente antes do push**, junto da
suíte (não em CI do GitHub):

1. `title` <= 60, `description` 120–160, `h1` presente.
2. canonical e JSON-LD parseáveis e com campos obrigatórios.
3. >= 5 links internos por página; sem página órfã (toda folha alcançável do hub).
4. similaridade entre páginas do mesmo eixo abaixo do limite (evitar conteúdo duplicado).
5. **Classe 2 publicada sem `fontes`/`aprovado_por` → falha.**
6. slug aleatório retorna 404.

## 9. Automação (depois da fábrica)

- **Skill de geração** (equivalente ao `gravo-seo-factory`): a partir de uma linha da
  `02-planilha-mestre.csv`, emite os blocos na "fórmula" do eixo, title/description, JSON-LD, FAQ,
  relacionados e cross-links — já marcando Classe 2 como `rascunho` com `[PENDENTE FONTE]` onde faltar
  fonte primária.
- **IndexNow** no `deploy.sh` do runner da VPS (não-fatal), submetendo as URLs novas a Bing/parceiros.

## 10. Ordem de implementação

1. App + `tipos.py` + `registro.py` + 1 bloco (`P`, `H2`, `UL`).
2. View folha + template + roteamento + 404.
3. Meta/OG/canonical no `base`; JSON-LD `Article`+`BreadcrumbList`+`FAQPage`.
4. Sitemaps + robots.
5. `seo_check`.
6. Hubs (índice A-Z) + "Relacionados" + CTA.
7. Blocos ricos (comparativa, copiável, regulatório, passos) conforme os pilotos pedirem.
8. 3 pilotos → revisão do Peterson → publicar.
9. Skill de geração + volume.
