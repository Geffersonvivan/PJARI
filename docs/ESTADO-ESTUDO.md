# P-JARI — Estado do estudo (handoff)

> **Contexto:** estudo pessoal do Samir sobre o P-JARI. **Regra: NÃO commitar nada** (nem rodar CI/deploy). Tudo abaixo é local.
> **Exceção única, autorizada pelo Samir em 03/12/2026:** a tela "Banco de dados" foi commitada e empurrada na `main` (commit `9c685ca`, ver §2f). A regra continua valendo para todo o resto.
> **Atualizado em:** 2026-12-03.

---

## 1. Ambiente local (como rodar)

- **Banco em uso (desde 17/12/2026): cópia de produção de 17/12**, banco `pjari_20261217` no mesmo contêiner `pjari-pg18` (porta 5435). Carregada com `importar_banco` a partir de `pjari-banco-20261217-1424.zip` (4 usuários, 230 processos). O `admin` local foi recriado nela (id 6). A cópia de 03/12 (`pjari_prod`) continua lá; a linha dela ficou comentada no `.env`.
  - **Navegar como um usuário (só com DEBUG=True):** em `/gestao/usuarios/<id>/`, botão "Entrar como". Uma faixa laranja no topo mostra quem você está vendo e tem "Voltar ao admin". Não altera o `last_login` do usuário, mas o que você fizer na conta dele (fechar tour, mexer em processo) fica gravado na cópia local. Código: `core/views_dev.py`.
- **Cópia de 03/12/2026 (anterior):** Postgres 18 + pgvector em Docker — container `pjari-pg18`, acessível só em `127.0.0.1` na porta **5435**, banco `pjari_prod`, user `pjari` / senha `pjari`.
  - Subir/parar: `docker start pjari-pg18` / `docker stop pjari-pg18`
  - Contém dados pessoais de recorrentes (212 processos de testers). Não copiar para fora da máquina.
  - Origem: `pjari.dump` na raiz do projeto (9,1 MB, fora do git via `.git/info/exclude`). Como foi gerado e como refazer: §2f.
  - Os PDFs enviados **não** vieram: ficam no volume do Railway. O texto extraído está no banco; abrir o arquivo original de um processo falha aqui.
- **Banco anterior (dados DEMO):** container `pjari-pg` na porta **5433** (a 5432 do host tem um túnel SSH, não usar), db `pjari` / user `pjari` / senha `pjari`. Continua intacto. Para voltar a ele, trocar no `.env` a linha `DATABASE_URL` pela que ficou comentada logo acima.
- **Redis:** não está rodando na máquina. Consultas e leitura funcionam; gerar parecer localmente precisa dele.
- **Python:** venv em `.venv/` (Python 3.12).
  - As dependências foram instaladas a partir de uma cópia **ajustada para mac** (torch `2.12.1` puro, sem o sufixo `+cpu` que só existe no índice Linux). O `requirements.txt` do repo **não foi alterado**. Se recriar o venv do zero, refaça esse ajuste.
- **.env:** criado localmente (`DEBUG=True`, `SECRET_KEY` de dev, `DATABASE_URL` apontando pro container na 5435). Está no `.gitignore`.
- **Superusuário de teste:** `admin` / `admin@local.test` / `admin12345`. Existe nos dois bancos: foi recriado na cópia de produção em 03/12/2026 (id 5), porque o dump só traz os 3 usuários de produção. Ele não é dono de nenhum processo dos testers: para vê-los, usar `/admin/` ou `/gestao/banco/`.
- **Rodar o servidor:**
  ```bash
  cd /Users/samir-pc/Documents/PJARI && .venv/bin/python manage.py runserver
  ```
  - Login: abrir `http://localhost:8000/admin/` (isento do Clerk) com o superusuário; depois `http://localhost:8000/app/` funciona com a sessão Django (sem Clerk).
  - Resetar senha sem recriar: `.venv/bin/python manage.py changepassword admin`

### Dados de demonstração
> Valem só para o banco anterior (`pjari-pg`, porta 5433). A cópia de produção não tem processos DEMO.
- **7 processos DEMO** criados para o `admin`, cobrindo os passos 2–6 do wizard + 3 finalizados (Deferido/Indeferido/Não conhecido). Todos marcados com `sgpe` começando em `DEMO-`.
- Script do seed (pasta temporária, pode ser limpa pelo SO): `/private/tmp/claude-501/-Users-samir-pc--claude-spares-spare-CodJ3T/b07825df-d861-4f56-837a-6c0009753e57/scratchpad/seed_demo.py`
- Limpar os DEMO:
  ```bash
  cd /Users/samir-pc/Documents/PJARI && .venv/bin/python manage.py shell -c "from pareceres.models import Processo; Processo.objects.filter(sgpe__startswith='DEMO-').delete()"
  ```

