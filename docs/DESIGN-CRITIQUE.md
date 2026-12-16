# Design critique — P-JARI (16/12/2026)

Levantamento feito com o servidor local (porta 8002), logado como `gvivan`. Nenhum arquivo de código ou página foi alterado. Prints em `docs/img-critique/`.

**O que foi visto:** landing (`/`, desktop e 375px), home (`/app/`, desktop e 375px, dropdown de mês), wizard nos processos 109 (passo 2, Documentos), 72 (passo 3, Admissibilidade), 85 (passo 1, modal de upload) e 77 (passo 6, finalizado), planos (`/planos/`, desktop e 375px, mensal e semestral).

**O que NÃO foi visto:** passos 4 (Tese) e 5 (Parecer) — não há processo do gvivan nessas fases e não criei dados no banco compartilhado. Também não testei o fluxo de upload com erro, o Fórum, o Banco de Teses nem as páginas de relatório/estatísticas.

Legenda: **[JÁ CONFIRMADO]** = coincide com um dos 4 itens já aceitos (overflow mobile, erro de upload, alert→toast, empty states). **[NOVO]** = não estava na lista.

---

## O que funciona bem

- **Landing:** título claro ("Você decide com segurança"), um único CTA verde em destaque, selos de confiança ("Prazos por regra fixa, não por IA", "A decisão é sempre sua"). No celular (375px) não há overflow horizontal (`scrollWidth` = 375).
- **Planos:** a conta fecha (Básico semestral: economia R$ 378 = 360×6 − 1.782; Profissional: R$ 318 = 540×6 − 2.922). O plano recomendado é destacado, o toggle mensal/semestral troca preço e link de checkout sem recarregar.
- **Stepper de 6 passos** é consistente em todas as telas do wizard: passo atual em verde com fundo, passos concluídos com check, legenda de duas linhas ("Admissibilidade / Requisitos de admissão"). Texto principal tem contraste alto (14,7:1).
- **Admissibilidade:** a escolha Confirmar / Afastar em dois cartões grandes, com a legenda embaixo, é fácil de entender. Valores sensíveis (prazos, datas) vêm em tabela com "Origem".
- **Passo 2:** o chip de confiança por campo (ALTA / MÉDIA) e o destaque laranja nos campos obrigatórios vazios mostram o que precisa de atenção.
- **Rodapé jurídico** "ATENÇÃO: a decisão final é de responsabilidade exclusiva do Membro Julgador" está sempre visível.

---

## Alto impacto

### A1. [NOVO] Passo 2 (Documentos) inutilizável no celular
- **Tela:** `/processo/109/`, 375px. Print `02-passo2-mobile-formulario-espremido.jpg`.
- **Observado:** o visualizador de PDF e o formulário "Preencha os dados do processo" ficam lado a lado, cada um com ~150px. O formulário fica com ~85px de largura útil: o aviso azul quebra uma palavra por linha ("Preen / os da / do / proce"), o campo Recorrente mostra "MARCIC", os rótulos "DATA DA SESSÃO / PRAZO PROTOCOLO" são cortados. Não dá para preencher as datas.
- **Por que atrapalha:** o advogado que abrir o processo no celular não consegue confirmar os dados e avançar. É a etapa em que ele mais precisa digitar.
- **Sugestão:** abaixo de ~768px empilhar (formulário em cima, PDF atrás de um botão "Ver PDF" ou abaixo, recolhível). O botão "Recolher" já existe no desktop.
- *Relação com os itens confirmados:* o item "overflow no mobile" fala da barra de meses e do stepper; este é outro problema de layout (colunas lado a lado), mais grave que os dois.

