# Planejamento — próxima sessão de trabalho

> Resumo para abrir a sessão. 6 frentes, ancoradas no que já existe no código.
> **Decisões que preciso do Samir estão marcadas com 👉 — sem elas, três frentes ficam paradas.**

> **Estado da execução (16/12 — tudo no `main` LOCAL, SEM push; 11 commits à frente da origin):**
> - ✅ **Frente 5** (painel da home) · ✅ **Frente 1** (onboarding + indicação) · ✅ **Frente 2** (dashboard `/gestao/usuarios/`). Suíte **217 testes OK**.
> - ✅ **Frente 4** (UX) integrada no `main` (suíte **229 OK**) · 🗄️ **Frente 3** (Stripe) → backlog.
> - 🔄 **Ajustes pedidos na frente 1 (16/12, após ver a demo):** gatilho = **2 processos RESOLVIDOS** (não "3 criados"); indicação **ilimitada** (remover o teto de 10); card de missões vira **widget flutuante arrastável** (tipo tag de feedback/dock do Mac, recolhível, menos intrusivo — hoje é grade no topo); linha de comunidade **sem contagem de pessoas** → dado agregado **rotativo** por abertura (processos resolvidos / tempo médio de geração / % deferido / % indeferido da base).
> - ✅ **Fluxo de cadastro do convidado por link (feito, 16/12):** a landing (`/convite/<codigo>/` ou `/?ref=`) mostra **o nome de quem convidou** + "ganhe +5 créditos" (faixa verde no topo; `core/views_auth.py` resolve o nome por `buscar_convite_por_codigo`, lendo o código da URL ou do cookie). No 1º `/app/`, o `IndicacaoRefMiddleware` marca um flag de sessão quando premia pela 1ª vez, e a `home` mostra um **banner de boas-vindas** uma única vez. +6 testes (suíte **240 OK**). ⚠️ O signup em si é no **Clerk (vazio no local)** → o modal de cadastro só valida em staging/produção; a faixa, o cookie, a conversão e o banner estão testados (test client) e a faixa foi vista no navegador.
> - Pendências a decidir: bug pré-existente do gate de termos (`EXEMPT_PATHS` tem `"/"` → `startswith` isenta tudo).
> - Verificação visual (tour, card de missões, dashboard) pendente no `localhost:8000` — Clerk vazio no local impede login por aqui.

## Panorama (o essencial)

| # | Frente | Já existe | Falta | Depende de você |
|---|--------|-----------|-------|-----------------|
| 1 | Onboarding + CS gamificado | flag `has_seen_tour` + APIs status/dismiss; "ajuda da tela" por tela; home = upload | tour guiado, progresso/missões, **indicação (referral)** e recompensa em créditos | ✅ decidido (3 processos; ambos ganham; teto 10; tour+checklist) |
| 2 | Dashboard de admin | `dashboard_global` (IA/custo/latência), `banco` (SQL), `can_view_global_stats` | visão **centrada em usuário**: testers, pagantes, funil de onboarding, tempo médio | ✅ v1 completa (depende dos dados da frente 1) |
| 3 | Testes com Stripe | recorrência mensal/semestral + webhook (código pronto, 183 testes OK) | validar ponta a ponta em modo teste | 🗄️ **backlog** (decisão do Samir, 16/12) |
| 4 | Melhorias de UX | home-upload, identidade verde | 4 base + alto impacto (passo 2 mobile, texto cru, WhatsApp, contraste) + polimento + upsell/indicação em planos | ✅ itens escolhidos; roda **depois da frente 1** (mesmas áreas) |
| 5 | Painel do advogado na home | dados por usuário já existem (processos, deferido/indeferido, créditos, tempo) | **Camada A** (números dele, barata) + **Camada B** (contador neutro de comunidade já; comparativo individual depois) | ✅ decidido; comparativo individual pra quando houver massa |
| 6 | Resumo para a sessão | — | este documento | — |