---

## 2. O que já foi feito

### a) Documentação de referência
- **`docs/telas.md`** — referência "tela a tela" (gates globais, entrada, home, os 6 passos do wizard, dashboards, relatório, fórum/teses, billing/termos, admin) + seção de telas órfãs e riscos. É a **fonte de verdade** da camada explicativa.

### b) Fase 2 — Camada de ajuda ("?") em todo o sistema  ✅
- **`pareceres/templates/pareceres/wizard.html`**:
  - Botão "?" no card "Passo X de 6" → abre painel explicando **o passo atual** (`abrirAjudaTela()`), com texto dos 6 passos.
- **`templates/base.html`**:
  - Botão "?" **flutuante** (canto inferior direito, acima do WhatsApp), presente em todas as telas do layout base.
  - Painel por tela, escolhido automaticamente pela rota (`request.resolver_match.url_name`): `home`, `estatisticas`, `estatisticas_gerais`, `relatorio_mensal`, `planos`, `termos_visualizar`, + um `_default`.
  - No **wizard**, o flutuante chama a ajuda do passo atual (fallback: `(typeof abrirAjudaTela==='function'?abrirAjudaTela:abrirAjudaGlobal)()`).
- Validado via Django test client: todas as telas renderam 200 com o botão/painel corretos. **Nada commitado.**

### c) Investigação dos riscos de correção  ✅ (só análise)
Feita em sessão separada (Haiku, read-only). **5 riscos confirmados, nenhum falso positivo:**

| # | Risco | Severidade | Evidência |
|---|---|---|---|
| 1 | **RAG fail-open** — parecer/teses geram mesmo com Vertex/Perplexity fora (spec manda pausar e perguntar) | 🔴 Crítico (jurídico) | `services/service_parecer.py:117-136`, `services/service_teses.py:416-434` |
| 2 | **Data da decadência** — passa `data_sessao` onde o cálculo espera a decisão final (`data_conclusao_multa`) | 🔴 Crítico | `services/service_admissibilidade.py:281-289` → `math.py:327-336` |
| 3 | **`NAO_CONHECIDO` × INDEFERIDO** — campo diverge do texto/auditoria/spec (rota A) | 🟡 Médio | `services/service_parecer.py:257` vs `services/service_auditoria.py:89` |
| 4 | **Escritas de fase não-atômicas** — vários `.save()` + `avancar_fase` sem `transaction.atomic` | 🔴 Alto (operacional) | admissibilidade / teses / parecer |
| 5 | **Hardcode "JARI REGIONAL DE CHAPECÓ"** | 🟡 Médio | `prompts/phase_5.py:79` |

> Ressalva: no #2, confirmar na `logica-pjari_v2.md` a semântica exata do Filtro 2 antes de corrigir (o cheiro do mapeamento errado é real, mas vale validar o cenário).

### d) Cobrança e preços  ✅ (só análise, 02/12/2026)
Leitura de código apenas: o app não foi rodado e nenhuma compra de teste foi feita.

**Resumo:** o que existe é recarga avulsa de créditos por cartão (Stripe Checkout). O "plano mensal" é só texto, e o crédito é cobrado numa etapa que o julgador pode pular sem perder o parecer.

**Três tabelas de preço**

| Onde | Oferta | Preço | Por parecer |
|---|---|---|---|
| Landing (`templates/landing.html:433`) | Básico, 40/mês | R$ 360/mês | R$ 9,00 |
| Landing | Profissional, 80/mês | R$ 540/mês | R$ 6,75 |
| Landing | Crédito extra | R$ 20 | R$ 20,00 |
| `/planos/` e `core/billing.py:25` | Pacote Inicial, 5 créditos | R$ 49,90 único | R$ 9,98 |
| `/planos/` e `core/billing.py:25` | Profissional, 30 créditos | R$ 199,90 "/mês" | R$ 6,66 |

- Os pacotes da landing não podem ser comprados: os três botões chamam `pjariLogin()` sem levar o plano; depois do login, `/planos/` mostra outra oferta.
- O preço por parecer é quase igual nas duas tabelas; diverge o tamanho do pacote e o avulso de R$ 20, que não existe no código.

**Achados**

