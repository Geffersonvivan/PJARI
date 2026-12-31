"""
Decadência (art. 282, §§ 6º, 6º-A e 7º, CTB) na suspensão, na cassação, na multa e na
advertência: cálculo gravado, texto 3.4 do parecer, auditoria, avisos e API. Todos os dados
são fictícios.
"""

import datetime
import json
from unittest.mock import patch

from pareceres.estado import FaseProcesso
from pareceres.models import Admissibilidade
from pareceres.services import service_auditoria
from pareceres.services.service_admissibilidade import gerar_texto_prescricao_decadencia
from pareceres.tests.test_marco_suspensao_pontos import MarcoBase
from pareceres.validacao import validar_dados_extraidos

D = datetime.date
CONCLUSAO = D(2022, 6, 1)


class DecadenciaBase(MarcoBase):
    def _proc(self, dias=None, **kw):
        campos = {"data_infracao": D(2022, 1, 1), "data_conclusao_multa": CONCLUSAO}
        if dias is not None:
            campos["data_np"] = CONCLUSAO + datetime.timedelta(days=dias)
        return self._processo(**{**campos, **kw})

    def _texto_34(self, adm):
        return adm.fundamentacoes["texto_prescricao_decadencia"].split("**3.4 Decadência**")[1].strip()


class CalculoETextoTest(DecadenciaBase):
    def test_sem_defesa_previa_passa_de_180(self):
        adm = self._calcular(self._proc(200, tem_defesa_previa=False))
        self.assertTrue(adm.has_decadencia)
        self.assertEqual(self._texto_34(adm), (
            "A decadência configurou-se no presente caso. Entre a conclusão do processo administrativo "
            "da multa que deu causa à penalidade, em 01/06/2022, e a notificação da penalidade, em "
            "18/12/2022, transcorreram 200 dias, acima do prazo de 180 dias, sem defesa prévia "
            "(CTB, art. 282, § 6º, II, e § 7º)."
        ))
        self.assertIn("Conclusão do processo da multa", adm.tabela_datas_sensiveis)

    def test_com_defesa_previa_o_prazo_e_360(self):
        adm = self._calcular(self._proc(200, tem_defesa_previa=True, tipo_penalidade="cassacao"))
        self.assertFalse(adm.has_decadencia)
        self.assertIn("dentro do prazo de 360 dias, com defesa prévia", self._texto_34(adm))

    def test_dado_faltando_nao_aponta_decadencia_nem_mostra_conta(self):
        for kw in ({"dias": 200}, {"dias": 900, "data_conclusao_multa": None, "tem_defesa_previa": False}):
            with self.subTest(kw):
                adm = self._calcular(self._proc(**kw))
                self.assertFalse(adm.has_decadencia)
                self.assertIn("Prazo não verificado", self.prompt)
                self.assertNotIn("transcorreram", self._texto_34(adm))

    def test_julgador_diverge_do_calculo_e_o_texto_nao_mostra_a_conta(self):
        processo = self._proc(200, tem_defesa_previa=False, julgador_decadencia=False)
        self._calcular(processo)
        adm = Admissibilidade.objects.get(processo=processo)
        texto = gerar_texto_prescricao_decadencia(processo, adm, usar_flags_julgador=True)
        self.assertIn("A decadência não se configurou", texto)
        self.assertNotIn("200 dias", texto)

    def test_auditoria_le_o_texto_novo(self):
        for dias, defesa in ((200, False), (200, True), (200, None), (100, None), (400, None)):
            adm = self._calcular(self._proc(dias, tem_defesa_previa=defesa))
            texto = adm.fundamentacoes["texto_prescricao_decadencia"] + "\n\n**MATERIALIDADE**\n\nTexto."
            for julgador in (True, False):
                with self.subTest(dias=dias, defesa=defesa, julgador=julgador):
                    adm.julgador_decadencia = julgador
                    self.assertEqual(
                        service_auditoria._check_item_6_decadencia(adm, texto.upper())[0],
                        julgador == adm.has_decadencia)

    def test_infracao_anterior_a_22_10_2021_nao_muda(self):
        for infracao in (D(2021, 4, 11), D(2021, 10, 21)):
            with self.subTest(infracao):
                adm = self._calcular(self._proc(900, data_infracao=infracao, tem_defesa_previa=False))
                self.assertFalse(adm.has_decadencia)
                self.assertNotIn("transcorreram", self._texto_34(adm))


