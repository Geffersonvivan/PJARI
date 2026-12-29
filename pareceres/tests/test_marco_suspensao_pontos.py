"""
Marco inicial da prescrição punitiva na suspensão por pontos.

A contagem parte do dia seguinte ao encerramento da instância administrativa da multa
que fez o condutor atingir ou ultrapassar o limite de pontos. Todos os dados são fictícios.
"""

import datetime
import json
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from core.models import UserProfile
from pareceres.estado import FaseProcesso
from pareceres.math import JariMath
from pareceres.models import Admissibilidade, AuditLog, Documento, Processo
from pareceres.services.service_admissibilidade import execute, gerar_texto_prescricao_decadencia
from pareceres.validacao import validar_dados_extraidos

D = datetime.date

INFRACAO = D(2018, 3, 1)
ENCERRAMENTO = D(2021, 5, 10)
MARCO = D(2021, 5, 11)
SESSAO = D(2025, 6, 15)  # mais de 5 anos + 256 dias da infração, menos de 5 anos do marco


class MarcoBase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="julgador_marco", password="test123")
        UserProfile.objects.filter(user=self.user).update(jari="JARI REGIONAL FICTICIA")
        self.client.login(username="julgador_marco", password="test123")

    def _processo(self, fase=FaseProcesso.ADMISSIBILIDADE, sessao=SESSAO, **datas):
        processo = Processo.objects.create(
            user=self.user, pa="PA-FICTICIO", recorrente="FULANO FICTICIO", fase=fase,
            data_sessao=sessao, data_protocolo=D(2024, 7, 5), prazo_final=D(2024, 7, 10),
            paginas_defesa="1-2",
        )
        campos = {"data_infracao": INFRACAO, "tipo_penalidade": "suspensao", **datas}
        Admissibilidade.objects.create(processo=processo, **campos)
        return processo

    def _calcular(self, processo):
        with patch("pareceres.integrations.anthropic.AnthropicClient") as cliente:
            cliente.return_value.generate_text.return_value = "Texto fictício."
            resultado = execute(processo)
        self.assertTrue(resultado.ok, resultado.erro)
        self.prompt = cliente.return_value.generate_text.call_args.args[1]
        adm = Admissibilidade.objects.get(processo=processo)
        texto = adm.fundamentacoes["texto_prescricao_decadencia"]
        self.texto_31 = texto.split("**3.2")[0]
        return adm


class ContagemPunitivaTest(TestCase):
    def _contagem(self, atos=(), tipo="suspensao", encerramento=ENCERRAMENTO, sessao=SESSAO):
        return JariMath.contagem_punitiva(
            INFRACAO, sessao, atos=atos, tipo_penalidade=tipo, data_totalizacao_pontos=encerramento,
        )

    def test_comeca_no_dia_seguinte_ao_encerramento(self):
        c = self._contagem()
        self.assertTrue(c.por_pontos)
        self.assertEqual((c.inicio, c.ultimo_marco), (MARCO, MARCO))

    def test_sem_a_data_comeca_na_infracao(self):
        c = self._contagem(encerramento=None)
        self.assertFalse(c.por_pontos)
        self.assertEqual(c.inicio, INFRACAO)

    def test_outras_penalidades_ignoram_a_data(self):
        for tipo in ("multa", "advertencia", "cassacao", "", None):
            with self.subTest(tipo=tipo):
                self.assertEqual(self._contagem(tipo=tipo).inicio, INFRACAO)

    def test_ato_anterior_ou_igual_ao_marco_nao_interrompe(self):
        c = self._contagem(atos=[D(2019, 1, 1), ENCERRAMENTO, MARCO, None])
        self.assertEqual(c.atos_interruptivos, [])
        self.assertEqual(c.ultimo_marco, MARCO)

    def test_ato_posterior_ao_marco_interrompe(self):
        c = self._contagem(atos=[D(2019, 1, 1), D(2022, 2, 2)])
        self.assertEqual(c.atos_interruptivos, [D(2022, 2, 2)])
        self.assertEqual(c.ultimo_marco, D(2022, 2, 2))

    def test_ato_na_sessao_ou_depois_nao_interrompe(self):
        self.assertEqual(self._contagem(atos=[SESSAO, D(2026, 1, 1)]).atos_interruptivos, [])

    def test_desconto_covid_segue_o_ultimo_marco(self):
        self.assertEqual(self._contagem().desconto_covid_dias, 0)
        self.assertEqual(self._contagem(encerramento=None).desconto_covid_dias, 256)
        # Encerramento em 29/11/2020: marco em 30/11/2020, último dia da suspensão.
        self.assertEqual(self._contagem(encerramento=D(2020, 11, 29)).desconto_covid_dias, 1)