**Ordem sugerida:** 3 (rápido, destrava billing) → fundação de dados de 1+2 → 1 (onboarding+indicação) → 2 (dashboard) → 5 (painel da home, barato e visível) → 4 (contínuo, intercalado).

---

## 1. Onboarding + CS totalmente automatizado (gamificado)

**Objetivo:** usuário novo entra, entende sozinho como usar e, durante o teste, é guiado por uma mecânica gamificada — incluindo indicação que dobra os créditos de teste.

**Já no código:** `UserProfile.has_seen_tour` + `api/onboarding/status|dismiss`; créditos (`UserProfile.credits`, default 5); ajuda contextual por tela (botão flutuante). Não há tour guiado, nem progresso por missões, nem indicação.

**A construir:**
- **Tour guiado no 1º acesso** — explica as pastas por mês, os 6 passos do wizard, o "?" de ajuda, fórum e banco de teses.
- **Progresso / missões** — estado por usuário: (a) subiu 1º PDF, (b) finalizou 1º processo, (c) completou X processos, (d) convidou alguém, (e) o convidado se cadastrou. Barra/checklist visível durante o teste.
- **Indicação (referral)** — código/link único por usuário; modelo `Indicacao` (indicador, indicado, status pendente/convertido, créditos concedidos, datas); ao converter, concede o bônus de forma idempotente (mesma mecânica de créditos do billing). Capturar o `?ref=` **antes** do cadastro no Clerk e amarrar no 1º login.

✅ **Decisões (fechadas com o Samir):**
1. **Gatilho = 3 processos** preenchidos destravam a indicação (indicação de quem já viu valor).
2. **Recompensa — os dois ganham:** ao converter uma indicação, o **indicador** ganha +5 créditos **e** o **indicado** ganha um bônus de boas-vindas (também +5, salvo decisão diferente na hora de implementar). Concessão idempotente, pela mesma mecânica de créditos do billing.
3. **Teto = 10** indicações premiadas por usuário (anti-abuso).
4. **Formato = tour no 1º acesso + checklist fixo de missões** durante o trial.

**Implicação de créditos:** com "os dois ganham" + teto 10, o custo máximo por indicador é ~50 créditos concedidos a ele + 5 por indicado. Como hoje só há testers (sem usuários reais pagando), o risco de custo é baixo no trial; revisar o teto antes de abrir ao público.

**Esboço técnico:** modelo `Indicacao`; progresso via contadores no `UserProfile` ou modelo de eventos; endpoints p/ gerar código, registrar indicado, atualizar progresso ao finalizar processo, conceder crédito; UI em `pj-*` (tokens verdes). Atenção ao fluxo Clerk no cadastro.

---

## 2. Dashboard de administradores

**Objetivo:** ver quem está testando, pagantes, andamento do onboarding/CS e tempo médio de geração.

**Já no código:** `dashboard_global` (/estatisticas/global/) é centrada em **IA/processos** (custo, latência, erros). Esta nova é centrada em **usuários/negócio**.

**Métricas:**
- **Testers (trial):** quem está testando, créditos usados/restantes, entrada, último acesso, nº de processos.
- **Pagantes:** assinantes ativos por plano, expiração, cancelados, MRR aproximado.
- **Funil onboarding/CS:** quantos viram o tour, completaram cada missão, converteram indicação *(vem da frente 1)*.
- **Tempo médio de geração:** do `AuditLog.latency_ms` agregado (por fase/processo). **Não** usar created_at→finalizado: o `Processo` não tem carimbo confiável de "finalizado em".
- **Indicações:** ranking de quem mais indicou, taxa de conversão.

✅ **Decisão: v1 completa.** Entra tudo de uma vez: lista de usuários + status trial/pagante + nº de processos + **tempo médio de geração** (do `AuditLog.latency_ms`, que é fonte honesta — ≠ do "tempo de resolução" que não tem carimbo) + **funil de onboarding** + **conversão de indicações**.
**Dependência:** o funil de onboarding e as indicações só têm dado depois que a **frente 1** estiver construída (modelo `Indicacao` + contadores de progresso). Então a dashboard v1 vem **depois** da frente 1 — ou nasce com os blocos de usuários/pagantes/tempo e ganha os de funil/indicação assim que a frente 1 gravar esses dados.