### A2. [NOVO] Texto técnico cru na Admissibilidade: tags `[DECISAO_...]` e a palavra "Python"
- **Tela:** `/processo/72/`, passo 3, seção "Resultado da analise automatica" (expandida). Print `01-admissibilidade-tags-cruas-desktop.jpg`.
- **Observado:** entre os parágrafos aparecem linhas como `[DECISAO_ADMISSIBILIDADE_PUNITIVA:NAO]`, `[DECISAO_ADMISSIBILIDADE_INTERCORRENTE:SIM]`, `[DECISAO_ADMISSIBILIDADE_INTERCORRENTE_BIENAL:NAO_SE_APLICA]`, e títulos como `INTEMPESTIVIDADE DO RECURSO: [CONFIGURADA]`. O texto também diz "O Python calculou intervalo de 1.512 dias…" e a caixa "Fundamentação do cálculo" mostra "Prazo protocolo: 2022-05-30" (formato ISO, não dd/mm/aaaa).
- **Por que atrapalha:** para um advogado não técnico isso parece erro de sistema e quebra a confiança no cálculo que ele vai assinar. "Python" não significa nada para ele.
- **Sugestão:** filtrar/remover as tags de marcação antes de exibir; trocar "O Python calculou" por "O sistema calculou" (ou "Cálculo automático"); formatar datas em dd/mm/aaaa. Se o texto vem do banco já com as tags, vale limpar na exibição.
- *Observação:* visto em um processo antigo (72); não verifiquei se processos novos geram o mesmo texto.

### A3. [NOVO] Contraste insuficiente em textos de apoio
- **Telas:** home, wizard, planos.
- **Observado (medido no navegador):** o cinza `#9CA3AF` sobre branco dá **2,54:1** (mínimo AA é 4,5:1). Está em: os meses sem processo na barra (jan–nov, 11px, 2,43:1), a dica "Apenas arquivos .PDF — o consolidado do processo" (14px), os passos ainda não alcançados no stepper (nome 12px e legenda 11px) e "v2.0" (1,47:1). Na landing e nas legendas dos cartões de plano o texto cinza também é claro.
- **Por que atrapalha:** a instrução de upload (formato aceito) e a legenda dos próximos passos ficam quase ilegíveis, principalmente em tela de notebook com brilho baixo ou para quem tem a vista cansada.
- **Sugestão:** subir o token do cinza de apoio para algo em torno de `#6B7280` (4,8:1, já usado no stepper ativo) nos textos que o usuário precisa ler. Decorativos (v2.0) podem ficar.

### A4. [NOVO] Botão flutuante do WhatsApp cobre conteúdo
- **Telas:** passo 2 desktop (`03-passo2-desktop-whatsapp-cobre-aviso.jpg`), planos mobile, passo 2 mobile.
- **Observado:** o botão fixo (e o "?" de ajuda acima dele) fica por cima do final do formulário: cobre o fim da frase "Obs: Conferir todas as datas e informações antes de avançar" ao lado do botão Confirmar e Avançar, e no mobile cobre a ponta direita do botão "Assinar" nos planos.
- **Por que atrapalha:** esconde o aviso mais importante antes de confirmar os dados e parte da área clicável do CTA.
- **Sugestão:** reservar `padding-bottom`/margem direita no conteúdo, ou reduzir o botão no mobile e recolher o "?" e o WhatsApp num único botão de suporte.

### A5. [JÁ CONFIRMADO] Overflow horizontal no mobile — com detalhes observados
- **Home 375px** (`04-home-mobile-logo-quebrado-mes-fora.jpg`): a página rola 579px (cliente 375px). A barra de 12 meses só mostra jan–ago; o mês atual (**Dez**, o único com processo) fica fora da tela, à direita, sem rolar sozinho. O stepper corta o passo 4 em diante.
- **Processo finalizado 375px** (`05-processo-final-mobile-cards-cortados.jpg`): o cartão "Tempo de julgamento" fica cortado na borda direita ao lado do JariMatch. Na Admissibilidade o selo "FORA DO PRAZO" aparece como "FO/DO/PR" cortado.
- Para a correção: rolar a barra de meses até o mês atual, e no stepper mostrar só o passo atual + "Passo 3 de 6" no celular.

---

## Médio impacto

### M1. [NOVO] Logo "P-JARI" quebra em duas linhas no mobile
- **Telas:** todas as telas logadas, 375px (home, wizard, planos). O texto fica "P-" em cima e "JARI" embaixo ao lado do ícone, porque o cabeçalho tem logo + "v2.0" + 2 ícones + avatar. Sugestão: esconder "v2.0" abaixo de ~480px e impedir quebra do nome (`white-space: nowrap`).

