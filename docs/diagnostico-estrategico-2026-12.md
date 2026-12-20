# Diagnóstico estratégico do P-JARI

**Data:** 17/12/2026
**Framework de referência:** talk "Tendências Tech e Fronteiras da IA para o Empreendedor" (Gustavo Gadotti Duwe)
**Método:** aplicação do framework ao P-JARI, com duas conclusões corrigidas após conferir o código (`core/billing.py`, `core/models.py`, `pareceres/models.py`).

> Observação: o documento da talk encaixa na tarefa — é um framework de avaliação de modelo de negócio. Sem descasamento. Dois pontos que seriam afirmados errado foram corrigidos pela leitura do código; estão marcados abaixo.

---

## 1. Onde estamos nos frameworks

### System of Record → Workflow → Intelligence → Action

Não somos System of Record (bom — é o que o mercado penaliza). Já passamos de Workflow: não só movemos o processo pelos 6 passos, **produzimos o artefato** (parecer, admissibilidade, cálculo de prazo).

**Posicionamento:** System of Intelligence com um pé no System of Action. O parecer sai pronto (`texto_ia`), mas quem assina é o julgador.

**Ponto que a talk ignora e vale para nós:** `"inferência proibida"` é um teto **deliberado e correto**. Num ato quase-judicial não podemos nem devemos ser "carro autônomo" — a responsabilidade decisória é do julgador por necessidade jurídica. Logo, nossa diferenciação **nunca será autonomia**. Tem que ser **correção, auditabilidade, velocidade e dado proprietário**. Quem prometer "o agente decide sozinho" nesse nicho vende passivo, não valor.

### Precificação — CORREÇÃO 1

Hipótese inicial: "modelo de assento, exposto ao churn silencioso". **O código desmente:** `billing.py` → *"Cada processo = 1 crédito"*; planos tipo Básico 40 processos/mês a R$360. **Já estamos no estágio 3 da talk (por uso)**, não em assento. É uma vantagem real: estamos à frente do modelo que a talk diz que vai morrer.

### GTM

Stripe + créditos + self-serve aponta para assinatura individual (PLG/inbound leve). Mas o comprador real num JARI pode ser o órgão público, não o julgador PF. Isso importa (seção 2).

### Verticalização

Caso extremo da tese "vertical ganha": recurso de trânsito, JARI, SC. Verdadeiro, com um porém que a talk não cobre: existe **piso de TAM** (seção 2).

---

## 2. Valor na mesa / riscos não percebidos

**a) Preço baixo demais para o ROI entregue.** R$360 / 40 processos = **R$9/processo**. Um parecer de 1–2h de julgador, a custo-hora de R$100–200, dá ROI de **10x a 40x**. A régua da talk é 5–10x. Estamos acima → subcaptura estrutural. E precificamos sobre **volume de rascunhos**, não sobre **valor entregue** (horas poupadas, pauta vencida, parecer que se sustenta em recurso).

**b) Teste incômodo da talk:** *"o que você entrega que o cliente não replica numa tarde com o Claude por US$ 20/mês?"*
Um julgador **pode** colar o processo no ChatGPT. O que ele **não** replica:
- `jari_math` — prazo/tempestividade determinístico. LLM erra data; nós não. Fosso real, correção-crítica.
- Máquina de estados de admissibilidade com `julgador_*` prevalecendo sobre flags — procedimento JARI codificado.
- **O prêmio que ainda não temos:** prova de que os pareceres **sobrevivem a recurso**.

A prosa está comoditizando. **Se a prosa for nosso valor, perdemos.** O valor tem que ser o que o Claude cru não faz: nunca errar prazo, nunca inventar artigo do CTB, e ter dado de que funciona.

**c) O fosso de dados existe mas está dormindo — CORREÇÃO 2.** Hipótese inicial: "não capturam feedback". **Falso.** `Parecer` tem `texto_ia` vs `texto_editado` (gerado vs assinado), `feedback_score`, `feedback_tags`, `feedback_notas`. A infraestrutura do Company Brain está lá. Riscos:
- Não estar **ativada**: provavelmente não computamos **distância de edição** (quão perto o rascunho chega do assinado) como métrica de produto nem como prova de venda.
- Falta a camada que importa: `feedback_score` é "o julgador gostou", **não** "o parecer estava juridicamente certo". Não capturamos o **desfecho externo** (mantido/reformado em instância seguinte) — o único dado que ninguém mais tem.