**Esboço técnico:** nova view admin (ex.: `/gestao/usuarios/`), só superuser/`can_view_global_stats`; agrega `UserProfile` + `Subscription` + `Processo` + `AuditLog` (+ `Indicacao`); cards-resumo no topo + tabela filtrável; estilo `pj-*`.

---

## 3. Testes com Stripe

> 🗄️ **Em backlog (decisão do Samir, 16/12).** Retomar quando ele quiser; só depende das chaves de teste + 2 eventos no webhook.

**Objetivo:** validar a cobrança recorrente de ponta a ponta em modo teste.

**Já no código:** checkout `mode=subscription` + webhook (`checkout.session.completed`, `invoice.payment_succeeded`→renovação, `customer.subscription.deleted`→cancelamento). 183 testes passando. Esforço baixo — é configurar e exercitar.

👉 **Preciso de você:**
1. **Chaves de teste** do Stripe (`pk_test`/`sk_test`) no ambiente.
2. No painel do Stripe (modo teste), adicionar ao webhook os eventos `invoice.payment_succeeded` e `customer.subscription.deleted`.
3. Rodar com cartões de teste: assinar mensal e semestral → conferir créditos; simular renovação (test clock) → re-concessão; cancelar → status/limpeza; conferir `subscription_expires_at`.

---

## 4. Melhorias de experiência do usuário

**Objetivo:** polir a experiência. É um balde contínuo — manter um backlog priorizado, não sair mexendo sem lista.

**Feito:** home = campo de upload; identidade verde sem Tailwind CDN; remoção do "?" duplicado; botões `pj-btn` corrigidos.

✅ **Design critique feito** (relatório em `docs/DESIGN-CRITIQUE.md`, 6 prints em `docs/img-critique/`). O Samir escolheu os itens abaixo.

### Já confirmados antes do critique
- **Overflow no mobile** — barra de 12 meses + stepper de 6 passos estouram a largura em ~375px (confirmado pelo critique: o mês atual fica fora da tela, a página rola 579px contra 375px, selo "FORA DO PRAZO" cortado).
- **Erro de upload claro** — mensagem legível para PDF inválido / grande demais (hoje genérico).
- **`alert()` → toasts** — trocar pop-ups do navegador por avisos `pj-*` (verde).
- **Empty states coerentes** com a nova home-upload.

### Novos escolhidos — alto impacto
- **Passo 2 inutilizável no mobile** (375px) — PDF e formulário lado a lado, campos cortados (texto 1 palavra por linha). Precisa empilhar no mobile.
- **Texto técnico cru na Admissibilidade** ⚠️ — vazam placeholders `[DECISAO_ADMISSIBILIDADE_X:VALOR]`, a frase "O Python calculou…" e datas ISO. **Investigação feita:** esses placeholders são emitidos de propósito pelo prompt da **fase 3** (`pareceres/prompts/phase_3.py`), para serem substituídos/limpos no pós-processamento; "O Python calculou" também vem do texto do prompt da fase 3. Ou seja, **não é CSS** — é verificar se a limpeza/substituição dos placeholders roda nos processos **atuais** (o processo 72 é antigo). **Começar por DIAGNÓSTICO** (achar onde os placeholders são tratados e se processos novos ainda vazam) antes de corrigir.
- **Botão WhatsApp cobrindo conteúdo** — o botão flutuante esconde o fim de avisos e parte do botão "Assinar" no mobile.
- **Contraste do cinza** `#9CA3AF` (2,54:1 < 4,5:1) — meses sem processo, dica do PDF, passos futuros do stepper.

