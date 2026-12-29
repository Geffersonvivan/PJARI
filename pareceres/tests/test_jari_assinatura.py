"""A cidade da assinatura vem do perfil do julgador, não do roteiro da IA."""
import datetime
import importlib
import json
from unittest.mock import patch

from django.apps import apps
from django.contrib.auth.models import User
from django.test import TestCase

from core.models import UserProfile
from core.services.jari import JariInvalida, normalizar
from pareceres.estado import FaseProcesso
from pareceres.models import Admissibilidade, Processo
from pareceres.prompts.phase_5 import SYSTEM_INSTRUCTION_TEMPLATE
from pareceres.services import service_parecer

D = datetime.date
CHAPECO = "JARI REGIONAL DE CHAPECÓ"


class JariBase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("julgador_jari", password="x")
        self.client.force_login(self.user)

    def _jari(self, valor=None):
        perfil = UserProfile.objects.filter(user=self.user)
        if valor is not None:
            perfil.update(jari=valor)
        return perfil.get().jari


class NomeDaJariTest(TestCase):
    def test_normaliza(self):
        self.assertEqual(normalizar("  Jari  Municipal\n de São José/SC – 2ª (Centro) "),
                         "JARI MUNICIPAL DE SÃO JOSÉ/SC – 2ª (CENTRO)")

    def test_recusa(self):
        for nome in ("", "   ", None, "x" * 121, "<b>JARI</b>", "**JARI**", "{relator_name}", "123", "JARI_X"):
            with self.subTest(nome=nome), self.assertRaises(JariInvalida):
                normalizar(nome)


class ContasTest(JariBase):
    def test_conta_existente_fica_com_chapeco_e_nova_fica_vazia(self):
        self.assertEqual(self._jari(), "")
        outro = User.objects.create_user("outro_jari", password="x")
        UserProfile.objects.filter(user=outro).update(jari="JARI MUNICIPAL FICTICIA")
        migracao = importlib.import_module("core.migrations.0011_userprofile_jari")
        migracao._preencher_contas_existentes(apps, None)
        self.assertEqual(self._jari(), CHAPECO)
        self.assertEqual(UserProfile.objects.get(user=outro).jari, "JARI MUNICIPAL FICTICIA")


class MinhaJariTest(JariBase):
    def test_troca_pelo_menu(self):
        self._jari(CHAPECO)
        self.assertContains(self.client.get("/minha-jari/"), CHAPECO)
        r = self.client.post("/minha-jari/", {"jari": "Jari Municipal Fictícia"}, follow=True)
        self.assertContains(r, "JARI salva.")
        self.assertEqual(self._jari(), "JARI MUNICIPAL FICTÍCIA")

    def test_nome_invalido_nao_grava(self):
        self._jari(CHAPECO)
        r = self.client.post("/minha-jari/", {"jari": "<b>x</b>"})
        self.assertEqual(r.status_code, 400)
        self.assertContains(r, "Use só letras", status_code=400)
        self.assertEqual(self._jari(), CHAPECO)

    def test_exige_login(self):
        self.client.logout()
        self.assertEqual(self.client.get("/minha-jari/").status_code, 302)


class Passo2Test(JariBase):
    def setUp(self):
        super().setUp()
        self.processo = Processo.objects.create(
            user=self.user, pa="1/2024", recorrente="FULANO FICTICIO",
            fase=FaseProcesso.DOCUMENTOS_EXTRAIDOS, data_sessao=D(2025, 6, 15),
            data_protocolo=D(2024, 7, 5), prazo_final=D(2024, 7, 10), paginas_defesa="1-2")

    def _confirmar(self, **body):
        with patch("pareceres.tasks.calcular_admissibilidade_task.delay") as delay:
            delay.return_value.id = "t"
            return self.client.post(
                f"/api/processo/{self.processo.pk}/confirmar-dados/",
                json.dumps({"data_infracao": "2023-01-10", **body}), content_type="application/json")

    def test_conta_nova_ve_o_campo_e_conta_com_jari_nao(self):
        url = f"/processo/{self.processo.pk}/"
        self.assertContains(self.client.get(url), 'id="field-jari"')
        self._jari(CHAPECO)
        self.assertNotContains(self.client.get(url), 'id="field-jari"')

    def test_sem_jari_nao_avanca_nem_forcando(self):
        r = self._confirmar(force=True, pa="9/2024")
        self.assertEqual(r.status_code, 422)
        self.assertEqual(r.json()["validation_errors"][0]["campo"], "jari")
        self.assertFalse(r.json()["pode_forcar"])
        self.processo.refresh_from_db()
        self.assertEqual((self.processo.fase, self.processo.pa),
                         (FaseProcesso.DOCUMENTOS_EXTRAIDOS, "1/2024"))

    def test_jari_informada_avanca_e_fica_no_perfil(self):
        self.assertEqual(self._confirmar(force=True, jari="Jari Municipal Fictícia").status_code, 200)
        self.assertEqual(self._jari(), "JARI MUNICIPAL FICTÍCIA")

    def test_passo_2_nao_troca_jari_ja_informada(self):
        self._jari(CHAPECO)
        self.assertEqual(self._confirmar(force=True, jari="OUTRA JARI").status_code, 200)
        self.assertEqual(self._jari(), CHAPECO)


class AssinaturaTest(JariBase):
    def _roteiro(self):
        processo = Processo.objects.create(
            user=self.user, recorrente="FULANO FICTICIO", fase=FaseProcesso.PARECER,
            data_sessao=D(2025, 6, 15))
        Admissibilidade.objects.create(
            processo=processo, data_infracao=D(2018, 3, 1), is_tempestivo=True,
            julgador_prescricao_punitiva=True)
        with patch("pareceres.integrations.anthropic.AnthropicClient") as a:
            a.return_value.generate_text.return_value = "**PARECER JARI**\n" + "texto fictício " * 30
            self.assertTrue(service_parecer.execute(processo).ok)
            return a.return_value.generate_text.call_args.kwargs["system_prompt"]

    def test_roteiro_nao_tem_cidade_fixa(self):
        self.assertNotIn("CHAPEC", SYSTEM_INSTRUCTION_TEMPLATE.upper())

    def test_assina_com_a_jari_do_perfil(self):
        for jari in (CHAPECO, "JARI MUNICIPAL FICTÍCIA"):
            with self.subTest(jari=jari):
                self._jari(jari)
                self.assertIn(f"\nRelator – {jari}\n</div>", self._roteiro())

    def test_sem_jari_nao_inventa_cidade(self):
        self.assertIn("\nRelator – JARI\n</div>", self._roteiro())
