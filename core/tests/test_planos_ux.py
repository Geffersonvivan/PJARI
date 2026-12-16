"""/planos: estado do assinante, bloco de upsell no trial e área de indicação."""
from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from core.models import Subscription
from pareceres.models import Processo


class PlanosUxTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="adv", password="x")
        self.client.login(username="adv", password="x")

    def _pro(self, plano="pro"):
        self.user.profile.is_pro = True
        self.user.profile.save()
        agora = timezone.now()
        Subscription.objects.create(
            user=self.user, plano=plano, creditos_base=80,
            data_inicio=agora, data_expiracao=agora + timedelta(days=30), is_active=True,
        )

    def _processos(self, n, res="DEFERIDO"):
        for _ in range(n):
            Processo.objects.create(user=self.user, recorrente="R", resultado_final=res)

    def test_pro_nao_ve_ctas_de_venda(self):
        self._pro("pro")
        r = self.client.get("/planos/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Seu plano atual")
        self.assertContains(r, "Você é assinante")
        self.assertNotContains(r, "Assinar agora")
        self.assertNotContains(r, "Testar grátis")
        self.assertNotContains(r, "/checkout/?plan=")

    def test_trial_ve_ctas_e_upsell(self):
        r = self.client.get("/planos/")
        self.assertContains(r, "Você está no período de teste")
        self.assertContains(r, "Assinar agora")
        self.assertNotContains(r, "Seu plano atual")

    def test_indicacao_so_com_dois_resolvidos(self):
        self._processos(3, res="")  # criados mas não resolvidos
        self._processos(1)
        self.assertNotContains(self.client.get("/planos/"), 'id="ref-link"')
        self._processos(1)
        r = self.client.get("/planos/")
        self.assertContains(r, 'id="ref-link"')
        self.assertContains(r, "/convite/")

    def test_indicacao_tambem_para_assinante(self):
        self._pro("basic")
        self._processos(2)
        r = self.client.get("/planos/")
        self.assertContains(r, 'id="ref-link"')
        self.assertContains(r, "Seu plano atual")

    def test_visitante_sem_login_ve_planos(self):
        self.client.logout()
        r = self.client.get("/planos/")
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, 'id="ref-link"')