### Novos escolhidos — polimento
- **Acentos faltando nos passos 1–3** — "Iniciar Analise", "Data da Sessao", "Fundamentacao do calculo", "Prescricao", "Suspensao" (home/stepper/planos já corretos).
- **/planos mostra "Assinar"/"Testar grátis" para quem já é PRO** — deveria mostrar o estado de assinante.
- **Logo "P-JARI" quebra em 2 linhas no mobile.**

### Novo pedido do Samir (produto, não só UX)
- **Em `/planos`: upsell + área de indicação** ("indique e ganhe créditos"). Surface do referral da **frente 1** dentro de planos + um upsell. **Depende da frente 1** (o referral precisa existir). Entra depois que a frente 1 fechar.

### Fora desta rodada (parkado)
- **Dropdown do mês com dado errado** (sessão de 29/05 aparecendo em "Dezembro"; "2026" no lugar do resultado) — não selecionado agora, mas **pode ser bug de agrupamento**: reavaliar se reaparecer.
- Outros "médios" do critique não escolhidos: painel de PDF em branco sem erro (pode ser artefato local — arquivo ausente no disco), passos concluídos do stepper não clicáveis.

**Sequenciamento:** a frente 4 mexe em home/wizard/stepper/planos — **as mesmas áreas da frente 1** (checklist/tour na home, e o referral em planos). Para evitar conflito de merge e gasto em paralelo, a **frente 4 roda depois da frente 1 fechar**. O design critique em si já foi (só levantamento).

---

## 5. Painel do advogado na tela inicial

**Objetivo:** na home, o usuário bater o olho e ver alguns números que **fazem sentido pra ele** — não um painel técnico. O usuário é advogado, não é de tecnologia: um monte de dado para não dizer nada só atrapalha. Poucos números, bem escolhidos, em linguagem dele.

**O princípio (o que mais importa aqui):** o risco não é *falta* de dado — os dados por usuário já existem. O risco é **excesso**. Métrica de IA (tokens, latência, custo, modelo) é bastidor e **não entra** nesta tela. Entra o que o advogado entende de imediato: trabalho feito, resultado, e quanto ainda pode usar.

**Já no código:** por usuário dá para contar `Processo` (total e por fase/resultado — deferido/indeferido), `UserProfile.credits` (restantes) e `creditos_infinitos`, datas de created_at/finalizado para tempo médio e "este mês". A home hoje é só o campo de upload + as pastas por mês.

O painel tem **duas camadas** — a de cima é barata e sai já; a de baixo depende de base de usuários e de uma decisão de privacidade.

### Camada A — os números do próprio advogado (v1, barata)

Decidido com o Samir — entram **4 números**:
- **Processos resolvidos** — quantos ele já finalizou (o número de orgulho).
- **Deferidos × indeferidos** — o placar do resultado, em palavra, não em gráfico técnico.
- **Créditos restantes** — quanto do teste ainda resta (ou "ilimitado" se `creditos_infinitos`).
- **Tempo médio de resolução** — média de created_at→finalizado dos processos dele, em linguagem simples ("em média, X min por processo"). Só exibir com uma base honesta de processos (ex.: a partir de 2–3 finalizados); com 0–1, esconder esse card em vez de mostrar número frágil. **Sem inventar número na tela.**

Decisões já fechadas:
- **1º acesso (0 processos):** em vez de painel zerado, **empty state** convidando a subir o 1º PDF (casa com a frente 1 de onboarding).
- **Clique:** na v1 os números são **só informativos** (clicável — ex.: "deferidos" → lista filtrada — fica pra v2).

**Forma:** faixa discreta de 4 "cards-número" no topo da home, acima/ao lado do campo de upload, estilo `pj-*` (verde), sem poluir o gesto de soltar o PDF. Em tela estreita, linha rolável ou poucos números empilhados.

**Esboço técnico:** agregação simples na view da home a partir de `Processo` + `UserProfile` do usuário logado; cards `pj-*` no topo do `home.html`; sem modelo novo, sem IA. Barato e de alta visibilidade.

