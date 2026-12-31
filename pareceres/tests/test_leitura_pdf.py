"""Dados do passo 2 lidos do PDF por regra fixa. Todos os textos e números são fictícios."""

import datetime
import json
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase

from core.models import UserProfile
from pareceres.estado import FaseProcesso
from pareceres.models import Admissibilidade, Documento, Processo
from pareceres.services import leitura_pdf, service_documentos

D = datetime.date

AVISO = ("Notifico que foi instaurado o processo administrativo nº 1234/2022 de SUSPENSÃO DO DIREITO "
         "DE DIRIGIR, conforme disposto no art. 261, {inciso} da Lei 9.503/97")
COM_DEFESA = "o condutor foi notificado da instauração do PSDD e apresentou defesa escrita a respeito dos fatos"
SEM_DEFESA = "o infrator foi notificado da autuação do processo, contudo, não interpôs\ndefesa."
NP_MULTA = "Emissão Not.Penalidade - SNE - Data Notificação: 01/12/2022"
DECISAO = "Notificação de Decisão - CIRETRAN - Protocolado em: {data}"
ENCERRAMENTO = "Conclusão esta do processo de multa que ocorreu em 10/05/2021 e, uma vez que apresentada defesa"


def pdf(*paginas):
    return "\n\n---\n\n".join(f"## Página {n}\n\n{t}" for n, t in enumerate(paginas, 1))


class LerTest(SimpleTestCase):
    def _valor(self, campo, *paginas):
        return leitura_pdf.ler(pdf(*paginas)).get(campo, {}).get("valor")

    def test_le_os_quatro_dados_com_a_pagina(self):
        self.assertEqual(
            leitura_pdf.ler(pdf("Capa", AVISO.format(inciso="I"), COM_DEFESA, ENCERRAMENTO)), {
                "pa": {"valor": "1234/2022", "pagina": 2},
                "origem_suspensao": {"valor": "pontos", "pagina": 2},
                "tem_defesa_previa": {"valor": "sim", "pagina": 3},
                "data_conclusao_multa": {"valor": "2021-05-10", "pagina": 4},
            })

    def test_sem_informacao_nao_devolve_nada(self):
        for texto in ("", None, "Recurso sem nenhum dos dados."):
            self.assertEqual(leitura_pdf.ler(texto), {})

    def test_numero_do_edital_de_outras_pessoas_nao_vence(self):
        edital = "processo administrativo nº 9/2020, processo administrativo nº 777/2020"
        proprio = "Processo Administrativo nº 1.234/2022"
        self.assertEqual(self._valor("pa", edital, proprio, "PROCESSO Nº 01234/2022"), "1234/2022")
        self.assertIsNone(self._valor("pa", edital, proprio))

    def test_origem_pelo_inciso(self):
        self.assertEqual(self._valor("origem_suspensao", AVISO.format(inciso="II")), "infracao")
        self.assertIsNone(self._valor(
            "origem_suspensao", AVISO.format(inciso="I"), AVISO.format(inciso="II")))
        self.assertIsNone(self._valor("origem_suspensao", "Citou o art. 261, I do CTB na defesa."))

    def test_defesa_previa_so_com_relato_claro(self):
        for texto in (SEM_DEFESA, "NÃO foi apresentada defesa prévia tempestivamente",
                      "ou caso seja apresentada Defesa Prévia, de 360 dias",
                      "foi notificado e não apresentou defesa", COM_DEFESA + ". " + SEM_DEFESA):
            with self.subTest(texto=texto):
                self.assertIsNone(self._valor("tem_defesa_previa", texto))

    def test_encerramento_ignora_alegacao_da_defesa_data_invalida_e_conflito(self):
        for texto in ("A autuação teve seu encerramento e pontos registrados em 10/05/2021",
                      ENCERRAMENTO.replace("10/05", "31/02"),
                      ENCERRAMENTO + ". " + ENCERRAMENTO.replace("10/05", "11/05")):
            with self.subTest(texto=texto):
                self.assertIsNone(self._valor("data_conclusao_multa", texto))

    def test_notificacao_da_suspensao_e_a_de_decisao(self):
        certa = DECISAO.format(data="13/09/2023")
        self.assertEqual(self._valor("data_np", NP_MULTA, certa), "2023-09-13")
        for texto in (NP_MULTA, "Notificação do Condutor - Decisão CIRETRAN - Protocolado em: 24/10/2023",
                      certa + "\n" + DECISAO.format(data="14/09/2023")):
            with self.subTest(texto=texto):
                self.assertIsNone(self._valor("data_np", texto))