### M2. [NOVO] Acentuação faltando em vários textos do wizard
- **Observado:** "Anexe o PDF do processo para iniciar a analise." e botão "Iniciar Analise" (modal de upload); "Data da Sessao", "— obrigatorio", "Paginas Defesa", "Data da Infracao", "Data da Notif. Autuacao", "Data Instauracao", "Suspensao", "Informe as datas e dados necessarios e confirme para avancar" (passo 2); "Revise os resultados e confirme ou altere as decisoes do julgador", "Tabela de datas sensiveis", "Resultado da analise automatica", "Fundamentacao do calculo", "Prescricao Intercorrente Trienal", "Resultado tecnico automatico", "NAO" (passo 3). Já na home, stepper e planos a acentuação está correta.
- **Por que atrapalha:** para um profissional do direito soa descuidado e destoa do resto do produto. Também afeta leitores de tela.
- **Sugestão:** revisão de microcopy nos templates do wizard (passos 1–3 pelo menos; 4–6 não vistos nesta rodada).

### M3. [NOVO] Painel de PDF vazio sem nenhuma mensagem
- **Tela:** `/processo/109/`, passo 2. O painel "Consolidado" fica em branco. Console: 404 e "Refused to display 'http://localhost:8002/' in a frame because it set 'X-Frame-Options' to 'deny'".
- **Causa nesta máquina:** o arquivo do consolidado (`uploads/2026/05/Consolidado_129784_2022_AMju6Vr.pdf`) não existe no disco local. Em produção isso não deve ocorrer, mas **a tela não tem nenhum estado de falha** (nada tipo "Não foi possível carregar o PDF. Tente de novo / reenviar").
- **Sugestão:** quando o PDF não carregar, mostrar mensagem e botão de reenviar. Se juntar com o item "empty states" já confirmado, resolve os dois.

### M4. [NOVO] Etapas concluídas do stepper não são clicáveis
- **Tela:** `/processo/77/` (passo 6): clicar em "Identificação" (passo com check verde) não faz nada. O check verde sugere "feito, posso rever", mas não há como voltar ao passo anterior pelo stepper.
- **Observação:** não confirmei se há outro caminho para voltar (botão "Voltar") nos passos 4–5, que não foram vistos.
- **Sugestão:** se voltar é permitido pela state machine, tornar os passos concluídos clicáveis com cursor/hover; se não é, não usar o ícone de check com cara de link.

### M5. [NOVO] Dropdown do mês: dados que confundem
- **Tela:** home, clique em "Dez" (`06-home-dropdown-mes.jpg`).
- **Observado:** o cabeçalho diz "Dezembro", mas o único grupo listado é "29/05 — Sexta-feira · 1" (sessão de maio). Ao lado do nome do processo (truncado: "SHAUAN ELIANDRO ...") há um check verde com "2026" no lugar do resultado ("Deferido"), enquanto na landing o mesmo componente mostra "Deferido / Indeferido" e número do processo. O ícone de lixeira tem ~18×20px e o link "Relatório" tem 43×16px de área clicável.
- **Por que atrapalha:** o advogado não entende por que sessão de maio está na pasta de dezembro nem o que significa "2026"; alvo de clique pequeno e a lixeira fica colada ao nome.
- **Sugestão:** mostrar resultado (Deferido/Indeferido) e número do processo como na landing; nome completo em tooltip; aumentar áreas clicáveis (≥32px) e confirmar a exclusão.
- *Observação:* a pasta "Dez" com sessão de maio pode ser efeito da organização manual de pastas; é o dado do gvivan, não afirmo que seja bug de código.

### M6. [NOVO] Rolagem interna dentro de cartão no wizard
- **Tela:** passo 3, desktop 800×600 e mobile. O conteúdo da Admissibilidade rola dentro de um cartão de altura fixa (aparece barra de rolagem interna), e dentro dele há outra caixa com rolagem ("Resultado da análise automática"). Rolagem dentro de rolagem confunde, e o título "Admissibilidade" some quando o usuário rola.
- **Sugestão:** deixar o cartão crescer com a página (rolagem única) e limitar altura só no texto longo.