| # | Achado | Evidência |
|---|---|---|
| C1 | **Cobrança automática, com brecha** — gerado o parecer, a fase vai direto para `auditoria` e a tela do passo 6 dispara a finalização sozinha, sem clique; o crédito é debitado aí. A brecha que resta: texto e PDF não conferem fase nem crédito. Quem abre vários processos com 1 crédito recebe todos os pareceres e só o primeiro é cobrado (os demais levam 403 na finalização, com o texto já na tela). O mesmo vale quando a auditoria bloqueia ou a validação devolve 422. Conferido por leitura, não executado. **Correção de 02/12:** a primeira versão deste item dizia que bastava não finalizar para gerar pareceres sem limite; no fluxo normal da tela isso não acontece. | fase: `pareceres/services/service_parecer.py:266`; disparo: `static/js/wizard.js:1368-1385`; débito: `pareceres/services/service_auditoria.py:409`; texto: `pareceres/views.py:802`; PDF: `pareceres/views_pdf.py:20` |
| C2 | **Assinatura não existe** — checkout é `mode="payment"`, embora `/planos/` prometa "Renovação mensal automática". Nada lê `subscription_expires_at`/`data_expiracao`: crédito não vence e `is_pro` nunca volta a `False`. | `core/billing.py:80`, `core/templates/core/planos.html:83` |
| C3 | **Pro sobrescreve o saldo** — `credits = 30` em vez de somar. | `core/billing.py:167` |
| C4 | **Pagamento pode se perder** — exceção no processamento é engolida e o webhook responde 200; cliente paga e fica sem crédito, só com log. | `core/billing.py:186`, `:120` |
| C5 | **Sem idempotência** — `stripe_session_id` é gravado e nunca conferido; evento repetido soma o pacote avulso de novo. Estorno não é tratado. | `core/billing.py:148`, `:177` |
| C6 | **Só cartão** — `payment_method_types=["card"]`, sem Pix nem boleto. | `core/billing.py:63` |
| C7 | **Sem saldo na finalização** — mensagem manda "entrar em contato" em vez de levar a `/planos/`. | `pareceres/views.py:901` |
| C8 | **5 créditos grátis por cadastro**, sem conferir vínculo com a JARI. | `core/models.py:20` |
| C9 | **"Nível de IA" (flash/pro/max) não tem efeito** — nenhum código em `pareceres/` consulta `tier`. | `core/models.py:34` |
| C10 | **Nenhum teste** cobre checkout, webhook do Stripe ou débito de crédito. | `core/tests/`, `pareceres/tests/` |

**Custo de IA por parecer: não é medido.** O `AuditLog` grava tokens por provedor, mas nada converte em reais (o painel global mostra só tokens, `pareceres/views_stats.py:167`). O banco local tem 10 processos e 0 registros `ia_request`. Por parecer rodam Claude Sonnet 4.6 (extração em paralelo com o Gemini, texto da admissibilidade sem reserva, e redação do parecer como modelo principal), Gemini 2.5 Flash (extração, teses, e reserva na redação), Perplexity `sonar-pro` e OCR Document AI nas páginas escaneadas; o RAG é local (`RAG_BACKEND=local`), sem custo de nuvem. **Correção de 02/12:** a primeira versão dizia que o Claude era só reserva; é o contrário na redação (`pareceres/services/service_parecer.py:188`). Modelo de custo no papel em `docs/estudo/06-custo-por-parecer.md`: cerca de R$ 0,82 por parecer na rota D, sem OCR nem Perplexity e com preço do Gemini não confirmado.

**Ponto ainda em aberto:** o código não diz se já há julgadores pagando em produção nem se o Stripe está ativo (a mensagem "entre em contato" e os créditos editáveis no admin sugerem venda manual, mas é inferência).
**Respondido em 03/12/2026:** o Samir afirmou que não há usuários reais, só testers. A cópia de produção confirma: 3 usuários e nenhuma linha em `core_subscription` (ver §2f).

### e) Seis frentes de estudo em paralelo  ✅ (só análise, 02/12/2026)
Seis sessões rodaram em paralelo, uma por frente (cinco em Haiku, a da spec em Sonnet), cada uma escrevendo o próprio relatório em `docs/estudo/`. A coluna "Conferido" diz se o achado foi relido no código pela sessão principal depois; o que não foi conferido é relato da sessão, não fato verificado.