class PreencherPasso2Test(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="julgador_leitura", password="test123")
        UserProfile.objects.filter(user=self.user).update(jari="JARI REGIONAL FICTICIA")
        self.client.login(username="julgador_leitura", password="test123")
        self.processo = Processo.objects.create(user=self.user, fase=FaseProcesso.DOCUMENTOS_EXTRAINDO)
        self.doc = Documento.objects.create(
            processo=self.processo, tipo="consolidado", arquivo="ficticio.pdf")

    def _extrair(self, *paginas, ia="", tipo="suspensao"):
        ocr = {"paginas": [{"numero": n, "texto": t} for n, t in enumerate(paginas, 1)],
               "texto_completo": "x", "total_paginas": len(paginas), "confianca_media": 0.99, "latency_ms": 1}
        resposta = f"RECORRENTE: FULANO FICTICIO | CONFIANCA: ALTA\nTIPO_PENALIDADE: {tipo} | CONFIANCA: ALTA{ia}"
        with patch.object(service_documentos, "_tentar_document_ai", return_value=ocr), \
                patch.object(service_documentos, "_tentar_gemini", return_value=resposta), \
                patch.object(service_documentos, "_tentar_anthropic", return_value=resposta):
            self.assertTrue(service_documentos.execute(self.processo).ok)
        self.processo.refresh_from_db()
        return self.client.get(f"/api/processo/{self.processo.pk}/dados-extraidos/").json()

    def test_extracao_preenche_e_informa_a_pagina(self):
        dados = self._extrair(AVISO.format(inciso="I"), COM_DEFESA, ENCERRAMENTO)
        self.assertEqual(
            [dados[c] for c in ("pa", "origem_suspensao", "tem_defesa_previa", "data_conclusao_multa",
                                "data_totalizacao_pontos")],
            ["1234/2022", "pontos", "sim", "10/05/2021", "10/05/2021"])
        self.assertEqual(dados["leitura"]["tem_defesa_previa"]["pagina"], 2)

    IA = ("\nDATA_INFRACAO: 10/05/2022 | CONFIANCA: ALTA\nDATA_NP: 01/12/2022 | CONFIANCA: ALTA"
          "\nDATA_INSTAURACAO: 15/06/2023 | CONFIANCA: ALTA")

    def test_ia_le_a_notificacao_da_multa_e_a_regra_corrige(self):
        dados = self._extrair(NP_MULTA, DECISAO.format(data="13/09/2023"), ia=self.IA)
        self.assertEqual(dados["data_np"], "13/09/2023")
        self.assertEqual(dados["leitura"]["data_np"]["pagina"], 2)
        # O confronto do passo 2 usa a data corrigida: não acusa divergência com a da multa.
        with patch("pareceres.tasks.calcular_admissibilidade_task.delay") as delay:
            delay.return_value.id = "task-ficticia"
            resp = self.client.post(
                f"/api/processo/{self.processo.pk}/confirmar-dados/", content_type="application/json",
                data=json.dumps({"tipo_penalidade": "suspensao", "data_np": "2023-09-13",
                                 "data_conclusao_multa": "2023-01-31", "tem_defesa_previa": "nao",
                                 "force_validacao": True}))
        self.assertEqual(resp.status_code, 200)

    def test_notificacao_anterior_a_instauracao_fica_vazia(self):
        self.assertEqual(self._extrair(NP_MULTA, ia=self.IA)["data_np"], "")

    def test_na_multa_vale_a_data_da_ia(self):
        dados = self._extrair(NP_MULTA, ia=self.IA, tipo="multa")
        self.assertEqual((dados["tipo_penalidade"], dados["data_np"]), ("multa", "01/12/2022"))

    def test_o_que_falta_fica_vazio(self):
        dados = self._extrair(AVISO.format(inciso="II"), SEM_DEFESA)
        self.assertEqual(dados["origem_suspensao"], "infracao")
        self.assertEqual((dados["tem_defesa_previa"], dados["data_conclusao_multa"]), ("", ""))
        self.assertEqual(set(dados["leitura"]), {"pa", "origem_suspensao"})

    def test_data_sem_origem_nao_vira_infracao_especifica(self):
        dados = self._extrair(ENCERRAMENTO)
        self.assertEqual(dados["data_conclusao_multa"], "10/05/2021")
        self.assertEqual(dados["origem_suspensao"], "")

    def test_nao_troca_o_que_o_julgador_informou(self):
        self.processo.pa = "55/2020"
        self.processo.save()
        Admissibilidade.objects.create(
            processo=self.processo, tem_defesa_previa=False, data_conclusao_multa=D(2021, 1, 2))
        dados = self._extrair(AVISO.format(inciso="I"), COM_DEFESA, ENCERRAMENTO)
        self.assertEqual(
            [dados[c] for c in ("pa", "tem_defesa_previa", "data_conclusao_multa", "origem_suspensao")],
            ["55/2020", "nao", "02/01/2021", "infracao"])

    def test_correcao_do_julgador_prevalece_na_confirmacao(self):
        self._extrair(AVISO.format(inciso="I"), COM_DEFESA, ENCERRAMENTO)
        with patch("pareceres.tasks.calcular_admissibilidade_task.delay") as delay:
            delay.return_value.id = "task-ficticia"
            resp = self.client.post(
                f"/api/processo/{self.processo.pk}/confirmar-dados/", content_type="application/json",
                data=json.dumps({"pa": "99/2023", "data_infracao": "2020-03-01", "tipo_penalidade": "suspensao",
                                 "tem_defesa_previa": "", "data_conclusao_multa": "",
                                 "data_totalizacao_pontos": "", "force": True}))
        self.assertEqual(resp.status_code, 200)
        self.processo.refresh_from_db()
        adm = Admissibilidade.objects.get(processo=self.processo)
        self.assertEqual(self.processo.pa, "99/2023")
        self.assertEqual((adm.tem_defesa_previa, adm.data_conclusao_multa, adm.data_totalizacao_pontos),
                         (None, None, None))

    def test_processo_antigo_sem_leitura_continua_abrindo(self):
        self.doc.extracao_json = {"provider": "Gemini"}
        self.doc.save()
        dados = self.client.get(f"/api/processo/{self.processo.pk}/dados-extraidos/").json()
        self.assertIsNone(dados["leitura"])
        self.assertEqual(dados["origem_suspensao"], "")