### M7. [NOVO] Linguagem do passo 3 pouco clara para quem não é técnico
- **Observado:** "Afastar — Inverter decisão do julgador", "Resultado técnico automático: NAO", "Tabela de datas sensíveis", seções "Tabela de datas…" e "Resultado da análise…" com cara de link (verde, ícone pequeno) mas que são sanfonas. Na tela do passo 2, "ALTA/MÉDIA" ao lado do rótulo não diz de quê (confiança da leitura do PDF).
- **Sugestão:** "Afastar" → "Discordar" ou "Decidir de outra forma"; rótulo "Confiança da leitura: alta"; sanfonas com seta e título em texto escuro.

### M8. [NOVO] Plano atual do usuário não aparece como tal em `/planos/`
- **Tela:** `/planos/` logado como gvivan: diz "Você tem 5 créditos disponíveis. PRO", mas os dois cartões continuam com "Assinar" / "Assinar agora" e "Testar grátis com um processo real" (os dois cartões repetem esse link). Para quem já é assinante o texto "Testar grátis" não faz sentido.
- **Sugestão:** marcar o plano atual ("Seu plano") e trocar os CTAs; esconder "Testar grátis" para quem já tem crédito.
- **Também:** "Suporte por WhatsApp, de segunda a quinta, 24 horas" é ambíguo (24h de segunda a quinta?). Conferir o texto com o Samir.

---

## Baixo impacto

- **B1. [NOVO] Home sem título/`h1` e sem papel claro:** a home logada mostra "Passo 1 de 6" e um stepper decorativo (nenhum passo clicável) acima do campo de upload. A informação útil (arrastar o PDF) é a única ação, e o stepper ocupa quase a mesma altura. Poderia ficar mais compacto ou sem o stepper na home.
- **B2. [NOVO] Botões só com ícone sem nome acessível:** o botão X do painel de ajuda (`fecharAjudaGlobal`) e os `pj-modal__close` não têm `aria-label`. Leitor de tela anuncia "botão".
- **B3. [NOVO] Fontes de 11px:** ~25 textos visíveis na home têm 11px (meses, legendas do stepper, chips ALTA/MÉDIA). Combinado com o cinza claro (A3), fica pequeno.
- **B4. [NOVO] Landing no celular sem menu:** os links das seções (Sua semana, Como funciona, Planos…) somem e não há menu "hambúrguer"; só sobra "Área do cliente". Em desktop o menu existe.
- **B5. [NOVO] Cabeçalho muda entre telas logadas:** na home e nos planos aparece o nome do usuário com seta ("Gefferson Vivan"); no wizard só o avatar "G". Nos passos 1–5 o "Banco de Teses" aparece desabilitado com o texto "Disponível após finalizar". Vale conferir se a diferença é intencional.
- **B6. [NOVO] Landing escura x plataforma clara:** a landing usa fundo preto com verde; o produto é claro com verde. Ambos usam a mesma marca, mas a transição ("Testar grátis" → app branco) é abrupta. Decisão de marca, não erro.

---

## Coincidem com os 4 itens já confirmados

| Item confirmado | O que foi observado |
|---|---|
| Overflow mobile | **Confirmado** (A5). Home com `scrollWidth` 579 > 375; mês atual fora da tela; stepper cortado no passo 4; cartões do processo finalizado e selo "FORA DO PRAZO" cortados. |
| Erro de upload mais claro | **Não testado** o erro em si (não fiz upload). Indício relacionado: ver M3 (painel de PDF em branco sem mensagem de falha). |
| `alert()` → toasts | **Não testado na tela.** Pelo código há 38 ocorrências de `alert(` em templates e 1 `confirm(` (grep em `templates/`, `pareceres/templates/`, `static/js`). Não disparei nenhuma. |
| Empty states | Parcial: meses sem processo (jan–nov) aparecem só como chip cinza sem contagem, sem texto; painel de PDF vazio (M3); Identificação por trás do modal fica em branco no processo 85 (`/processo/85/`, antes de anexar o PDF). |

## Ordem sugerida para o Samir escolher

1. A2 (tags e "Python" crus) — barato de corrigir, alto efeito de confiança.
2. A1 (passo 2 no celular) — junto com o overflow já confirmado.
3. M2 (acentuação) — varredura simples.
4. A3 (contraste do cinza) — uma troca de token.
5. A4 (WhatsApp cobrindo conteúdo).
6. M3/M4/M5/M7/M8 conforme prioridade; B1–B6 por último.