| Frente | Relatório | Achado principal | Conferido |
|---|---|---|---|
| 1. Fidelidade à spec | `docs/estudo/01-fidelidade-spec.md` | 40 regras: 16 conformes, 17 divergentes, 2 ausentes, 2 ambiguidades da spec, 3 não verificáveis. A decadência de multa (Filtros 2 e 3) é sempre calculada como "180 dias com flagrante", porque `tem_flagrante`, `data_conhecimento_infracao`, `data_conclusao_multa` e `data_totalizacao_pontos` não são gravados por nenhuma tela, view ou extração (só pelo admin). | Sim |
| 1. Fidelidade à spec | idem, §2 | A blindagem só busca palavras no texto. Audita `texto_ia`, não o texto editado que vai para o PDF (`service_auditoria.py:292` × `models.py:320`). Só o item 2 bloqueia, e na rota D sem tese acolhida ele passa com DEFERIDO ou INDEFERIDO (`service_auditoria.py:92-95`). | Sim |
| 1. Fidelidade à spec | idem, §3 | Resolve a ressalva do risco nº 2: o ramo "360 dias até a decisão final" (`math.py:327-336`) não existe na spec e recebe `data_sessao`; toda multa do Filtro 2 notificada em até 180 dias sai como "Decadência: SIM". Trocar por `data_conclusao_multa`, como este handoff sugeria, não resolve. | Sim (o ramo existe; o cenário foi executado pela sessão) |
| 1. Fidelidade à spec | idem, §4 N6 | Na rota D o prompt do parecer não recebe quais teses o julgador acolheu, só os títulos e a análise da primeira tese. | Sim (ausência de `acolhida` no prompt) |
| 2. Privacidade e LGPD | `docs/estudo/02-privacidade-lgpd.md` | O texto OCR inteiro fica no banco (`service_documentos.py:574`), o nome do recorrente vai para log INFO (`:295`), `CacheTese` é global e sem prazo, e excluir usuário pelo Clerk não apaga os PDFs (única remoção de arquivo em `views.py:877`). Cinco promessas da landing e dos termos contradizem o código. | Sim |
| 2. Privacidade e LGPD | idem, §4.3 | Se o Sentry estiver ativo em produção, erros podem levar o texto OCR nas variáveis locais (padrão do SDK instalado). | Não (depende da versão do SDK e de `SENTRY_DSN` em produção) |
| 3. Operação | `docs/estudo/03-operacao-confiabilidade.md` | Ninguém é avisado de falha: as três funções de `core/alerts.py` nunca são chamadas. Extração que falha vira passo 2 com campos vazios após 540 s (`views.py:188-192`), sem mensagem. Workers Celery sobem em segundo plano no container do web, sem supervisão. | Sim (alertas e 540 s) |
| 3. Operação | idem, §6 | Suíte local: 146 testes, 144 passaram, 2 erros de ambiente (manifesto de estáticos ausente; falta `collectstatic`). | Não (rodada pela sessão, uma vez) |
| 4. Jornada | `docs/estudo/04-jornada-julgador.md` | A landing promete "responda 4 perguntas"; o app pede 10 campos no passo 2 e 5 decisões jurídicas no passo 3, sem glossário. O passo 2 não é usável em celular. A ajuda da home diz que "Iniciar" consome crédito, o que é falso. | Não (visto no navegador pela sessão) |
| 4. Jornada | idem, §2 | Abrir o passo 6 dispara a finalização sem clique (`static/js/wizard.js:1368-1385`). | Sim |
| 5. Mercado | `docs/estudo/05-cliente-mercado.md` | Lei estadual 18.876/2024: jeton de R$ 353 por sessão (não por processo), teto de 12 sessões ordinárias por mês, mandato de 1 ano. 240 vagas de titular em 36 JARIs do DETRAN/SC. Mercado em SC no teto: R$ 170 mil a R$ 260 mil por ano. A afirmação "menos de 10%" da landing não fecha para o crédito avulso nem para o plano de R$ 540 no mês. | Não (uma busca confirmou a lei e o valor do CETRAN que o relatório cita, não o da JARI) |
| 6. Custo | `docs/estudo/06-custo-por-parecer.md` | Cerca de R$ 0,82 de IA por parecer na rota D, margem perto de 88% a R$ 6,66. Claude é o modelo principal em três fases. O custo quase não varia com o tamanho do PDF, por causa dos tetos de caracteres. | Só o inventário de chamadas |

