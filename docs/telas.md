# P-JARI — Referência de Telas

Documento de referência "tela a tela" do sistema P-JARI (assessoria a julgadores da JARI-SC em recursos de trânsito). Para cada tela: o que ela faz, quais regras/gates se aplicam, quais APIs ela usa e o que o julgador decide ali.

> **Fonte:** código do repositório (apps `core` e `pareceres`), lido em dez/2026. Referências no formato `arquivo:linha`.
>
> **Aviso de documentação:** `logica_julgamento.md` e `implementar.md` descrevem uma arquitetura **antiga** (engine `chat/`, `status_fase` 1–8, parecer via Gemini) que **não corresponde mais ao código**. O contrato jurídico vigente é `logica-pjari_v2.md`; a implementação real está em `pareceres/estado.py` + services. Este documento reflete o **código**, não as docs antigas.

---

## Índice

1. [Conceitos e gates globais](#1-conceitos-e-gates-globais)
2. [Autenticação e entrada](#2-autenticação-e-entrada)
3. [Home `/app/`](#3-home-app)
4. [Wizard `/processo/<pk>/` — os 6 passos](#4-wizard-processopk--os-6-passos)
5. [Dashboards (estatísticas)](#5-dashboards-estatísticas)
6. [Relatório mensal](#6-relatório-mensal)
7. [Fórum e Banco de Teses](#7-fórum-e-banco-de-teses)
8. [Billing, créditos e termos](#8-billing-créditos-e-termos)
9. [Django Admin](#9-django-admin)
10. [Telas/recursos incompletos ou órfãos](#10-telasrecursos-incompletos-ou-órfãos)

---

## 1. Conceitos e gates globais

### 1.1 Como se entra (autenticação)
Login é **Clerk only** (sem Allauth). O fluxo:
1. O usuário faz login pelo widget Clerk (JS) na landing.
2. A página `/auth-sync/` grava o cookie `__session` e redireciona para `/app/`.
3. `ClerkAuthMiddleware` (`core/middleware.py:16`) lê o JWT (header `Authorization: Bearer` **ou** cookie `__session`), valida contra o JWKS do Clerk e faz **JIT provisioning**: cria/sincroniza o `User` Django na hora.

Isento de Clerk: `/admin/`, `/health/`, `/webhooks/clerk/`, `/webhooks/stripe/` (`core/middleware.py:13`). O middleware **não bloqueia** sozinho — sem token, segue como `AnonymousUser`; quem exige login é o `@login_required` de cada view.

> **Nota de teste local:** `/admin/` é isento do Clerk. Logando no admin com um superusuário, a sessão Django vale no app inteiro — é como se testa sem Clerk.

### 1.2 Os três middlewares que "guardam" as telas
Ordem em `config/settings.py:38-52`:

| Middleware | Arquivo | O que faz |
|---|---|---|
| `ClerkAuthMiddleware` | `core/middleware.py:16` | Valida JWT e cria/sincroniza o usuário (JIT). |
| `CreditCheckMiddleware` | `core/middleware_credits.py:17` | Intercepta **só** `/processo/novo/`. `creditos_infinitos` libera; `credits <= 0` → `402` (API) ou redireciona para `/planos/`. |
| `RequireTermosMiddleware` | `core/middleware_termos.py:27` | Exige aceite dos termos **v1.0**. Superuser e páginas públicas isentos. API sob `/api/` → `403`; HTML → redireciona para `/termos/`. |

### 1.3 Créditos
- Todo `User` novo ganha um `UserProfile` por signal, com **5 créditos** default (`core/models.py:20,50`).
- Crédito é checado na **criação do processo** (middleware) e na **finalização/auditoria** (`pareceres/views.py:898`).
- `creditos_infinitos = True` ignora as duas checagens.

### 1.4 State machine do processo
`Processo.fase` é uma máquina de estados explícita (`pareceres/estado.py`). Não dá para pular fases — `avancar_fase` valida a transição e levanta erro se inválida (`pareceres/models.py:100`). Mapa fase → passo do wizard (`estado.py:69`):

| Fase | Passo |
|---|---|
| `documentos`, `documentos_extraindo` | 1 |
| `documentos_extraidos` | 2 |
| `admissibilidade`, `admissibilidade_aguardando` | 3 |
| `tese`, `tese_aguardando` | 4 |
| `parecer`, `parecer_gerando` | 5 |
| `auditoria`, `finalizado` | 6 |

---

## 2. Autenticação e entrada

### 2.1 Landing — `/`
- **View / template:** `landing_view` (`core/views_auth.py:6`) / `templates/landing.html`
- **O que faz:** página pública de marketing; injeta a `CLERK_PUBLISHABLE_KEY` para o widget de login/cadastro.
- **Regras:** nenhum gate. Se já autenticado, redireciona para `/app/`.

### 2.2 Auth-sync — `/auth-sync/`
- **View / template:** `auth_sync_view` (`core/views_auth.py:15`) / `templates/auth_sync.html`
- **O que faz:** ponte entre o Clerk (JS) e o Django — grava o cookie `__session` e manda para `/app/`.

### 2.3 Logout — `/logout/`
- **View / template:** `logout_view` (`core/views_auth.py:22`) / `templates/logout.html`
- **O que faz:** encerra sessão Django + Clerk e apaga o cookie `__session`.

### 2.4 Webhook Clerk — `/webhooks/clerk/` (sem UI)
- **View:** `clerk_webhook` (`core/webhooks.py:14`)
- **O que faz:** sincroniza usuários nos eventos `user.created/updated/deleted`. Verificação de assinatura **Svix fail-closed**: sem lib ou assinatura inválida → `403`.

---

## 3. Home `/app/`

- **View / template:** `home` (`pareceres/views.py:47`, `@login_required`) / `pareceres/templates/pareceres/home.html`
- **O que exibe:**
  - As **12 pastas mensais** ("01 - Janeiro" … "12 - Dezembro"), criadas automaticamente se não existirem (`views.py:38`).
  - Cada pasta é um chip com dropdown listando seus processos (ano + recorrente + badge **DEF/IND** por `resultado_final`), botão de excluir e link **"Gerar Relatório"**.
  - Card central com botão **"Iniciar"** → cria novo processo.
- **O que o usuário faz:** abrir um processo, criar um novo, excluir, ou gerar o relatório mensal de uma pasta.
- **Regras:** `@login_required` + termos + Clerk.

**APIs de pastas/processos** (todas `@login_required`): listar (`views.py:946`), criar (`:972`), renomear (`:992`), excluir pasta — os processos ficam órfãos, não são apagados (`:1008`), reordenar (`:1017`), mover processo entre pastas (`:1031`). Excluir processo remove os arquivos físicos + cascade (`:869`).

> **Importante:** um processo só aparece na home quando tem `pasta` definida — a atribuição à pasta é **manual** (no passo 6 "Salvar", ou via admin).

---

## 4. Wizard `/processo/<pk>/` — os 6 passos

- **Criação:** `processo_novo` (`views.py:72`). Autenticado cria `Processo(user=...)`; anônimo cria por `session_key` até 2 processos (suporte anônimo é **parcial** — ver seção 10).
- **View principal:** `processo_wizard` (`views.py:91`) → renderiza `wizard.html` no passo correspondente à fase.
- **Auto-recovery embutido** (`views.py:103`): se o processo ficou preso em `parecer`/`parecer_gerando` mas o `Parecer` já existe, avança para `auditoria`; se travado > 180s, re-dispara a geração.
- **Navbar do wizard:** botão **Fórum** sempre visível; botão **Banco de Teses** só habilita quando `fase == 'finalizado'`.
- **Sidebar de PDF:** aparece a partir do passo 2 (iframe servido por `pdf_proxy`, `views.py:146`, restrito ao dono).

### Passo 1 — Documentos
- **O que mostra:** upload do **PDF consolidado** do processo.
- **Regras:** exige fase `documentos`; só aceita `.pdf`.
- **API:** `POST /api/processo/<pk>/documentos/` (`api_documentos_upload`, `views.py:472`) → grava `Documento(tipo="consolidado")`, avança para `documentos_extraindo` e dispara a extração (Gemini). Sem broker Celery, roda síncrono.
- **Decisão do julgador:** anexar o PDF.

### Passo 2 — Dados extraídos
- **O que mostra:** os dados que o Gemini extraiu (recorrente, datas de infração/NA/NP/instauração, tipo de penalidade, páginas da defesa) com **badges de confiança** (alta/média/baixa) e o PDF ao lado para conferência.
- **APIs:** leitura `GET .../dados-extraidos/` (`views.py:423`); confirmação `POST .../confirmar-dados/` (`api_confirmar_dados`, `views.py:289`).
- **Lidos por regra fixa, sem IA (`services/leitura_pdf.py`):** número do processo, origem da suspensão, encerramento da multa e defesa prévia. A tela mostra a página de origem; o que não se confirma no PDF fica vazio e destacado.
- **Regras de validação no confirmar:**
  - Exige fase `documentos_extraidos`.
  - Salva a **data da sessão** e correções manuais do julgador.
  - Gate `validar_dados_extraidos` → `422` se houver erros (contornável com `force=true`).
  - **Confronto Gemini × julgador:** se as datas/recorrente divergirem do que o Gemini leu → `409` com a lista de divergências; precisa resolver.
  - OK → avança para `admissibilidade` e dispara o cálculo.
- **Decisão do julgador:** revisar/corrigir os dados e a data da sessão; resolver divergências.

### Passo 3 — Admissibilidade
- **O que mostra:** tabela de datas sensíveis, resultado automático, **badge da rota**, e cards de decisão do julgador por critério (tempestividade, prescrições, decadência). Botão **Recalcular** se o cálculo falhou.
- **APIs:** leitura `GET .../admissibilidade/` (`views.py:520`) devolve as flags automáticas (`is_*`/`has_*`), as do julgador (`julgador_*`) e as fundamentações; recalcular `POST .../admissibilidade/recalcular/` (`:553`); confirmar `POST .../admissibilidade/confirmar/` (`:582`).
- **Regra "julgador prevalece":** as properties `flag_*` (`models.py:210`) retornam a escolha do julgador quando preenchida (`julgador_X is not None`), senão a flag automática. O cálculo é determinístico (`pareceres/math.py` via `service_admissibilidade.py`); a IA só **redige** o texto (nunca calcula data).
- **Rotas (property `rota`, `models.py:241`), prioridade C > B > A > D:**

  | Rota | Condição | Efeito |
  |---|---|---|
  | **C** | há decadência | mérito prejudicado → vai direto ao parecer |
  | **B** | prescrição punitiva, intercorrente ou bienal | mérito prejudicado → vai direto ao parecer |
  | **A** | intempestivo (`flag_tempestivo is False`) | não conhecido → vai direto ao parecer |
  | **D** | nenhum dos acima (mérito) | segue para o passo 4 (Teses) |

  No confirmar (`views.py:650`): A/B/C **pulam as teses** (avança para `parecer`, `skip_teses`); D avança para `tese` e dispara a extração de teses.
- **Gate rígido:** decadência SIM combinada com Filtro 1 ou Filtro 2 (suspensão/cassação) é **bloqueante** e **não** é contornável por `force` (`validacao.py:166`, `views.py:626`).

### Passo 4 — Tese (só rota D)
- **O que mostra:** cards das teses extraídas, cada uma com decisão de acolhimento. Aviso "Nenhuma tese identificada" com botão "Tentar Novamente".
- **APIs:** leitura `GET .../teses/` (`views.py:703`); reextrair `POST .../teses/reextrair/` (`:722`); confirmar `POST .../teses/confirmar/` (`:751`).
- **Decisão do julgador:** acolher/rejeitar cada tese (salvo em `AnaliseTese.acolhida`). "Nenhuma tese" tende a INDEFERIDO. Confirmar avança para `parecer` e dispara a geração.

### Passo 5 — Parecer
- **O que mostra:** badge **DEFERIDO/INDEFERIDO**, o texto do parecer (gerado por IA, markdown) com **editor inline**, o provider usado e a seção de fontes/dossiê.
- **APIs:** leitura `GET .../parecer/` (`views.py:802`); salvar edição `POST .../parecer/editar/` (`:842`, grava `texto_editado`; o `conteudo_final` é o editado se existir, senão o da IA).
- **Decisão do julgador:** revisar/editar o texto e seguir para a auditoria.

### Passo 6 — Auditoria / Finalizar
- **O que mostra:** selo de **blindagem normativa** (clicável, expande o **checklist de 10 itens**), tempo de julgamento, o parecer final editável, e as ações: **Baixar PDF**, **Salvar** numa pasta mensal, **Voltar aos Processos**.
- **API:** `POST .../auditoria/finalizar/` (`views.py:889`).
- **Regras:** exige fase em `auditoria`/`parecer`/`parecer_gerando`; **consome crédito** (se não infinito e `credits <= 0` → `403`); gate `validar_parecer` com itens bloqueantes; dispara a auditoria.
- **Feedback:** `POST .../feedback/` (`views.py:1052`) grava nota 0–100, tags e notas (sem UI no fluxo atual — ver seção 10).

---

## 5. Dashboards (estatísticas)

### 5.1 Pessoal — `/estatisticas/`
- **View / template:** `estatisticas_view` (`views_stats.py:31`, `@login_required`) / `dashboard.html`
- **Exibe:** métricas do **próprio usuário** — total julgados, tempo poupado (estimado em 40 min/processo), deferidos/indeferidos e taxas, timeline diária, blindagem média, top-5 infrações, créditos.

### 5.2 Global — `/estatisticas/global/`
- **View / template:** `estatisticas_gerais_view` (`views_stats.py:127`) / `dashboard_global.html`
- **Exibe:** métricas de **todos** os processos — custos de IA por provider (tokens/latência via `AuditLog`), blindagem média, taxa de interceptação, últimos erros.
- **Gate de permissão:** só `is_superuser` **ou** `profile.can_view_global_stats` (`views_stats.py:129`); senão `403`. O link no menu só aparece sob a mesma condição.

---

## 6. Relatório mensal

### 6.1 HTML — `/relatorio/<pasta_id>/`
- **View / template:** `relatorio_mensal` (`views_relatorio.py:161`, `@login_required`) / `relatorio_mensal.html`
- **Exibe:** consolida os processos **finalizados** da pasta, 1 item por processo (`PARECER: NOME / RESULTADO`), com síntese **determinística** (`_sintese_leitura`, **sem LLM**, no formato dos resumos que o Peterson escreve para ler na sessão), votos e totais DEF/IND/Não conhecido. Filtrado por `user` (isolamento por usuário).
- **Teses não acolhidas e motivo:** bloco destacado entre a síntese e os votos, nos indeferidos e nos deferidos em que alguma tese foi recusada. Não aparece quando o mérito ficou prejudicado.
- **Campos estruturados:** abaixo dos votos, `_montar_campos` lista número, infração, penalidade, tempestividade, prescrição, decadência, datas e resultado. Seguem o banco (não o texto editado do parecer); dado ausente aparece como "Não consta".
- **Edição inline:** `POST /api/processo/<pk>/relatorio-sintese/` grava `relatorio_sintese_editada`, que prevalece sobre a síntese automática.

### 6.2 PDF — `/relatorio/<pasta_id>/pdf/`
- `relatorio_mensal_pdf` (`views_relatorio.py:168`) — gera PDF via WeasyPrint (download).

### 6.3 Export do parecer — `/processo/<pk>/pdf/exportar/`
- `exportar_parecer_pdf` (`views_pdf.py:20`, restrito ao dono) — markdown → HTML, aplica cabeçalho/rodapé de `ConfiguracaoParecer` (rodapé varia por DEFERIDO/INDEFERIDO), renderiza via WeasyPrint.

---

## 7. Fórum e Banco de Teses

Ambos são **modais** incluídos no `base.html`.

### 7.1 Fórum dos Julgadores
- **UI:** modal (`includes/forum_modal.html`); botão na navbar do wizard com badge de não-lidos.
- **APIs** (`@login_required`): listar (marca `forum_last_seen_at`), contar não-lidos, criar post, listar/criar comentários, curtir (toggle).
- **Models:** `PostForum` (com `is_pinned` e curtidas M2M), `ComentarioForum`. Sem gate além de login — qualquer julgador vê/posta.

### 7.2 Banco de Teses
- **UI:** modal (`includes/teses_modal.html`); na navbar do wizard **só após `finalizado`**; no menu do avatar, sempre.
- **APIs:** listar (minhas/comunidade/todas), criar, editar/excluir (só as próprias), importar tese pública para o banco pessoal, "usar" (incrementa contador).
- **Model:** `BancoTese` (`is_public`, `usage_count`).

---

## 8. Billing, créditos e termos

### 8.1 Planos — `/planos/`
- `planos_view` (`core/billing.py:193`, **público**) / `core/templates/core/planos.html`.
- Planos: **basic** R$49,90 / 5 créditos (avulso) e **pro** R$199,90 / 30 créditos (assinatura mensal).

### 8.2 Checkout — `/checkout/`
- `checkout_view` (`core/billing.py:52`, `@login_required`) — cria a sessão Stripe Checkout e redireciona.

### 8.3 Webhook Stripe — `/webhooks/stripe/` (sem UI)
- `stripe_webhook` (`core/billing.py:94`) — valida assinatura e processa `checkout.session.completed`: assinatura cria `Subscription` e seta créditos/is_pro; avulso soma créditos. Débito usa `select_for_update` (seguro contra corrida).

### 8.4 Termos — `/termos/` e `/termos/aceitar/`
- `termos_visualizar` / `termos_aceitar` (`core/views.py:41`, `@login_required`). Versão vigente **1.0**; o aceite grava `TermoAceite` com IP.

---

## 9. Django Admin — `/admin/`

- **`pareceres`:** Pasta, Processo (com inlines Documento/Admissibilidade/Parecer; filtros por fase/resultado), AnaliseTese, AuditLog (readonly), ConfiguracaoParecer (singleton), CacheTese.
- **`core`:** User (com `UserProfileInline`), UserProfile (`list_editable` de créditos/is_pro/creditos_infinitos/tier), TierConfig (singleton), Subscription.
- **Não registrados no admin:** `ChatMessage`, `PostForum`, `ComentarioForum`, `BancoTese`, `DocumentoNormativo`, `TermoAceite`.

---

## 10. Telas/recursos incompletos ou órfãos

Pontos factuais a ter em mente (candidatos a limpeza ou conclusão):

1. **Agente lateral (chat RAG):** os endpoints `api_agente_mensagem`/`api_agente_historico` (`views.py:1087`) e o model `ChatMessage` existem, mas **nenhum template os chama** — funcionalidade sem UI.
2. **Tipos de documento `autuacao` e `ata`:** previstos em `Documento.TIPO_CHOICES` e checados no wizard (`has_autuacao`/`has_ata`), mas o upload só aceita o **consolidado** — os outros dois nunca são preenchidos.
3. **Fluxo anônimo parcial:** `processo_novo`/`processo_wizard` aceitam anônimo por `session_key`, mas as APIs do wizard exigem `user` autenticado — o anônimo trava logo após criar o processo.
4. **Rótulo "Identificação" no stepper:** o passo 1 aparece como "Identificação", mas a fase `documentos` é upload de PDF; `sgpe` do `Processo` não é coletado por tela (fica em branco, preenchido só no admin). O número do processo (`pa`) é lido do PDF e conferido pelo julgador no passo 2.
5. **`feedback_*` do parecer:** a API existe, mas não há UI que a acione nos passos 5/6.
6. **`DocumentoNormativo`:** base do RAG, alimentada por management command (`ingerir_normativos`), sem tela nem admin.

### Riscos de correção observados (fora do escopo deste doc, para avaliação)
- **RAG fail-open:** o parecer é gerado mesmo com Vertex/Perplexity indisponíveis (`service_parecer.py:127`), apesar de a spec tratar o inventário normativo como fonte obrigatória.
- **Mapeamento suspeito na decadência:** `data_decisao_final` recebe `data_sessao` da JARI (`service_admissibilidade.py:284`), que não é a data da decisão final da penalidade — pode gerar decadência incorreta no Filtro 2.
- **`NAO_CONHECIDO` × INDEFERIDO:** intempestivo grava `resultado_final="NAO_CONHECIDO"` (`service_parecer.py:257`), mas a auditoria espera texto "INDEFERIDO" (`service_auditoria.py:89`).
- **Escritas de fase não-atômicas:** os services fazem vários `.save()` sem `transaction.atomic`.
- **JARI da assinatura:** vem do perfil do julgador (`UserProfile.jari`), pedida no passo 2 da conta nova e editável em `/minha-jari/`. Contas anteriores a 28/12/2026 ficaram com "JARI REGIONAL DE CHAPECÓ".
