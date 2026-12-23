"""Campos estruturados do relatório mensal. Todos os dados são fictícios."""

from datetime import date

from django.contrib.auth.models import User
from django.test import Client, TestCase

from pareceres.models import Admissibilidade, AnaliseTese, Pasta, Processo
from pareceres.services.service_teses import TITULO_SEM_TESES, _distribuir_fundamentacao
from pareceres.views_relatorio import (
    FUNDAMENTO_ANTES_DECADENCIA_CTB,
    FUNDAMENTO_TRANSICAO_SUSPENSAO,
    _montar_item,
)

ACOLHER = "A notificação fictícia não comprova a entrega."
REBATER_1 = "O agente tem fé pública para atestar os sinais; o art. 277 do CTB admite outros meios de prova."
REBATER_2 = "O aviso de recebimento fictício consta dos autos."
ANALISE = "\n\n".join(
    f"**Tese {n} – Síntese da alegação:** Alegação {n}.\n\n"
    f"**Conjunto probatório:** Prova {n}.\n\n"
    f"**Tese {n} – Alternativa (a) – Acolhimento:** {ACOLHER}\n\n"
    f"**Tese {n} – Alternativa (b) – Não acolhimento:** {texto}\n\n"
    f"[DECISAO_TESE_{n}]"
    for n, texto in ((1, REBATER_1), (2, REBATER_2))
)


class CamposBase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("jul", password="x")
        self.pasta = Pasta.objects.create(user=self.user, nome="12 - Dezembro")

    def _proc(self, resultado, **kw):
        dados = {
            "pa": "PA-FICTICIO-1", "recorrente": "PESSOA FICTICIA",
            "data_protocolo": date(2024, 2, 5), "data_sessao": date(2026, 12, 4),
        }
        return Processo.objects.create(
            user=self.user, pasta=self.pasta, resultado_final=resultado, **{**dados, **kw}
        )

    def _adm(self, processo, **kw):
        dados = {
            "data_infracao": date(2023, 1, 10), "tipo_penalidade": "suspensao",
            "infracao_documento": "Infração fictícia (art. 165-A do CTB)",
            "is_tempestivo": True, "has_prescricao_punitiva": False,
            "has_prescricao_intercorrente": False,
            "has_prescricao_intercorrente_bienal": False, "has_decadencia": False,
        }
        return Admissibilidade.objects.create(processo=processo, **{**dados, **kw})

    def _item(self, processo):
        return _montar_item(Processo.objects.get(pk=processo.pk))

    def _linhas(self, item):
        return {linha["rotulo"]: linha["valores"] for linha in item["linhas_campos"]}