### Camada B — comunidade / comparativo ("efeito Strava") — *quando houver base de usuários*

**Objetivo:** dar ao advogado a sensação de que faz parte de uma comunidade ativa e que está indo bem — competição leve, **sem premiação**, como o Strava mostra "você foi mais rápido que X% neste segmento". Ex.: *"você está entre os que mais resolvem processos este mês"*, *"seu tempo médio está acima da média da comunidade"*, *"N advogados usaram o P-JARI esta semana"*.

**⚠️ Dois cuidados que definem se isso entra:**
1. **Precisa de massa.** Comparação só motiva com vários usuários ativos. Hoje em produção **só há testers** — com 3–4 pessoas, ranking fica vazio e dá o efeito contrário (parece deserto). Então esta camada entra **depois** de ter base real, ou começa só pelo item neutro que já funciona com pouca gente: *"N pessoas usando / N processos resolvidos na plataforma"* (prova de comunidade, sem comparar indivíduos).
2. **Privacidade.** Comparar advogados pelos dados de processo deles é sensível. O caminho seguro é **sempre anônimo e agregado** — "você está entre os 20% que mais resolvem", "acima da média" — **nunca** nomear ou expor outro usuário ("você resolveu mais que o Dr. Fulano"). Dados de terceiros são privados.

**Decidido:** entra **já**, mas começando **só pelo contador neutro de comunidade** — ex.: *"N advogados usando o P-JARI"* / *"N processos já resolvidos na plataforma"*. É prova de comunidade que funciona com pouca gente e não compara nem expõe ninguém. O **comparativo individual** (percentil / "acima da média") fica reservado pra quando houver massa de usuários.

👉 **Decisões pendentes (só quando o comparativo individual for ativado, não agora):**
1. Confirmar o formato **anônimo/agregado** (percentil / "acima da média"), sem nomes.
2. Comparar em quê: **nº de processos**, **agilidade (tempo médio)**, ou os dois?

**Esboço técnico (camada B):** agregados entre usuários (média/percentil de processos e de tempo) calculados sob demanda ou em cache leve; a parte de "funil/indicações" conversa com as frentes 1 e 2. Mais pesado que a camada A — por isso separado. Nunca expor identidade de outro usuário.

---

## 6. Resumo para a sessão

Este documento. Começar pela frente **3** (Stripe), que é rápida e só depende das suas chaves; em paralelo começar a **fundação de dados** (modelo `Indicacao` + progresso), que serve às frentes 1 e 2; depois a UI de onboarding/indicação (1) e a dashboard (2); o **painel do advogado na home** (5) encaixa logo depois da fundação, porque é barato e bem visível; UX (4) intercalado.

### Decisões — status
1. ✅ Indicação: **3 processos**, **os dois ganham** (+5 cada), **teto 10**, **tour + checklist**.
2. ✅ Dashboard: **v1 completa** (usuários/pagantes/tempo de geração + funil + indicações; funil/indicação dependem da frente 1).
3. ✅ UX: itens escolhidos (4 base + passo 2 mobile, texto técnico cru [começa por diagnóstico], WhatsApp, contraste, acentos, /planos-PRO, logo mobile, + upsell/indicação em /planos). Roda **depois da frente 1** (mesmas áreas; evita conflito).
4. ✅ Painel da home: 4 números (camada A) + contador neutro de comunidade (camada B).
5. 🗄️ **Frente 3 (Stripe) em backlog** (decisão do Samir, 16/12). Quando retomar: **chaves de teste** (`pk_test`/`sk_test`) + 2 eventos no webhook (`invoice.payment_succeeded`, `customer.subscription.deleted`) no painel do Stripe (modo teste).
6. Painel da home — ✅ decidido. Camada A: 4 números. Camada B: contador neutro de comunidade já; comparativo individual (anônimo/agregado) reservado pra quando houver massa de usuários.