**d) Teto de TAM não precificado.** JARI de SC é pequeno (dezenas de julgadores). A talk celebra vertical mas não avisa que um vertical de uma UF pode ser pequeno demais para escala (ótimo negócio de caixa, sim). **Validar o número real de pagantes em SC.** Boa notícia no código: créditos são por usuário, não SC-hardcoded, e o núcleo (`jari_math`, tempestividade) é **CTB federal — portável**. Todo estado e milhares de municípios têm JARI.

**e) Quem paga?** Self-serve/Stripe encaixa no julgador PF. Se o comprador for o órgão → licitação/empenho, ciclo longo, incompatível com cartão. Produto e GTM precisam combinar com o comprador real.

**f) Sem usuários reais ainda** (só testadores). Toda a conversa de ROI/preço é **hipótese** até um testador converter. Instrumentar ROI real é o item #1.

---

## 3. Como ser mais difícil de substituir

1. **Correção como marca:** "nenhum julgador é reformado por erro de prazo ou de direito usando o P-JARI." Prazo determinístico + fundamentação conferida contra CTB/resolução vigente (zero direito inventado) + trilha de auditoria.
2. **Ativar o fosso que já capturamos:** `texto_ia` vs `texto_editado` → distância de edição = KPI de quão perto estamos do System of Action e prova de venda.
3. **Capturar o desfecho externo:** "nossos pareceres se mantêm em X% dos recursos."
4. **Company Brain por JARI/julgador:** posições firmadas, formatação, precedente local. Quanto mais usa, mais escreve como ele → custo de troca composto.
5. **Motor de replicação por jurisdição:** legislação por configuração; novo estado/município vira cadastro, não reescrita.

---

## 4. Ideias concretas para 2027

1. **Instrumentar ROI já (Q1):** por processo — minutos antes/depois, distância de edição `texto_ia`↔`texto_editado`, taxa de override de admissibilidade. Maior lacuna hoje.
2. **Rever preço para cima / por valor:** R$9/processo com ROI 10–40x é subcaptura. Testar tiers por valor com os primeiros convertidos; frameando renovação em horas poupadas.
3. **Loop de desfecho jurídico:** ligar `texto_ia`/`texto_editado`/feedback ao resultado em instância seguinte.
4. **Camada anti-alucinação de citação** como feature nomeada: todo artigo/resolução conferido contra base vigente → "zero direito inventado".
5. **Arquitetura multi-jurisdição:** testa se o teto de TAM pode ser rompido. Núcleo é CTB federal; só a camada de resolução/jurisprudência é por UF.
6. **Reposicionar o pitch:** de "assistente" para **"vence a pauta mais rápido e nunca perde por erro processual."**
7. **Decidir o comprador** (julgador vs órgão) e alinhar cobrança/contrato.
8. **Formalizar o papel de FDE:** Peterson (domínio) + Samir (build) é a ponte que a talk chama de profissão mais valiosa. O ativo defensável é o Peterson traduzindo realidade-JARI em regra/dado codificado — não deixar virar conhecimento tácito.

---

## Frase de fechamento

O risco do P-JARI **não** é ser System of Record — isso foi evitado. Os dois riscos reais são **(a)** um TAM de uma UF que pode ser pequeno demais e **(b)** um fosso de prosa que a IA geral corrói. A defensabilidade tem que vir de **dado de desfecho proprietário + correção + replicação de jurisdição** — e nenhum dos três está pronto, embora a infraestrutura de captura já esteja no lugar. Estamos "entre o cliente e o resultado" (bom), mas ainda cobrando pouco pela entrega e sem provar que ela se sustenta.

---

## Checklist de diagnóstico (para reuso periódico)

- [ ] O produto registra ou gera resultado? (Record vs Action)
- [ ] O que entregamos que o cliente não replica numa tarde com o Claude?
- [ ] Se o cliente ficar 2x mais eficiente com IA, nossa receita sobe ou cai?
- [ ] GTM é individual (PF) ou órgão (licitação)? Estão misturados?
- [ ] Qual o ROI real entregue por processo? Está entre 5x e 10x?
- [ ] Precificamos por volume de rascunho ou por valor entregue?
- [ ] Estamos computando distância de edição `texto_ia`↔`texto_editado`?
- [ ] Capturamos o desfecho jurídico externo (mantido/reformado)?
- [ ] A arquitetura comporta nova jurisdição por configuração?
- [ ] Quantos pagantes reais existem no TAM atual (SC)?