class CalculoETextoTest(MarcoBase):
    def test_com_a_data_nao_aponta_prescricao_antes_da_hora(self):
        adm = self._calcular(self._processo(data_totalizacao_pontos=ENCERRAMENTO))
        self.assertFalse(adm.has_prescricao_punitiva)
        self.assertIn("não se configurou", self.texto_31)
        self.assertIn("não ultrapassou o prazo de cinco anos (Lei 9.873/1999, art. 1º).", self.texto_31)
        self.assertIn("11/05/2021", self.texto_31)
        self.assertIn("dia seguinte ao encerramento da instância administrativa da multa", self.texto_31)
        self.assertNotIn("01/03/2018", self.texto_31)
        self.assertNotIn("COVID", self.texto_31)
        self.assertIn("Marco inicial = 11/05/2021", adm.fundamentacoes["punitiva"])
        self.assertIn("10/05/2021", adm.tabela_datas_sensiveis)
        self.assertIn("Marco inicial da prescrição punitiva: 2021-05-11", self.prompt)

    def test_com_a_data_prescreve_so_depois_de_cinco_anos_do_marco(self):
        no_dia = self._calcular(self._processo(
            sessao=D(2026, 5, 11), data_totalizacao_pontos=ENCERRAMENTO))
        self.assertFalse(no_dia.has_prescricao_punitiva)
        depois = self._calcular(self._processo(
            sessao=D(2026, 5, 12), data_totalizacao_pontos=ENCERRAMENTO))
        self.assertTrue(depois.has_prescricao_punitiva)
        self.assertIn("ocorreu entre o marco inicial em 11/05/2021", self.texto_31)

    def test_sem_a_data_conta_da_infracao(self):
        adm = self._calcular(self._processo())
        self.assertTrue(adm.has_prescricao_punitiva)
        self.assertIn("a data da infração em 01/03/2018", self.texto_31)
        self.assertNotIn("limite de pontos", self.texto_31 + adm.tabela_datas_sensiveis + self.prompt)

    def test_ato_anterior_ao_marco_nao_antecipa_o_inicio(self):
        # Contada do ato de 2019, a pretensão estaria prescrita na sessão.
        adm = self._calcular(self._processo(
            data_totalizacao_pontos=ENCERRAMENTO, data_na=D(2019, 1, 10)))
        self.assertFalse(adm.has_prescricao_punitiva)
        self.assertNotIn("ato interruptivo", self.texto_31)
        self.assertNotIn("10/01/2019", self.texto_31 + adm.fundamentacoes["punitiva"])

    def test_ato_posterior_ao_marco_reinicia_a_contagem(self):
        adm = self._calcular(self._processo(
            sessao=D(2026, 9, 1), data_totalizacao_pontos=ENCERRAMENTO, data_instauracao=D(2022, 2, 2)))
        self.assertFalse(adm.has_prescricao_punitiva)
        self.assertIn("marco inicial em 11/05/2021", self.texto_31)
        self.assertIn("último ato interruptivo na data de 02/02/2022", self.texto_31)

    def test_multa_comum_inalterada(self):
        sem = self._calcular(self._processo(tipo_penalidade="multa"))
        texto_sem = self.texto_31
        com = self._calcular(self._processo(tipo_penalidade="multa", data_totalizacao_pontos=ENCERRAMENTO))
        self.assertEqual(sem.has_prescricao_punitiva, com.has_prescricao_punitiva)
        self.assertEqual(sem.fundamentacoes, com.fundamentacoes)
        self.assertEqual(texto_sem.split("\n\n")[1], (
            "A prescrição punitiva quinquenal da Lei 9.873/99 ocorreu entre a data da infração em "
            "01/03/2018 e a presente sessão de julgamento em 15/06/2025. O prazo de cinco anos foi "
            "ultrapassado. Configura-se a prescrição punitiva pela superação do prazo legal estabelecido "
            "(Lei 9.873/1999, art. 1º). "
            "O prazo prescricional foi acrescido de 256 dias em razão da suspensão de prazos pela "
            "Resolução CONTRAN 782/2020 (COVID-19)."
        ))

    def test_texto_com_a_decisao_do_julgador_mantem_o_marco(self):
        processo = self._processo(data_totalizacao_pontos=ENCERRAMENTO, julgador_prescricao_punitiva=True)
        texto = gerar_texto_prescricao_decadencia(
            processo, processo.admissibilidade, usar_flags_julgador=True)
        self.assertIn("ocorreu entre o marco inicial em 11/05/2021", texto)

    def test_marco_nao_muda_a_decadencia(self):
        sem = self._calcular(self._processo())
        com = self._calcular(self._processo(data_totalizacao_pontos=ENCERRAMENTO))
        self.assertEqual(sem.has_decadencia, com.has_decadencia)
        self.assertEqual(sem.fundamentacoes["decadencia"], com.fundamentacoes["decadencia"])


