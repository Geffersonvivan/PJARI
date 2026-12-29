"""
Eixo COMPARATIVOS / posicionamento.

Chave do eixo = "alternativa" (segmento da URL /alternativa/<slug>/), ainda que
a planilha-mestre rotule a coluna como "alternativas" — ver nota em `tipos.py`.

Piloto P6-001: P-JARI vs ChatGPT para julgar recurso de trânsito.

Posicionamento ancorado no diagnóstico estratégico do próprio P-JARI e na regra
de que prazos vêm de lei (cálculo determinístico), não de inferência de um LLM.
Nada de número de acórdão/jurisprudência inventado. `status="rascunho"`.
"""

from conteudo.tipos import (
    BlocoRegulatorio,
    Fonte,
    H2,
    Nota,
    P,
    PaginaSEO,
    TabelaComparativa,
)

PAGINAS = [
    PaginaSEO(
        id="P6-001",
        eixo="alternativa",
        slug="chatgpt-para-julgar-recurso",
        title="P-JARI vs ChatGPT para julgar recurso de trânsito",
        description=(
            "Usar o ChatGPT para julgar recurso de trânsito erra o prazo porque ele "
            "infere datas. Veja por que o cálculo da JARI tem de ser determinístico."
        ),
        h1="P-JARI vs ChatGPT para julgar recurso de trânsito",
        query="chatgpt para julgar recurso de trânsito",
        classe=2,
        status="rascunho",
        updated_at="2026-12-22",
        corpo=[
            P(
                "Um **LLM genérico como o ChatGPT erra o prazo** porque ele "
                "**infere** uma resposta plausível a partir de texto — e prazo de "
                "trânsito não se infere, se **calcula** por uma regra fixa de lei. "
                "O P-JARI separa as duas coisas: a conta do prazo é "
                "**determinística** (o motor `jari_math`), e a IA só redige em cima "
                "do resultado já calculado."
            ),
            BlocoRegulatorio(
                texto=(
                    "O prazo da prescrição intercorrente trienal é fixado em lei — "
                    "três anos de paralisação — e conta-se data a data entre o "
                    "protocolo e o julgamento. Não há margem para “estimar”: a data de "
                    "aniversário de 3 anos é um resultado aritmético, não uma opinião."
                ),
                fonte="Lei nº 9.873/1999, art. 1º, § 1º",
            ),
            H2("Onde a IA genérica falha", id="onde-falha"),
            TabelaComparativa(
                cabecalho=["Critério", "ChatGPT genérico", "P-JARI"],
                linhas=[
                    [
                        "Cálculo de prazo",
                        "Inferido do texto; erra dias e anos",
                        "Determinístico (jari_math), data a data",
                    ],
                    [
                        "Jurisprudência",
                        "Pode inventar número de acórdão/REsp",
                        "Base normativa com fonte primária citada",
                    ],
                    [
                        "Rastreabilidade",
                        "Resposta sem fonte verificável",
                        "Cada afirmação com a norma de origem",
                    ],
                    [
                        "Estrutura do parecer",
                        "Formato variável a cada conversa",
                        "Ementa, relatório, fundamentação e voto",
                    ],
                    [
                        "Responsabilidade",
                        "Nenhuma garantia de ordem pública",
                        "Prescrição e decadência tratadas antes do mérito",
                    ],
                ],
                rodape="Comparativo de produto; a decisão final é sempre do membro julgador.",
            ),
            H2("Por que “inferir” é o problema", id="inferir"),
            P(
                "Pedir a um modelo de linguagem a data em que um prazo expira é pedir "
                "um palpite bem escrito. Para uma multa, um erro de contagem muda o "
                "resultado — mantém uma penalidade prescrita ou cancela uma válida. "
                "O P-JARI tira esse risco da IA e o devolve à **regra**: o cálculo é "
                "do `jari_math`; o texto do voto é gerado só depois, sobre números "
                "que já estão certos."
            ),
            Nota(
                "O risco de “alucinação” de jurisprudência é real e documentado: um "
                "LLM de busca pode citar um acórdão que não existe. Por isso o P-JARI "
                "ancora as afirmações de direito em fonte primária, com data de "
                "verificação.",
                variante="alerta",
            ),
            P(
                "Veja o cálculo que a IA genérica erra em "
                "[[/prazos/prescricao-intercorrente-trienal/|prescrição intercorrente "
                "trienal]] e como o resultado vira voto no "
                "[[/modelos/parecer-jari-deferido/|modelo de parecer deferido]]."
            ),
        ],
        faq=[
            (
                "Posso usar o ChatGPT para julgar um recurso de trânsito?",
                "Para redigir, com cautela; para calcular prazos, não. O LLM infere "
                "datas e pode errar a contagem, além de poder citar jurisprudência "
                "inexistente. O cálculo precisa ser determinístico.",
            ),
            (
                "Por que o P-JARI não deixa a IA calcular o prazo?",
                "Porque prazo é regra fixa de lei, não inferência. O P-JARI calcula o "
                "prazo pelo motor jari_math e usa a IA apenas para redigir sobre o "
                "resultado já calculado.",
            ),
            (
                "O P-JARI decide no lugar do julgador?",
                "Não. Ele assessora: calcula prazos, organiza a admissibilidade e "
                "monta o parecer. A análise e a decisão final são de responsabilidade "
                "exclusiva do membro julgador.",
            ),
        ],
        cta=(
            "Compare na prática: deixe o P-JARI calcular o prazo e montar o parecer, "
            "sem o risco de a IA inventar a conta."
        ),
        relacionados=["P1-002", "P2-001"],
        fontes=[
            Fonte(
                titulo="Diagnóstico estratégico P-JARI (dez/2026) — posicionamento do produto",
                url="",
                verificado_em="2026-12-22",
            ),
            Fonte(
                titulo="Lei nº 9.873/1999, art. 1º, §1º (prazo fixado em lei, não inferido)",
                url="https://www.planalto.gov.br/ccivil_03/leis/l9873.htm",
                verificado_em="2026-12-22",
            ),
        ],
        aprovado_por="",  # rascunho: aguarda revisão do Peterson
    ),
]