**Cautelas ao usar esses relatórios**
- **Jeton:** o relatório não sabe se o valor de R$ 353 (março/2024) já foi reajustado, nem se sessões extraordinárias são pagas.
- **Custo:** só o preço do Claude foi confirmado em página oficial. O Gemini entrou com preço de outro modelo; OCR e Perplexity ficaram fora da conta. O relatório também afirma que o Gemini 2.5 Flash foi descontinuado e roteado para outro modelo: não verificado.
- **Jornada:** o passo 6 preso em "Calculando..." foi visto num processo DEMO sem `resultado_final`, então pode ser defeito do dado de teste.
- **Texto gerado pela IA:** nenhuma sessão rodou o fluxo com IA. Tudo que depende do que o modelo escreve é inferência a partir do prompt.
- **Produção:** nenhuma sessão viu variáveis de ambiente, Railway, Sentry ou dados reais. **Atualização de 03/12:** os dados reais agora estão na máquina (§2f). Variáveis de ambiente e Sentry continuam sem ser vistos.

**Tema que atravessa as frentes:** o sistema degrada em silêncio. Dado ausente vira "NÃO", provedor fora vira texto "indisponível" dentro da fundamentação, falha de extração vira campo vazio, e a auditoria que deveria pegar isso só confere palavras.

### f) Tela "Banco de dados" e cópia de produção  ✅ (03/12/2026)

**O que foi para produção (commit `9c685ca`, push direto na `main` autorizado pelo Samir).** Tela em `/gestao/banco/`, só para superusuário, com item no menu do usuário:
- Consulta SQL somente leitura, na tela (até 500 linhas) ou em CSV (até 100 mil). Roda em transação `READ ONLY` com limite de 20 s, desfeita no fim (`core/banco.py`, `core/views_banco.py`).
- Lista de tabelas com contagem e tamanho, e cinco consultas prontas.
- Exportação do banco inteiro em `.zip` (um `COPY` por tabela + `manifest.json`; `django_session` fica de fora).
- Comando `python manage.py importar_banco arquivo.zip`, que carrega a exportação em outro banco. Recusa rodar com `DEBUG=False` sem `--forcar`.
- Cada consulta e exportação vai para o log da aplicação com o usuário. Sem migration, sem dependência nova.
- Testes: `core/tests/test_banco.py`, 20 testes. Suíte completa em 03/12: 166 testes, 2 erros, os mesmos de ambiente de antes (`test_wizard_view` e `test_fluxo_completo_rota_d`).
- O Railway marcou o deploy como sucesso às 13:46 de 03/12, e a rota está no ar: `https://www.pjarisc.com.br/gestao/banco/` redireciona para o login (um endereço inexistente devolve 404). **A tela em si não foi aberta em produção**: o Samir não tem usuário lá (nenhum dos 3 usuários é dele). Para usar: entrar uma vez no sistema de produção e marcar `is_superuser` na linha dele em `auth_user`, pela aba de dados do Postgres no Railway.
- O CI do GitHub ficou vermelho, e não por este commit: o lint já falhava (cerca de 200 apontamentos antigos) e o job de testes parou na instalação de pacotes do sistema, antes de rodar qualquer teste.

**Fatos de produção descobertos no caminho**
- O repositório `Geffersonvivan/PJARI` é **público**. O Samir tem permissão de push.
- Push na `main` dispara o deploy do Railway na hora; o CI roda em paralelo e não bloqueia.
- O Postgres de produção é versão **18.6**. O CI e o banco local antigo usam 16.
- Projeto no Railway (o Samir recebeu acesso em 03/12): `https://railway.com/project/1f8577bc-e4d6-4e4a-8e2b-22f4cb1c7bb0`. Três serviços: `web` (domínio `www.pjarisc.com.br`, com o volume `web-volume`), `Postgres` e `Redis`, cada um com seu volume.
- Os PDFs enviados pelos testers ficam no `web-volume` (ou num bucket, se `USE_GCS` estiver ligado em produção; não verificado).

**Como a cópia foi feita (para repetir).** O Railway não oferece botão de download do banco. O caminho foi o `pg_dump` versão 18 rodando num contêiner temporário, com a URL pública de conexão (`DATABASE_PUBLIC_URL`, aba Variables do serviço Postgres). O Samir cola a URL no próprio terminal; ela não deve aparecer em conversa nem em arquivo.
```bash
read -s PJARI_PROD_URL
```
```bash
docker run --rm -e PGURL="$PJARI_PROD_URL" postgres:18 sh -c 'pg_dump "$PGURL" --no-owner --no-privileges -Fc' > ~/Documents/PJARI/pjari.dump
```
```bash
docker exec -i pjari-pg18 pg_restore --no-owner --no-privileges -U pjari -d pjari_prod < pjari.dump
```
Para restaurar de novo por cima, recriar antes o banco `pjari_prod` vazio. A restauração de 03/12 não deu erro e o esquema bate com o código da `main` (`migrate --check` sem pendências).

