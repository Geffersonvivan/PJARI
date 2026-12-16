from django.contrib.auth.models import User
from django.test import TestCase

from core.models import Indicacao
from core.services.indicacao import converter_indicacao, obter_convite
from core.services.missoes import calcular_missoes
from pareceres.models import Documento, Processo


def _feitas(user):
    return {m["chave"] for m in calcular_missoes(user)["missoes"] if m["feita"]}


class MissoesTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="adv", password="x")

    def test_usuario_novo_sem_missoes(self):
        m = calcular_missoes(self.user)
        self.assertEqual(m["feitas"], 0)
        self.assertEqual(m["total"], 5)

    def test_missoes_refletem_os_dados(self):
        p1 = Processo.objects.create(user=self.user)
        self.assertEqual(_feitas(self.user), set())
        Documento.objects.create(processo=p1, tipo="autuacao", arquivo="uploads/a.pdf")
        self.assertEqual(_feitas(self.user), {"pdf"})
        p1.resultado_final = "DEFERIDO"
        p1.save()
        self.assertEqual(_feitas(self.user), {"pdf", "finalizar"})
        self.assertNotIn("resolver", _feitas(self.user))  # 1 resolvido ainda não basta
        Processo.objects.create(user=self.user)  # em andamento não conta
        self.assertNotIn("resolver", _feitas(self.user))
        Processo.objects.create(user=self.user, resultado_final="INDEFERIDO")
        self.assertIn("resolver", _feitas(self.user))
        obter_convite(self.user)
        self.assertIn("convidar", _feitas(self.user))
        self.assertNotIn("convertida", _feitas(self.user))
        outro = User.objects.create_user(username="novo", password="x")
        converter_indicacao(obter_convite(self.user), outro)
        self.assertIn("convertida", _feitas(self.user))
        self.assertTrue(Indicacao.objects.filter(indicador=self.user, status="convertido").exists())


class HomeOnboardingTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="adv", password="x")
        self.user.profile.guia_visto = True  # evita o auto-abrir do guia nas telas de home
        self.user.profile.save(update_fields=["guia_visto"])
        self.client.login(username="adv", password="x")

    def test_checklist_aparece_durante_o_trial_e_convive_com_painel(self):
        r = self.client.get("/app/")
        self.assertContains(r, 'id="missoes"')
        self.assertContains(r, "primeiro processo")  # boas-vindas do painel continua

    def test_checklist_com_link_so_apos_2_resolvidos(self):
        r = self.client.get("/app/")
        self.assertNotContains(r, 'id="ref-link"')
        for _ in range(3):
            Processo.objects.create(user=self.user)  # criados não destravam
        self.assertNotContains(self.client.get("/app/"), 'id="ref-link"')
        for _ in range(2):
            Processo.objects.create(user=self.user, resultado_final="DEFERIDO")
        r = self.client.get("/app/")
        self.assertContains(r, 'id="ref-link"')
        self.assertContains(r, "/convite/")

    def test_missoes_sao_etiqueta_lateral_sem_teto(self):
        r = self.client.get("/app/")
        self.assertContains(r, 'class="ms-widget"')
        self.assertContains(r, 'id="ms-pill"')  # etiqueta que recolhe/expande
        self.assertContains(r, "pjari.missoes.v2")  # estado (aberto/recolhido) no localStorage
        self.assertNotContains(r, "ms-card")
        for _ in range(2):
            Processo.objects.create(user=self.user, resultado_final="DEFERIDO")
        r = self.client.get("/app/")
        self.assertContains(r, "Sem limite de indicações")
        self.assertNotContains(r, "de 10")

    def test_checklist_some_para_assinante(self):
        self.user.profile.is_pro = True
        self.user.profile.save()
        self.assertNotContains(self.client.get("/app/"), 'id="missoes"')

    def test_tour_so_com_has_seen_tour_false(self):
        self.assertTrue(self.client.get("/app/").context["mostrar_tour"])
        self.assertContains(self.client.get("/app/"), "Pastas por mês")
        r = self.client.post("/api/onboarding/dismiss/")
        self.assertEqual(r.status_code, 200)
        r = self.client.get("/app/")
        self.assertFalse(r.context["mostrar_tour"])
        self.assertNotContains(r, "Pastas por mês")