class CamposRelatorioTest(CamposBase):
    def test_deferido_por_cada_prescricao(self):
        casos = (
            ("has_prescricao_intercorrente_bienal", "intercorrente_bienal",
             "CTB art. 285, § 6º, c/c art. 289-A; Lei 14.229/2021"),
            ("has_prescricao_intercorrente", "intercorrente_trienal",
             "Lei 9.873/1999, art. 1º, § 1º"),
            ("has_prescricao_punitiva", "punitiva_quinquenal", "Lei 9.873/1999, art. 1º"),
        )
        for flag, tipo, fundamento in casos:
            with self.subTest(tipo=tipo):
                p = self._proc("DEFERIDO")
                self._adm(p, **{flag: True})
                campos = self._item(p)["campos"]
                self.assertEqual(campos["prescricao"], "sim")
                self.assertEqual(
                    [(x["tipo"], x["fundamento"]) for x in campos["prescricoes"]],
                    [(tipo, fundamento)],
                )
                self.assertEqual(campos["resultado"], "deferido_penalidade_anulada")
                self.assertNotIn("teses", campos)

    def test_mostra_todas_as_prescricoes_configuradas(self):
        p = self._proc("DEFERIDO")
        self._adm(p, has_prescricao_punitiva=True, has_prescricao_intercorrente=True,
                  has_prescricao_intercorrente_bienal=True)
        self.assertEqual(self._linhas(self._item(p))["Prescrição"], [
            "Sim",
            "Intercorrente bienal: CTB art. 285, § 6º, c/c art. 289-A; Lei 14.229/2021",
            "Intercorrente trienal: Lei 9.873/1999, art. 1º, § 1º",
            "Punitiva quinquenal: Lei 9.873/1999, art. 1º",
        ])

    def test_decisao_do_julgador_prevalece(self):
        p = self._proc("DEFERIDO")
        self._adm(p, has_prescricao_intercorrente=True, julgador_prescricao_intercorrente=False,
                  is_tempestivo=True, julgador_tempestivo=False, julgador_decadencia=True)
        campos = self._item(p)["campos"]
        self.assertEqual(campos["prescricao"], "nao")
        self.assertEqual(campos["prescricoes"], [])
        self.assertEqual(campos["tempestivo"], "intempestivo")
        self.assertEqual(campos["decadencia"], "sim")

    def test_indeferido_com_teses_e_rebatimento(self):
        p = self._proc("INDEFERIDO")
        self._adm(p)
        teses = [
            AnaliseTese.objects.create(processo=p, ordem=n, titulo=f"Tese fictícia {n}", acolhida=False)
            for n in (1, 2)
        ]
        # Passa pela mesma distribuição que grava a fundamentação em produção.
        _distribuir_fundamentacao(teses, ANALISE)
        item = self._item(p)
        self.assertEqual(item["campos"]["resultado"], "indeferido_penalidade_mantida")
        self.assertEqual(item["campos"]["teses"], [
            {"tese": "Tese fictícia 1", "rebatimento": REBATER_1},
            {"tese": "Tese fictícia 2", "rebatimento": REBATER_2},
        ])
        self.assertEqual(self._linhas(item)["Julgamento do recurso"], ["04/12/2026"])

    def test_rebatimento_nao_e_presumido(self):
        p = self._proc("INDEFERIDO")
        for ordem, (texto, acolhida) in enumerate((
            ("", False), ("Análise fora do formato.", False),
            (ANALISE, False),  # duas alternativas (b): não dá para saber qual é
            (ANALISE.split("[DECISAO_TESE_1]")[0], None),  # tese sem decisão
        ), 1):
            AnaliseTese.objects.create(
                processo=p, ordem=ordem, titulo="T", fundamentacao=texto, acolhida=acolhida)
        self.assertEqual(
            [t["rebatimento"] for t in self._item(p)["campos"]["teses"]], [None] * 4)

    def test_placeholder_nao_e_tese(self):
        p = self._proc("INDEFERIDO")
        AnaliseTese.objects.create(processo=p, titulo=TITULO_SEM_TESES)
        self.assertEqual(self._item(p)["campos"]["teses"], [])

    def test_nao_conhecido_nao_vira_indeferido(self):
        p = self._proc("NAO_CONHECIDO")
        self._adm(p, is_tempestivo=False)
        item = self._item(p)
        self.assertEqual(item["campos"]["resultado"], "nao_conhecido")
        self.assertEqual(item["campos"]["tempestivo"], "intempestivo")
        self.assertNotIn("teses", item["campos"])
        self.assertEqual(self._linhas(item)["Resultado"], ["Não conhecido"])

    def test_sem_admissibilidade_e_sem_datas(self):
        p = self._proc("DEFERIDO", pa="", data_protocolo=None, data_sessao=None)
        linhas = self._linhas(self._item(p))
        self.assertEqual(linhas.pop("Resultado"), ["Deferido, penalidade anulada"])
        self.assertEqual(set(map(tuple, linhas.values())), {("Não consta",)})
        self.assertEqual(len(linhas), 8)

    def test_flag_nula_e_nao_consta(self):
        p = self._proc("DEFERIDO")
        self._adm(p, is_tempestivo=None, has_prescricao_punitiva=None, has_decadencia=None)
        campos = self._item(p)["campos"]
        self.assertIsNone(campos["tempestivo"])
        self.assertIsNone(campos["prescricao"])  # um tipo sem resposta não é "nao"
        self.assertIsNone(campos["decadencia"])

    def test_infracao_cortada_na_gravacao_e_sinalizada(self):
        p = self._proc("DEFERIDO")
        self._adm(p, infracao_documento="x" * 255)
        self.assertEqual(self._item(p)["campos"]["infracao_penalidade"]["infracao"], "x" * 255 + "…")

    def test_fundamento_da_decadencia(self):
        casos = (
            # (data da infração, penalidade, decadência, fundamento esperado)
            (date(2021, 4, 11), "multa", False, FUNDAMENTO_ANTES_DECADENCIA_CTB),
            (date(2021, 4, 11), "suspensao", True, FUNDAMENTO_ANTES_DECADENCIA_CTB),
            (date(2021, 4, 12), "multa", False, "CTB art. 282, §§ 6º e 7º; Lei 14.071/2020"),
            (date(2021, 4, 12), "multa", True, "CTB art. 282, §§ 6º e 7º; Lei 14.071/2020"),
            (date(2021, 10, 21), "suspensao", False, FUNDAMENTO_TRANSICAO_SUSPENSAO),
            (date(2021, 10, 22), "advertencia", True,
             "CTB art. 282, §§ 6º e 7º; Leis 14.071/2020 e 14.229/2021"),
            (date(2021, 10, 22), "cassacao", True,
             "CTB art. 282, § 6º, II, e § 7º; Leis 14.071/2020 e 14.229/2021"),
            (date(2021, 10, 22), "suspensao", False,
             "CTB art. 282, § 6º, II, e § 7º; Leis 14.071/2020 e 14.229/2021; "
             "Resolução CONTRAN 723/2018, art. 8º, § 3º (redação da Resolução 844/2021)"),
            (date(2023, 1, 1), "", False, None),
            (date(2023, 1, 1), "", True, None),
            (None, "multa", True, None),
        )
        for data, penalidade, decadencia, esperado in casos:
            with self.subTest(data=data, penalidade=penalidade, decadencia=decadencia):
                p = self._proc("DEFERIDO")
                self._adm(p, data_infracao=data, tipo_penalidade=penalidade, has_decadencia=decadencia)
                item = self._item(p)
                self.assertEqual(item["campos"]["decadencia_fundamento"], esperado)
                self.assertEqual(self._linhas(item)["Decadência"], [
                    "Sim" if decadencia else "Não", f"Fundamento: {esperado or 'não consta'}"])