**O que o banco de produção mostra (retrato de 03/12/2026)**

| Item | Valor |
|---|---|
| Usuários | 3, sendo 1 superusuário; nenhum com e-mail do Samir |
| Assinaturas (`core_subscription`) | 0 |
| Aceites de termos (`core_termoaceite`) | 0 |
| Processos | 212, criados de 22/05 a 01/12/2026 |
| Processos por fase | 80 finalizados, 53 em `documentos_extraidos`, 38 em `documentos`, 16 em `auditoria`, 25 nas demais |
| Documentos / admissibilidades | 174 / 174 |
| Análises de tese / pareceres | 61 / 96 |
| `AuditLog` | 5.185 registros |
| Cache de teses (`CacheTese`) | 244 |
| Base normativa (`DocumentoNormativo`) | 1.983 trechos, todos com vetor, de 40 arquivos |

- **A produção tem base normativa carregada.** O número é o mesmo do commit `9d50ce8` ("1.983 chunks"). O receio de pareceres sem fundamentação normativa não se confirma.
- **Composição da base:** Manual de Fiscalização (Res. 985/2022) 865 trechos, Constituição 393, manual do curso de JARI 223, CTB 154. Os pareceres do CETRAN/SC têm de 4 a 21 trechos cada. Três arquivos somam três quartos da base.
- **Uso de IA registrado:** Claude Sonnet 4.6 com 1.054 chamadas (10,7 milhões de tokens de entrada, 1,35 milhão de saída); Gemini 2.5 Flash com 879 (12,3 milhões e 0,2 milhão); um modelo Claude anterior (`claude-sonnet-4-20250514`) com 431 (4,5 milhões e 0,37 milhão); 193 buscas no RAG local. Dá para medir o custo real por parecer, que a frente 6 só estimou.
- **Funil:** 80 finalizados em 212 (38%). 91 processos pararam antes da admissibilidade (`documentos` e `documentos_extraidos`). Não investigado: pode ser teste abandonado ou a extração que falha em silêncio (frente 3).
- **Texto das normas remontado (03/12/2026):** os PDFs originais nunca estiveram no git, mas o texto que o RAG enxerga foi reconstruído a partir dos 1.983 trechos, sem depender do outro desenvolvedor. Está em `docs/estudo/normas/`: um `.txt` por norma (40), `normas.jsonl` com uma linha por página (1.545 páginas, 590 mil palavras) e o script que gerou. Os 1.983 trechos foram conferidos um a um contra o texto remontado. Detalhes e limites em `docs/estudo/normas/LEIA-ME.md`.
  - 419 páginas vêm sem quebras de linha (a ingestão já as tinha trocado por espaço).
  - 17 páginas não têm texto no banco. 13 são do Manual de Fiscalização, espalhadas. **4 são da Res. 923/2022 (exame toxicológico): das 8 páginas, as páginas 4 a 7 não estão na base.** Explicado com os PDFs originais, logo abaixo.
  - 7 trechos saíram menores que as 500 palavras esperadas (5 na Constituição, 2 no manual do curso). Causa não identificada; não há lacuna detectável.
- **PDFs originais das normas recebidos (03/12/2026).** O outro desenvolvedor mandou primeiro `docs/estudo/normativos_export/`: 40 `.txt` remontados da mesma tabela de produção, idênticos palavra a palavra ao nosso `docs/estudo/normas/` (e sem as quebras de linha); não acrescenta nada. Depois mandou os originais, em `docs/estudo/P_jari/` (132 MB):
  - `Inventário Normativo/`: os 40 PDFs, com os mesmos nomes das 40 normas da base.
  - `Pareceres/`: dois modelos em Word (deferido e indeferido), com cabeçalho da JARI Regional de Chapecó e o campo onde entra o texto gerado.
  - `ROTEIRO_JULGAMENTO LLM/ROTEIRO_PARECER LLM.docx`: roteiro de 825 palavras com as perguntas de cada fase. Ainda não comparado com `logica-pjari_v2.md`.
- **Os PDFs são os mesmos que alimentaram a produção.** Em 39 deles, as 1.398 páginas presentes na base são idênticas, palavra a palavra, ao texto nativo do PDF. O 40º (manual do curso de JARI, 147 páginas) é escaneado e entrou por OCR; o número de páginas bate. Script da comparação: `docs/estudo/normas/comparar_pdfs.py`.
- **As páginas fora da base, vistas uma a uma.** Os PDFs têm 1.563 páginas; a base, 1.545. As 18 que faltam:
  - **Res. 923/2022, páginas 4 a 7: perda de conteúdo.** São quatro fichas de fiscalização coladas como imagem (enquadramentos 779-00, 780-30, 781-10 e 782-00), com gravidade, penalidade, "quando autuar" e "quando não autuar". O RAG não as enxerga.
  - Manual de Fiscalização: 10 páginas só de capa, figuras e placas, e 3 em branco. Sem perda relevante.
  - Artigo técnico de decadência e prescrição: página 5 em branco.
