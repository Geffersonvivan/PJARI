# Correção jurídica: plano e perguntas para o Peterson

> Escrito em 17/12/2026. Os números vêm da cópia de produção de 17/12 (230 processos, 170 admissibilidades com data de infração).
> A decadência não foi alterada. Tudo o que toca nela está aqui como pergunta, não como mudança.

## Como ler

- **Parte 1**: o que dá para corrigir sem perguntar nada ao Peterson. Falta só o seu "pode".
- **Parte 2**: perguntas para levar a ele. Cada uma diz o que o sistema faz hoje, por que importa e o que muda conforme a resposta.
- **Parte 3**: ordem de execução depois das respostas.

---

## Parte 1. Dá para corrigir já

| # | Problema | Onde | Correção proposta |
|---|---|---|---|
| 1.1 | O parecer só recebe a análise da **primeira** tese. Das demais, recebe só o título, e escreve sobre elas mesmo assim. | `pareceres/services/service_parecer.py` (`analise_tese_texto = teses[0].fundamentacao`) | Enviar a análise de todas as teses. |
| 1.2 | O parecer não recebe **qual tese o julgador acolheu**. Ele deduz pelo resultado. | mesmo arquivo, montagem do prompt | Enviar, por tese, "ACOLHIDA" ou "NÃO ACOLHIDA", e o resultado já calculado. |
| 1.3 | Na rota de mérito, a auditoria aceita um parecer que diz DEFERIDO mesmo sem nenhuma tese acolhida. Só reprova se não houver resultado nenhum. | `pareceres/services/service_auditoria.py`, item 2 | Exigir INDEFERIDO quando nenhuma tese foi acolhida. |
| 1.4 | A assinatura do parecer sai sempre "Relator – JARI REGIONAL DE CHAPECÓ". | `pareceres/prompts/phase_5.py:79` | Feito em 28/12/2026: campo "JARI" no perfil, em texto livre. A pergunta 9 segue aberta (nomes das outras JARIs e cabeçalho do PDF). |
| 1.5 | Quatro páginas da Res. 923/2022 (fichas de fiscalização do exame toxicológico) estão fora da base, porque são imagem. | `ingerir_normativos`: só faz OCR se o PDF inteiro não tiver texto | Decidir o OCR página a página e recarregar essa norma. Os PDFs originais já estão em `docs/estudo/P_jari/`. |

Correção ao relatório anterior: a auditoria **já** confere o texto editado pelo julgador (o mesmo que vai para o PDF). O estudo de 02/12 apontava o contrário; foi corrigido depois.

---

## Parte 2. Perguntas para o Peterson

### 1. Recurso intempestivo: "não conhecido" ou "indeferido"?

**Hoje:** o sistema grava o resultado como "Não conhecido" (é o que aparece na home e nas estatísticas), mas o texto do parecer sai com **RESULTADO: INDEFERIDO** e "voto pelo INDEFERIMENTO", porque o roteiro do parecer manda assim.

- a) No voto de um recurso fora do prazo, qual é a redação correta: "não conheço do recurso" ou "indefiro"?
- b) Qual verbo fecha o voto nesse caso? Hoje é "MANTENDO a penalidade".
- c) No relatório de leitura da sessão, esse processo entra como indeferido ou em linha própria?

**O que muda:** se for "não conhecido", altero o roteiro do parecer e a auditoria para aceitar essa redação. Se for "indeferido", o sistema passa a gravar indeferido e a categoria "Não conhecido" some das telas.

### 2. Multa: o sistema não sabe se houve flagrante

**Hoje:** a regra é 180 dias com flagrante e 360 dias sem flagrante, contados da data em que o órgão tomou conhecimento. Nenhuma tela pergunta se houve flagrante nem pede essa data. Sem a informação, o sistema calcula sempre como "180 dias a partir da infração".

Na prática isso pesou pouco até agora: dos 170 processos, só 7 são de multa (6 depois de 22/10/2021), e em 4 deles o sistema apontou decadência.

- a) Autuação por radar, lombada eletrônica ou videomonitoramento conta como "sem flagrante"?
- b) Onde, nos autos, aparece a "data do conhecimento da infração pelo órgão autuador"? É a data do AIT, a do processamento, outra?
- c) Você aceita que o passo 2 ganhe duas perguntas só para processos de multa: "houve flagrante?" e "data do conhecimento"? O cálculo continua igual; hoje ele já tem os dois caminhos prontos, só não recebe o dado.
- d) Quando o julgador não souber responder, qual é o padrão seguro: assumir flagrante (180 dias, como hoje) ou deixar a decadência como "revisar"?

### 3. Suspensão e cassação depois de 22/10/2021

**Hoje:** a regra é 360 dias contados da conclusão do processo da multa que deu causa. O campo dessa data existe, mas nenhuma tela o preenche. São 49 processos nessa situação na base, a maior parte do uso real. Em 14 deles o sistema não chegou a resultado nenhum para a decadência.