class AvisoMarcoTest(MarcoBase):
    def _avisos(self, **datas):
        return [e for e in validar_dados_extraidos(self._processo(**datas))
                if e.campo == "data_totalizacao_pontos"]

    def test_suspensao_sem_a_data_avisa_sem_bloquear(self):
        avisos = self._avisos()
        self.assertEqual(len(avisos), 1)
        self.assertFalse(avisos[0].bloqueante)
        self.assertIn("a partir da data da infração", avisos[0].mensagem)

    def test_sem_aviso_com_a_data_ou_em_outra_penalidade(self):
        self.assertEqual(self._avisos(data_totalizacao_pontos=ENCERRAMENTO), [])
        self.assertEqual(self._avisos(tipo_penalidade="multa"), [])

    def test_data_fora_do_intervalo_avisa(self):
        for data in (D(2017, 1, 1), SESSAO, D(2030, 1, 1)):
            with self.subTest(data=data):
                avisos = self._avisos(data_totalizacao_pontos=data)
                self.assertEqual(len(avisos), 1)
                self.assertFalse(avisos[0].bloqueante)


class ApiMarcoTest(MarcoBase):
    def setUp(self):
        super().setUp()
        self.processo = self._processo(fase=FaseProcesso.DOCUMENTOS_EXTRAIDOS)

    def _confirmar(self, **extra):
        with patch("pareceres.tasks.calcular_admissibilidade_task.delay") as delay:
            delay.return_value.id = "task-ficticia"
            resp = self.client.post(
                f"/api/processo/{self.processo.pk}/confirmar-dados/",
                data=json.dumps({"data_infracao": "2018-03-01", "tipo_penalidade": "suspensao", **extra}),
                content_type="application/json",
            )
        self.processo.refresh_from_db()
        return resp

    def _salva(self):
        return Admissibilidade.objects.get(processo=self.processo).data_totalizacao_pontos

    def _lida(self):
        return self.client.get(
            f"/api/processo/{self.processo.pk}/dados-extraidos/").json()["data_totalizacao_pontos"]

    def test_grava_e_devolve(self):
        self.assertEqual(self._lida(), "")
        resp = self._confirmar(data_totalizacao_pontos="2021-05-10")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(self._salva(), ENCERRAMENTO)
        self.assertEqual(self._lida(), "10/05/2021")

    def test_vazio_limpa_e_ausente_preserva(self):
        Admissibilidade.objects.filter(processo=self.processo).update(data_totalizacao_pontos=ENCERRAMENTO)
        self.assertEqual(self._confirmar(data_sessao="").status_code, 200)
        self.assertEqual(self._salva(), ENCERRAMENTO)

        Processo.objects.filter(pk=self.processo.pk).update(fase=FaseProcesso.DOCUMENTOS_EXTRAIDOS)
        resp = self._confirmar(data_totalizacao_pontos="")
        self.assertEqual(resp.status_code, 422)
        self.assertIsNone(self._salva())

    def test_sem_a_data_avisa_e_permite_avancar(self):
        resp = self._confirmar(data_totalizacao_pontos="")
        self.assertEqual(resp.status_code, 422)
        self.assertTrue(resp.json()["pode_forcar"])
        self.assertEqual(self.processo.fase, FaseProcesso.DOCUMENTOS_EXTRAIDOS)

        resp = self._confirmar(data_totalizacao_pontos="", force_validacao=True)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(self.processo.fase, FaseProcesso.ADMISSIBILIDADE)

    @override_settings(AUDIT_ASYNC=False)
    def test_passar_pelo_aviso_nao_esconde_divergencia_com_o_pdf(self):
        Documento.objects.create(
            processo=self.processo, tipo="consolidado", extracao_json={"data_infracao": "02/03/2018"})
        resp = self._confirmar(force_validacao=True)
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(self.processo.fase, FaseProcesso.DOCUMENTOS_EXTRAIDOS)
        registros = AuditLog.objects.filter(processo=self.processo, fase="force_advance_dados")
        self.assertEqual(registros.count(), 0)

        self.assertEqual(self._confirmar(force=True).status_code, 200)
        self.assertEqual(registros.count(), 1)