- **Causa da perda na Res. 923:** `ingerir_normativos` só aciona o OCR quando o PDF inteiro tem menos de 100 caracteres de texto (`pareceres/management/commands/ingerir_normativos.py:114`). Num PDF misto, as páginas de imagem são descartadas sem aviso (`:132`). Mais um caso do sistema degradando em silêncio.
- **Um teste de busca no RAG com a base real:** para "prazo de decadência para expedição da notificação de autuação", o primeiro resultado foi a Res. 782/2020 (prazos da COVID), com 72% de relevância, e não a Lei 14.071/2020. É um caso só, não uma avaliação.

---

## 3. O que falta fazer

### Fase 3 — Onboarding guiado (não iniciada)
- Tour passo a passo no 1º acesso. Infra já existe:
  - Campo `UserProfile.has_seen_tour` (`core/models.py:27`).
  - Endpoints `api_onboarding_status` / `api_onboarding_dismiss` (`core/views.py:128,139`).
- A fazer: destacar elementos de cada tela (home + wizard), passo a passo, e gravar `has_seen_tour` ao concluir/dispensar. Reaproveitar os textos do `docs/telas.md` e da camada de ajuda.

### Correções dos riscos (se for mexer no código)
Ordem sugerida pela análise:
1. **#1 RAG fail-open** — decidir política: pausar e pedir confirmação ao julgador quando o RAG cai (em vez de degradar sozinho).
2. **#2 Decadência** — ~~passar `adm.data_conclusao_multa` em vez de `processo.data_sessao`~~. Validado com a spec em 02/12 (ver §2e e `docs/estudo/01-fidelidade-spec.md` §3): a correção coerente é remover o ramo `math.py:327-336` ou passar `None`; o teste `test_decisao_final_apos_360_decadente` trava o comportamento atual e teria de ser revisto.
3. **#3 Resultado** — alinhar `resultado_final` da rota A com o que auditoria/spec esperam (`service_parecer.py:257`).
4. **#4 Atomicidade** — envolver `save()` + `avancar_fase()` em `transaction.atomic()` nos services de fase.
5. **#5 Hardcode** — tornar a regional um dado (campo no modelo) em vez de string fixa em `prompts/phase_5.py:79`.

### Decisões de cobrança e preços (ver §2d)
São decisões de negócio, não de código:
1. **Qual tabela vale** — landing ou `billing.py`. Sugestão da análise: assumir pacotes de crédito sem "/mês", que é o que o código, o Stripe e a FAQ da landing já fazem.
2. **Quando cobrar** — hoje o débito acontece sozinho ao abrir o passo 6, sem clique do julgador; decidir se isso é o desejado e fechar a brecha de texto e PDF liberados sem conferir crédito (C1).
3. **Medir o custo real por parecer** em produção (tokens do `AuditLog` × preço de cada provedor) antes de mexer no preço. Desde 03/12 os 5.185 registros de produção estão na cópia local (§2f); falta só fazer a conta.

Se for mexer no código depois das decisões: C4 e C5 (dinheiro do cliente) antes de C3, C7 e C9.

### Pendências abertas pelas seis frentes (ver §2e)
Perguntas que só o dono do negócio responde:
1. ~~Há julgadores pagando hoje em produção? Quantos, e por qual canal?~~ Respondido em 03/12: não, só testers (3 usuários, nenhuma assinatura).
2. Quantos processos cada julgador relata por sessão? (decide a conta dos "10%")
3. O jeton ainda é R$ 353? Sessões extraordinárias são pagas?
4. Alguém preenche `tem_flagrante` e as datas de decadência pelo admin? Se não, a decadência de multa sai errada no caso comum.
5. O dono da spec precisa decidir duas ambiguidades (conversão do "NÃO SE APLICA" no Filtro 2; desconto COVID proporcional ou fixo em 256 dias).