- a) Onde consta, nos autos, a data em que a multa se tornou definitiva?
- b) Quando ela não consta, o que o julgador faz hoje?
- c) Aceita que essa data seja pedida no passo 2, quando a penalidade for suspensão ou cassação?

### 4. Multa de 12/04/2021 a 21/10/2021: a regra dos "360 dias até a decisão final"

**Hoje:** quando a notificação saiu dentro dos 180 dias, o sistema ainda testa se passaram mais de 360 dias entre a infração e a **data da sessão da JARI**, e se passaram declara decadência. Como a sessão acontece anos depois, toda multa desse período sairia como "Decadência: SIM". Essa conta não está no roteiro jurídico (lá o prazo é só para expedir a notificação).

Nunca aconteceu na base: não há nenhuma multa desse período entre os processos julgados.

- a) Essa segunda conta existe? Se existe, qual é a "decisão final" que conta: a notificação de penalidade, o julgamento da defesa prévia, outra?
- b) Se não existe, posso desligar só esse trecho? É a única alteração na decadência que eu proporia, e só com o seu sim.

### 5. Duas dúvidas de leitura do roteiro

- a) **"NÃO SE APLICA"**: quando a decadência não se aplica (infração antes de 12/04/2021, ou suspensão no período intermediário), o sistema trata como "NÃO" para decidir o rumo do parecer. Está certo, ou "não se aplica" deveria aparecer diferente de "não" no texto do voto?
- b) **Desconto da COVID (256 dias)**: quando o prazo pega só uma parte do período de 20/03/2020 a 30/11/2020, desconta-se os 256 dias inteiros ou só os dias que caíram dentro do período?

### 6. O julgador corrige o sistema: por quê?

Em 119 processos com decisão sobre decadência, o julgador inverteu o cálculo automático 8 vezes: 5 vezes o sistema disse "não" e o julgador marcou "sim", 3 vezes o contrário.

- a) Você lembra do motivo nesses casos? Se eu listar os 8 processos (número do PA e datas), consegue dizer o que o sistema errou?

Essa é a forma mais barata de achar erro de cálculo sem reabrir a decadência inteira.

### 7. Indeferimento resumido (já implementado, falta a sua conferência)

**O que mudou:** quando nenhuma tese é acolhida, a seção "Teses defensivas" agora sai em **um parágrafo só, de até 8 linhas**: enumera as teses, uma oração para cada, e dá em conjunto o motivo do não acolhimento com o fundamento principal. Antes vinha um parágrafo por tese (até 700 palavras com 5 teses).

- a) Esse formato serve? Prefere outro tamanho?
- b) O resumo deve citar artigo e norma, ou basta o motivo?
- c) Quando **uma** tese é acolhida e as outras não: analisa por extenso só a acolhida e resume as demais, ou mantém todas por extenso como hoje?
- d) Recurso com uma tese só: resumo também, ou análise normal?

### 8. Quando a busca de normas falha

**O que mudou:** se a base normativa não responde, o sistema agora para, avisa o julgador e oferece "Tentar novamente". Antes ele seguia e escrevia o parecer sem norma. Se só a pesquisa de jurisprudência na internet falha, ele continua, usando apenas a base normativa.

- a) Concorda em seguir sem a jurisprudência da internet, ou prefere que pare também?
- b) Nesse caso, o julgador deve ver um aviso na tela das teses ("análise feita sem pesquisa de jurisprudência")?

### 9. Assinatura do parecer

- a) Qual é o texto correto da assinatura para outras JARIs? "Relator – JARI REGIONAL DE [cidade]" serve para todas, ou há JARIs com outro nome (municipal, DEINFRA, PRF)?
- b) Existe uma lista oficial das JARIs de SC que eu possa usar como opções?
- c) O cabeçalho do PDF (brasão, nome do órgão) também muda por JARI?

### 10. Pendências que já estavam com ele

- a) Votos-modelo para o relatório de leitura da sessão (maior ganho de tempo apontado na reunião de 09/12).
- b) Lista do que sai da interface: fórum, banco de teses, suporte por WhatsApp, tabela de datas sensíveis.

---

## Parte 3. Ordem depois das respostas

1. Itens 1.1 a 1.3 (parecer recebe todas as análises e as decisões; auditoria exige indeferido). Sem dependência.
2. Pergunta 1 (intempestivo): ajuste pequeno de roteiro e auditoria.
3. Perguntas 2 e 3: campos novos no passo 2. O cálculo não muda.
4. Pergunta 9: campo da JARI no perfil.
5. Pergunta 4: só se ele confirmar que a segunda conta não existe.
6. Pergunta 6: revisar os 8 casos com ele antes de qualquer outra mudança de cálculo.
