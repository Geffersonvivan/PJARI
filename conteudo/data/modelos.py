"""
Eixo MODELOS.

Piloto P2-001: modelo de parecer da JARI deferido (recurso provido).

Estrutura ancorada no Regimento Interno da JARI (Res. CETRAN/SC 008/2004) e na
praxe ementa → relatório → fundamentação → voto. O texto copiável é um MODELO
com marcadores [ENTRE COLCHETES] — nenhum número de auto, data ou processo é
inventado. `status="rascunho"` até a revisão do Peterson (membro julgador).
"""

from conteudo.tipos import (
    BlocoCopiavel,
    Fonte,
    H2,
    Nota,
    P,
    PaginaSEO,
    Passo,
    Passos,
)

PAGINAS = [
    PaginaSEO(
        id="P2-001",
        eixo="modelos",
        slug="parecer-jari-deferido",
        title="Modelo de parecer da JARI deferido (recurso provido)",
        description=(
            "Modelo de parecer da JARI para recurso deferido, com a estrutura ementa, "
            "relatório, fundamentação e voto — pronto para adaptar ao caso concreto."
        ),
        h1="Modelo de parecer da JARI deferido (recurso provido)",
        query="modelo parecer JARI deferido",
        classe=2,
        status="rascunho",
        updated_at="2026-12-22",
        corpo=[
            P(
                "Um **parecer deferido** é aquele em que a JARI conhece o recurso e, "
                "no mérito (ou por uma prejudicial, como a prescrição), dá-lhe "
                "provimento e **cancela a penalidade**. Ele segue quatro partes: "
                "**ementa, relatório, fundamentação e voto**. Abaixo, a estrutura e "
                "um modelo pronto para adaptar."
            ),
            H2("A estrutura em quatro partes", id="estrutura"),
            Passos(
                [
                    Passo(
                        "Ementa",
                        "Resumo normativo da decisão em poucas linhas: matéria, "
                        "fundamento legal e resultado (recurso conhecido e provido, "
                        "penalidade cancelada).",
                    ),
                    Passo(
                        "Relatório",
                        "Histórico objetivo do processo: quem recorre, qual a "
                        "penalidade e o auto, e as datas obrigatórias (protocolo do "
                        "recurso e sessão de julgamento).",
                    ),
                    Passo(
                        "Fundamentação",
                        "Primeiro a admissibilidade (tempestividade); depois as "
                        "prejudiciais de mérito (prescrição e decadência, que são "
                        "matéria de ordem pública); só então o mérito, se não estiver "
                        "prejudicado.",
                    ),
                    Passo(
                        "Voto",
                        "O dispositivo: conhecer o recurso e, no mérito, provê-lo, "
                        "cancelando a penalidade, com a fundamentação legal expressa.",
                    ),
                ]
            ),
            H2("Modelo pronto (deferimento por prescrição intercorrente)", id="modelo"),
            P(
                "Exemplo para o caso mais comum de deferimento — a prescrição "
                "intercorrente trienal. Substitua os marcadores entre colchetes pelos "
                "dados reais do processo:"
            ),
            BlocoCopiavel(
                titulo="Parecer — recurso provido por prescrição intercorrente",
                texto=(
                    "EMENTA: Recurso de infração. Prescrição intercorrente trienal "
                    "(art. 1º, §1º, da Lei nº 9.873/1999). Processo paralisado por mais "
                    "de três anos pendente de julgamento. Prescrição reconhecida. "
                    "Recurso conhecido e provido. Penalidade cancelada. Mérito "
                    "prejudicado.\n\n"
                    "RELATÓRIO: Trata-se de recurso interposto por [RECORRENTE] contra "
                    "a penalidade de [PENALIDADE], referente ao auto nº [Nº DO AUTO], "
                    "protocolado nesta JARI em [DATA DO PROTOCOLO]. A sessão de "
                    "julgamento ocorre em [DATA DA SESSÃO]. É o relatório.\n\n"
                    "FUNDAMENTAÇÃO: O recurso é tempestivo e dele se conhece. Antes do "
                    "mérito, examina-se a prescrição intercorrente: entre o protocolo "
                    "do recurso ([DATA DO PROTOCOLO]) e a sessão de julgamento ([DATA "
                    "DA SESSÃO]) transcorreram mais de três anos, tendo o prazo "
                    "expirado em [DATA DE ANIVERSÁRIO DE 3 ANOS], nos termos do art. "
                    "1º, §1º, da Lei nº 9.873/1999. Reconhecida a prescrição "
                    "intercorrente trienal, resta prejudicada a análise do mérito.\n\n"
                    "VOTO: Pelo CONHECIMENTO do recurso e, no mérito, pelo seu "
                    "PROVIMENTO, com o CANCELAMENTO da penalidade, em razão da "
                    "prescrição intercorrente trienal, restando prejudicada a análise "
                    "das demais teses. É como voto."
                ),
                variante="modelo",
            ),
            Nota(
                "Este é um modelo de redação, não uma decisão: as datas, o cálculo do "
                "prazo e o enquadramento legal devem refletir o processo real. Confira "
                "o cálculo em “prescrição intercorrente trienal”.",
                variante="alerta",
            ),
            P(
                "A base de cálculo do prazo está em "
                "[[/prazos/prescricao-intercorrente-trienal/|prescrição intercorrente "
                "trienal]]. Para entender por que a redação do voto não deve ser "
                "delegada a uma IA genérica, veja "
                "[[/alternativa/chatgpt-para-julgar-recurso/|P-JARI vs ChatGPT]]."
            ),
        ],
        faq=[
            (
                "Quais são as quatro partes de um parecer da JARI?",
                "Ementa, relatório, fundamentação e voto. A ementa resume a decisão; o "
                "relatório traz os fatos e as datas; a fundamentação enfrenta "
                "admissibilidade, prejudiciais e mérito; o voto é o dispositivo.",
            ),
            (
                "Quando o recurso é “conhecido e provido”?",
                "Conhecido quando é tempestivo e preenche os pressupostos de "
                "admissibilidade; provido quando a JARI acolhe a tese e cancela a "
                "penalidade, seja no mérito, seja por uma prejudicial como a prescrição.",
            ),
            (
                "Posso usar este modelo para qualquer deferimento?",
                "O modelo apresentado trata do deferimento por prescrição "
                "intercorrente. Para deferimento no mérito, a fundamentação muda — a "
                "ementa e o voto apontam a tese de mérito acolhida, não a prescrição.",
            ),
        ],
        cta=(
            "O P-JARI monta o parecer deferido já com a ementa, o relatório e o voto "
            "preenchidos a partir do processo."
        ),
        relacionados=["P1-002", "P6-001"],
        fontes=[
            Fonte(
                titulo=(
                    "Resolução CETRAN/SC nº 008/2004 — Regimento Interno das JARI de "
                    "Santa Catarina [CONFERIR número/vigência com Peterson]"
                ),
                url="",
                verificado_em="2026-12-22",
            ),
            Fonte(
                titulo="Lei nº 9.873/1999, art. 1º, §1º (fundamento do deferimento-exemplo)",
                url="https://www.planalto.gov.br/ccivil_03/leis/l9873.htm",
                verificado_em="2026-12-22",
            ),
        ],
        aprovado_por="",  # rascunho: aguarda revisão do Peterson
    ),
]