class MultaTest(DecadenciaBase):
    INFRACAO = D(2022, 1, 1)

    def _multa(self, dias, **kw):
        return self._processo(**{
            "tipo_penalidade": "multa", "data_infracao": self.INFRACAO, "data_na": D(2022, 1, 20),
            "data_np": None if dias is None else self.INFRACAO + datetime.timedelta(days=dias), **kw})

    def test_a_defesa_previa_decide_o_mesmo_caso(self):
        sem = self._calcular(self._multa(262, tem_defesa_previa=False))
        self.assertTrue(sem.has_decadencia)
        self.assertEqual(self._texto_34(sem), (
            "A decadência configurou-se no presente caso. Entre a infração, em 01/01/2022, e a "
            "notificação da penalidade, em 20/09/2022, transcorreram 262 dias, acima do prazo de "
            "180 dias, sem defesa prévia (CTB, art. 282, § 6º, I, e § 7º)."
        ))
        com = self._calcular(self._multa(262, tem_defesa_previa=True))
        self.assertFalse(com.has_decadencia)
        self.assertIn("dentro do prazo de 360 dias, com defesa prévia", self._texto_34(com))

    def test_sem_resposta_ou_sem_notificacao_nao_aponta_e_avisa(self):
        for dias, defesa in ((262, None), (None, False)):
            with self.subTest(dias=dias, defesa=defesa):
                processo = self._multa(dias, tem_defesa_previa=defesa)
                avisos = [e for e in validar_dados_extraidos(processo) if e.campo == "tem_defesa_previa"]
                self.assertEqual([a.bloqueante for a in avisos], [False])
                adm = self._calcular(processo)
                self.assertFalse(adm.has_decadencia)
                self.assertIn("Prazo não verificado", adm.fundamentacoes["decadencia"])
                self.assertNotIn("transcorreram", self._texto_34(adm))

    def test_sem_flagrante_conta_do_conhecimento(self):
        adm = self._calcular(self._multa(
            200, tem_defesa_previa=False, tem_flagrante=False,
            data_conhecimento_infracao=D(2022, 1, 31)))
        self.assertFalse(adm.has_decadencia)
        self.assertIn("conhecimento da infração pelo órgão de trânsito, em 31/01/2022", self._texto_34(adm))
        self.assertIn("§ 6º-A", self._texto_34(adm))

    def test_desde_12_04_2021_vale_a_mesma_regra_e_antes_nao_se_aplica(self):
        for infracao, defesa, esperado in (
            (D(2021, 4, 12), False, True), (D(2021, 4, 12), True, False), (D(2021, 10, 21), False, True),
            (D(2021, 4, 11), False, False),
        ):
            with self.subTest(infracao=infracao, defesa=defesa):
                adm = self._calcular(self._multa(
                    None, data_infracao=infracao, tem_defesa_previa=defesa,
                    data_np=infracao + datetime.timedelta(days=200)))
                self.assertEqual(adm.has_decadencia, esperado)
                self.assertEqual("na redação da Lei 14.071/2020" in self._texto_34(adm), infracao.day != 11)

    def test_antes_de_12_04_2021_nao_pede_a_defesa_previa(self):
        processo = self._multa(None, data_infracao=D(2021, 4, 11), data_np=D(2021, 12, 1))
        self.assertNotIn("tem_defesa_previa", [e.campo for e in validar_dados_extraidos(processo)])


class AvisoEApiTest(DecadenciaBase):
    def _avisos(self, processo):
        return [e for e in validar_dados_extraidos(processo) if e.campo == "data_conclusao_multa"]

    def test_avisa_sem_bloquear_quando_falta_dado(self):
        avisos = self._avisos(self._proc(200))
        self.assertEqual(len(avisos), 1)
        self.assertFalse(avisos[0].bloqueante)
        self.assertIn("defesa prévia", avisos[0].mensagem)

    def test_sem_aviso_quando_ha_resposta_ou_nao_se_aplica(self):
        for processo in (
            self._proc(200, tem_defesa_previa=True), self._proc(100),
            self._proc(tipo_penalidade="multa"), self._proc(data_infracao=D(2021, 10, 21)),
        ):
            self.assertEqual(self._avisos(processo), [])

    def test_infracao_especifica_com_a_multa_informada_nao_pede_o_marco_dos_pontos(self):
        campos = [e.campo for e in validar_dados_extraidos(self._proc(100))]
        self.assertNotIn("data_totalizacao_pontos", campos)

    def test_api_grava_devolve_e_limpa(self):
        processo = self._processo(fase=FaseProcesso.DOCUMENTOS_EXTRAIDOS)
        url = f"/api/processo/{processo.pk}/"

        def enviar(**campos):
            with patch("pareceres.tasks.calcular_admissibilidade_task.delay") as delay:
                delay.return_value.id = "task-ficticia"
                self.client.post(
                    f"{url}confirmar-dados/", content_type="application/json",
                    data=json.dumps({"tipo_penalidade": "suspensao", **campos}))
            type(processo).objects.filter(pk=processo.pk).update(fase=FaseProcesso.DOCUMENTOS_EXTRAIDOS)
            adm = Admissibilidade.objects.get(processo=processo)
            lido = self.client.get(f"{url}dados-extraidos/").json()
            return (adm.data_conclusao_multa, adm.tem_defesa_previa,
                    lido["data_conclusao_multa"], lido["tem_defesa_previa"])

        gravado = (CONCLUSAO, False, "01/06/2022", "nao")
        self.assertEqual(enviar(data_conclusao_multa="2022-06-01", tem_defesa_previa="nao"), gravado)
        self.assertEqual(enviar(), gravado)  # ausente preserva
        self.assertEqual(enviar(data_conclusao_multa="", tem_defesa_previa="sim"), (None, True, "", "sim"))
        self.assertEqual(enviar(tem_defesa_previa=""), (None, None, "", ""))