Verificações que faltam:
- Confirmar preços de Gemini, Document AI e Perplexity e medir o custo real com a consulta de `docs/estudo/06-custo-por-parecer.md` §7.
- Rodar o fluxo com chaves de IA para ver o texto gerado (os achados N4, N6 e N8 da frente 1 dependem disso).
- Variáveis de produção: `SENTRY_DSN`, `USE_GCS`, plano das chaves Gemini.
- Rodar `collectstatic` e repetir a suíte para tirar os 2 erros de ambiente.

### Pendências abertas pela cópia de produção (ver §2f)
- Criar o usuário do Samir em produção e marcá-lo como superusuário, para abrir `/gestao/banco/` lá.
- Trazer os PDFs enviados (volume `web-volume` do Railway), se for preciso abrir os arquivos originais.
- Ver os **nomes** das variáveis do serviço `web` no Railway (sem copiar valores): respondem `SENTRY_DSN`, `USE_GCS` e quais integrações estão ligadas.
- Subir um Redis local para rodar o fluxo com IA na máquina.
- Calcular o custo real por parecer com os registros de `AuditLog`.
- Investigar os 91 processos parados antes da admissibilidade.
- Montar um conjunto de perguntas com resposta conhecida para avaliar a busca do RAG na base real. O texto para testar outras formas de dividir as normas já está em `docs/estudo/normas/`.
- ~~Baixar dos sites oficiais o PDF da Res. 923/2022 e conferir as páginas 4 a 7.~~ Conferido em 03/12 com o PDF original: são fichas de fiscalização em imagem (§2f).
- Recarregar a Res. 923/2022 com OCR nas páginas 4 a 7, e mudar a carga para decidir o OCR página a página em vez de por arquivo.
- Comparar `P_jari/ROTEIRO_JULGAMENTO LLM/ROTEIRO_PARECER LLM.docx` com a spec `logica-pjari_v2.md`, e os dois modelos de parecer em Word com o PDF que o sistema gera.
- Com os PDFs originais: testar divisão por artigo com a formatação real e tirar cabeçalhos e rodapés de página do texto.
- **Pergunta 4 das seis frentes, respondida com os dados reais em 03/12:** das 174 admissibilidades de produção, nenhuma tem `tem_flagrante` marcado nem `data_conhecimento_infracao`, `data_conclusao_multa` ou `data_totalizacao_pontos` preenchidas. Confirma o achado N1 da frente 1: ninguém alimenta esses campos, então a decadência de multa é sempre calculada com dado ausente. **Atualização de 23/12/2026:** `data_totalizacao_pontos` passou a ser informada no passo 2 (só em suspensão) e define o marco da prescrição punitiva, no cálculo e no texto 3.1 do parecer. Os outros três campos seguem sem preenchimento.

### Limpezas/telas órfãs (ver `docs/telas.md` §10)
- Agente lateral (chat RAG): endpoints + `ChatMessage` sem UI.
- `Documento` tipos `autuacao`/`ata` previstos mas não usados no fluxo.
- Fluxo anônimo parcial (trava após criar o processo).
- `feedback_*` do parecer sem UI.

---

## 4. Arquivos alterados nesta rodada (NÃO commitados, salvo a exceção abaixo)
**Commitados e na `main` (commit `9c685ca`, 03/12/2026):** `core/banco.py`, `core/views_banco.py`, `core/urls.py`, `core/templates/core/banco.html`, `core/management/commands/importar_banco.py`, `core/tests/test_banco.py` e, do `templates/base.html`, só o item de menu "Banco de dados".

**Locais, não commitados:**
- `pjari.dump` — cópia de produção, fora do git via `.git/info/exclude`.
- `docs/estudo/normas/` — texto das 40 normas remontado do banco (03/12/2026), mais os scripts `remontar_normas.py` e `comparar_pdfs.py`.
- `docs/estudo/P_jari/` — PDFs originais das 40 normas, dois modelos de parecer e o roteiro de julgamento, enviados pelo outro desenvolvedor (03/12/2026). Inclui material próprio do projeto, não público.
- `docs/estudo/normativos_export/` — primeira remessa dele, redundante com `docs/estudo/normas/`.
- `.claude/launch.json` — sobe o servidor local no painel do navegador; ignorado pelo git.
- `pareceres/templates/pareceres/wizard.html` — "?" por passo.
- `templates/base.html` — "?" flutuante global.
- `docs/telas.md` — novo (referência).
- `docs/ESTADO-ESTUDO.md` — este arquivo.
- `docs/estudo/01` a `06` — relatórios das seis frentes (02/12/2026).
- `.env`, `.venv/` — locais, ignorados pelo git.

> Para ver o diff: `git status` e `git diff` (fora o commit `9c685ca`, nada foi adicionado ao índice).