class CamposNaTelaENoPdfTest(CamposBase):
    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.login(username="jul", password="x")
        p = self._proc("INDEFERIDO", relatorio_sintese_editada="Síntese editada fictícia.")
        self._adm(p, data_infracao=date(2020, 5, 1))
        tese = AnaliseTese.objects.create(processo=p, titulo="Tese <b>fictícia</b>", acolhida=False)
        _distribuir_fundamentacao([tese], ANALISE.split("\n\n**Tese 2")[0])
        self._proc("NAO_CONHECIDO", recorrente="SEM ADMISSIBILIDADE")
        self.url = f"/relatorio/{self.pasta.pk}/"

    def test_tela(self):
        resp = self.client.get(self.url)
        for texto in ("Síntese editada fictícia.", "Voto pelo conhecimento.", REBATER_1,
                      "Tese &lt;b&gt;fictícia&lt;/b&gt;", FUNDAMENTO_ANTES_DECADENCIA_CTB,
                      "05/02/2024", "Indeferido, penalidade mantida", "Não consta"):
            self.assertContains(resp, texto)
        self.assertNotContains(resp, ACOLHER)
        self.assertNotContains(resp, "indeferido_penalidade_mantida")

    def test_pdf_real(self):
        import fitz

        resp = self.client.get(f"{self.url}pdf/")
        self.assertEqual(resp.status_code, 200)
        with fitz.open(stream=resp.content, filetype="pdf") as doc:
            texto = " ".join(" ".join(pagina.get_text() for pagina in doc).split())
        for trecho in ("Síntese editada fictícia.", "Indeferido, penalidade mantida",
                       "O agente tem fé pública", "Não conhecido", "Não consta"):
            self.assertIn(trecho, texto)
        self.assertNotIn(ACOLHER, texto)
