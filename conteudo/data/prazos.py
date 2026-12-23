"""
Eixo PRAZOS & admissibilidade — o core do P-JARI.

Piloto P1-002: prescrição intercorrente trienal (3 anos, Lei 9.873/99).

Conteúdo ANCORADO na base do próprio sistema:
- Metodologia de contagem: bloco C) de `logica-pjari_v2.md` (o "contrato" do
  P-JARI) — mesma regra que o `jari_math` aplica.
- Fonte primária: Lei nº 9.873/1999, art. 1º, §1º.

Permanece `status="rascunho"` (sem `aprovado_por`) até a revisão do Peterson.
Pontos marcados [CONFERIR] dependem da confirmação jurídica dele.
"""

from conteudo.tipos import (
    BlocoRegulatorio,
    Fonte,
    H2,
    Nota,
    OL,
    P,
    PaginaSEO,
    TabelaComparativa,
)

PAGINAS = [
    PaginaSEO(
        id="P1-002",
        eixo="prazos",
        slug="prescricao-intercorrente-trienal",
        title="Prescrição intercorrente trienal no recurso de trânsito",
        description=(
            "Recurso de trânsito parado por mais de 3 anos sem julgamento na JARI "
            "prescreve. Veja a regra da Lei 9.873/99 e como contar o prazo data a data."
        ),
        h1="Prescrição intercorrente trienal (3 anos) no recurso da JARI",
        query="prescrição intercorrente 3 anos trânsito",
        classe=2,
        status="rascunho",
        updated_at="2026-12-22",
        corpo=[
            # Resposta direta à query, logo no 1º parágrafo (AEO/GEO).
            P(
                "A **prescrição intercorrente trienal** ocorre quando o processo "
                "administrativo de trânsito fica paralisado por **mais de 3 anos** "
                "pendente de julgamento. No recurso à JARI, o prazo corre do "
                "**protocolo do recurso** até a **data da sessão de julgamento**: "
                "se o julgamento acontece depois do aniversário de 3 anos do "
                "protocolo, a prescrição está configurada e a pretensão punitiva "
                "se extingue."
            ),
            BlocoRegulatorio(
                texto=(
                    "“Incide a prescrição no procedimento administrativo paralisado "
                    "por mais de três anos, pendente de julgamento ou despacho, cujos "
                    "autos serão arquivados de ofício ou mediante requerimento da "
                    "parte interessada.”"
                ),
                fonte="Lei nº 9.873/1999, art. 1º, § 1º",
            ),
            H2("Quais datas entram na conta", id="datas"),
            P(
                "Pela metodologia do P-JARI, a análise usa **exclusivamente duas "
                "datas obrigatórias** — é vedado considerar qualquer outra "
                "movimentação processual, ato interno ou impulso administrativo "
                "intermediário:"
            ),
            TabelaComparativa(
                cabecalho=["Marco", "Data"],
                linhas=[
                    ["Início do prazo", "Protocolo do recurso na JARI"],
                    ["Fim do prazo", "Data da sessão de julgamento da JARI"],
                ],
                rodape="As mesmas duas datas que o julgador informa nas perguntas da Fase 1.",
            ),
            H2("Como se conta o prazo", id="como-contar"),
            OL(
                [
                    "Parta da data do **protocolo do recurso** na JARI.",
                    "Some **3 anos civis**, mantendo o mesmo dia e mês: essa é a "
                    "“data de aniversário de 3 anos”.",
                    "O prazo expira às **23:59 dessa data de aniversário** "
                    "(contagem calendário civil, data a data).",
                    "Compare com a **data da sessão de julgamento**: se a sessão for "
                    "**posterior** ao aniversário, a prescrição está configurada; se "
                    "for **anterior ou igual**, não está.",
                ]
            ),
            Nota(
                "Exemplo: protocolo em 14/03/2023 → aniversário de 3 anos em "
                "14/03/2026. Sessão em 15/03/2026 configura a prescrição; sessão em "
                "14/03/2026 (ou antes) não configura.",
                variante="info",
            ),
            H2("Não confundir com os outros prazos", id="nao-confundir"),
            P(
                "A intercorrente trienal (Lei 9.873/99) é diferente da **prescrição "
                "punitiva de 5 anos** e da **intercorrente bienal de 2 anos** do CTB. "
                "A bienal (art. 285, §6º, c/c art. 289-A do CTB) só se aplica a "
                "recursos protocolados a partir de **01/01/2024**; para protocolos "
                "anteriores, aplica-se a trienal da Lei 9.873/99. [CONFERIR com "
                "Peterson: a divergência Lei 14.599/2023 × 14.229/2021 na base da "
                "bienal ainda está em aberto.]"
            ),
            P(
                "Como o marco é uma data exata, o cálculo é **determinístico** — não "
                "é tarefa para IA genérica. É por isso que o P-JARI calcula o prazo "
                "pela regra fixa, não por texto gerado: veja "
                "[[/alternativa/chatgpt-para-julgar-recurso/|por que o ChatGPT erra o "
                "prazo]]. Configurada a prescrição, o voto segue o "
                "[[/modelos/parecer-jari-deferido/|modelo de parecer deferido]]."
            ),
        ],
        faq=[
            (
                "Qual o prazo da prescrição intercorrente trienal?",
                "Três anos. O processo administrativo paralisado por mais de 3 anos "
                "pendente de julgamento prescreve, nos termos do art. 1º, §1º, da Lei "
                "nº 9.873/1999.",
            ),
            (
                "De quando até quando se conta esse prazo na JARI?",
                "Do protocolo do recurso na JARI até a data da sessão de julgamento. "
                "Nenhuma outra movimentação intermediária entra na conta.",
            ),
            (
                "A prescrição intercorrente é a mesma coisa que a decadência?",
                "Não. A decadência atinge o prazo para a Administração constituir a "
                "penalidade; a prescrição intercorrente atinge a inércia do julgamento "
                "depois que o recurso já foi protocolado.",
            ),
            (
                "O período da COVID suspende esse prazo de 3 anos?",
                "Não. A blindagem da COVID (256 dias) incide sobre a decadência e a "
                "prescrição punitiva, não sobre a intercorrente, que mede a inércia do "
                "Estado após o recurso. [CONFERIR com Peterson.]",
            ),
        ],
        cta=(
            "O P-JARI calcula a prescrição intercorrente pela regra fixa, a partir "
            "das duas datas do processo — sem achismo."
        ),
        relacionados=["P2-001", "P6-001"],
        fontes=[
            Fonte(
                titulo="Lei nº 9.873/1999 (prescrição da ação punitiva da Administração Federal)",
                url="https://www.planalto.gov.br/ccivil_03/leis/l9873.htm",
                verificado_em="2026-12-22",
            ),
        ],
        aprovado_por="",  # rascunho: aguarda revisão do Peterson
    ),
]
