"""Painéis de estatísticas: tempo poupado estimado e tempo médio de geração."""
from django.contrib.auth import get_user_model
from django.test import TestCase

from pareceres.views_stats import _fmt_tempo_poupado

User = get_user_model()


class FmtTempoPoupadoTest(TestCase):
    def test_formata_sem_zerar(self):
        self.assertEqual(_fmt_tempo_poupado(0), "0 min")
        self.assertEqual(_fmt_tempo_poupado(1), "40 min")   # antes virava "0h"
        self.assertEqual(_fmt_tempo_poupado(2), "1h 20min")  # antes virava "1h"
        self.assertEqual(_fmt_tempo_poupado(3), "2h")        # 120 min exatos


class PainelGlobalTest(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            "statadmin", password="x", is_superuser=True, is_staff=True
        )

    def test_renderiza_com_estimado_e_tempo_de_geracao(self):
        self.client.force_login(self.admin)
        r = self.client.get("/estatisticas/global/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("tempo_poupado_fmt", r.context)
        self.assertIn("tempo_medio_geracao", r.context)
        self.assertContains(r, "Tempo poupado (estimado)")
        self.assertContains(r, "Tempo médio de geração")

    def test_nao_superuser_sem_acesso(self):
        comum = User.objects.create_user("comum", password="x")
        self.client.force_login(comum)
        r = self.client.get("/estatisticas/global/")
        self.assertEqual(r.status_code, 403)


class PainelUsuarioTest(TestCase):
    def test_tempo_poupado_estimado_na_tela_do_usuario(self):
        user = User.objects.create_user("usuario", password="x")
        self.client.force_login(user)
        r = self.client.get("/estatisticas/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Tempo poupado (estimado)")
