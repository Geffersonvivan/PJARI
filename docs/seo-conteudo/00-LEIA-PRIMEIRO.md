# P-JARI — Programa de conteúdo SEO/AEO/GEO (LEIA PRIMEIRO)

> Plano para construir a camada de conteúdo do P-JARI, modelada no programa de SEO
> programático do **Gravô Meet** (`~/Documents/Gravô/plan/GerarSEOFoda/`), adaptada para Django.
>
> **Status:** plano aprovado pelo Samir em 22/12/2026. Nada implementado ainda.
> **Decisões já fechadas:** os 6 eixos abaixo; Peterson é o revisor jurídico (gate da Classe 2).

---

## 1. Por que fazer isto

- O P-JARI hoje tem só a **landing + o app**. Zero conteúdo indexável; o `base.html` não tem
  meta description, Open Graph, canonical, JSON-LD, `sitemap.xml` nem `robots.txt`. Terreno limpo.
- O **lançamento mira fevereiro/2027**. Enquanto o Peterson faz o outbound (lista de membros via
  Detran), o conteúdo constrói **autoridade**, **tráfego inbound** e presença nos **motores de
  resposta e de IA** (AEO/GEO).
- O núcleo é **CTB federal** → rankeia nacionalmente e segura a futura expansão por estado, mesmo
  com o produto hoje exclusivo de SC.

## 2. O modelo (copiado do Gravô)

Uma **"fábrica" de páginas**: os dados de cada página (texto em blocos componíveis) viram, por um
**template único**, uma página com toda a parte técnica de SEO embutida (meta, JSON-LD, breadcrumb,
FAQ, links internos, entrada no sitemap). Escala para dezenas/centenas de páginas sem refazer código.

**Princípio-guia: a fábrica antes do volume.** Primeiro o motor + 1 piloto por eixo aprovado; só
então o volume.

## 3. Metas

| Fase | Entrega | Quando |
|---|---|---|
| Sprint 0 | Motor pronto (app, template, blocos, JSON-LD, sitemap, robots, meta) + **3 páginas-piloto** revisadas | 1ª semana |
| Onda 1 | ~40 páginas publicadas (eixos 1–6) | Jan/2027 |
| Expansão | ~80+ páginas + eixo 7 (regional) | Fev/2027 em diante |

## 4. Os eixos de conteúdo

| # | Eixo | Rota | Exemplos | Schema | Classe típica |
|---|---|---|---|---|---|
| 1 | **Prazos & admissibilidade** (o core) | `/prazos/<slug>/` | prescrição punitiva, trienal, bienal, decadência (180/360), tempestividade | Article + FAQPage | 2 |
| 2 | **Modelos** | `/modelos/<slug>/` | parecer deferido, parecer indeferido, leitura de voto, relatório de sessão | Article/HowTo + FAQPage | 2 |
| 3 | **Como fazer** | `/como/<slug>/` | como julgar recurso de multa na JARI, como calcular prescrição, como fazer a leitura do voto | HowTo + FAQPage | 2 |
| 4 | **Por infração/penalidade** | `/infracoes/<slug>/` | suspensão do direito de dirigir, excesso de velocidade, alcoolemia/recusa de bafômetro, acúmulo de pontos | Article + FAQPage | 2 |
| 5 | **Glossário** | `/glossario/<slug>/` | JARI, CETRAN, admissibilidade, jeton, parecer, tempestividade | DefinedTerm + FAQPage | 1–2 |
| 6 | **Comparativos / posicionamento** | `/alternativa/<slug>/` | P-JARI vs ChatGPT para julgar, vs fazer na mão no Word | Article + FAQPage | 2 |
| 7 | **Local/regional** *(fase 2)* | `/jari/<cidade>/` | JARI de Chapecó, Pinhalzinho, São Miguel… (36 regionais DETRAN/SC) | Article + BreadcrumbList | 3 |

Começar com **3 pilotos**: um do eixo 1 (prescrição intercorrente trienal), um do eixo 2 (modelo de
leitura de voto — casa com a demanda #1 do Peterson) e um do eixo 6 (vs ChatGPT — mostra o fosso).

## 5. Matriz de autonomia / revisão

| Classe | O que é | Fluxo |
|---|---|---|
| **1** | Sem afirmação jurídica sensível (glossário leve, how-to de uso do produto) | Gera e publica |
| **2** | **Qualquer afirmação de direito** (artigo, prazo, resolução) ou sobre concorrente | Exige **fonte primária linkada + aprovação do Peterson** (`approvedBy`); fica `rascunho` até aprovar |
| **3** | Depende de insumo real (prints do sistema, dado por regional) | Bloqueado até o insumo |

Num produto **jurídico, a maioria é Classe 2** — e isso é a marca, não um estorvo: **"zero direito
inventado"**.

## 6. Guardrails (inegociáveis)

- Toda afirmação de direito **cita a fonte primária** (CTB, Resolução CONTRAN, Parecer CETRAN/SC) com
  link e **data de verificação**.
- Ancorar o conteúdo na **base normativa que o P-JARI já tem** (`docs/estudo/normas/`, 1.983 trechos
  com fonte) — mesma fonte que o RAG usa.
- Nunca "inferência": prazos e decadência vêm da **regra fixa** (como no `jari_math`), não de texto gerado.
- **Toda citação legal nos arquivos deste plano é RASCUNHO até o Peterson conferir** (há divergências
  conhecidas, ex.: Lei 14.599/2023 × 14.229/2021 na prescrição bienal — resolver com ele).
- Nunca duplicar conteúdo entre páginas (checagem de similaridade no `seo_check`).

## 7. O que NÃO fazer

- Não publicar afirmação jurídica sem fonte **e** aprovação do Peterson.
- Não gerar volume antes de a fábrica estar pronta e de **1 piloto por eixo aprovado**.
- **Não montar CI em runner pago do GitHub** (regra do Samir): o `seo_check` roda **local, antes do
  push**, igual à suíte de testes.
- Não inventar número de acórdão/jurisprudência (mesmo risco da camada Perplexity).

## 8. Definição de pronto — Sprint 0

- App `conteudo/` no ar em localhost com 1 página por eixo-piloto renderizando.
- `sitemap.xml` segmentado + `robots.txt` + JSON-LD válido (testado em validador).
- Meta/OG/canonical no `base`.
- `manage.py seo_check` passando.
- 3 pilotos **aprovados pelo Peterson**.
- Suíte de testes verde (rodar `collectstatic` antes).

## 9. Arquivos deste plano

- `00-LEIA-PRIMEIRO.md` — este (visão, eixos, matriz, guardrails).
- `01-spec-tecnica.md` — implementação em Django (app, dados, template, JSON-LD, sitemaps, `seo_check`).
- `02-planilha-mestre.csv` — backlog de páginas (a fonte da verdade do conteúdo).
