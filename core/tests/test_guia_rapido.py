"""Guia rápido (onboarding): abre sozinho no 1º acesso, aviso na home,
conclusão e CTA condicional de processo real."""
from django.contrib.auth.models import User
from django.test import TestCase

from pareceres.models import Processo


class GuiaRapidoTest(TestCase):
    def _login(self, **flags):
        u = User.objects.create_user(username="g", password="x")
        for campo, valor in flags.items():
            setattr(u.profile, campo, valor)
        u.profile.save()
        self.client.force_login(u)
        return u

    def test_auto_abre_no_primeiro_acesso_sem_processo(self):
        self._login(guia_visto=False)
        r = self.client.get("/app/")
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r.headers["Location"], "/simulacao/")

    def test_nao_reabre_depois_de_visto(self):
        self._login(guia_visto=True)
        self.assertEqual(self.client.get("/app/").status_code, 200)

    def test_nao_abre_para_quem_ja_tem_processo(self):
        u = self._login(guia_visto=False)
        Processo.objects.create(user=u)
        self.assertEqual(self.client.get("/app/").status_code, 200)

    def test_aviso_aparece_e_pode_ser_ocultado(self):
        self._login(guia_visto=True)
        self.assertContains(self.client.get("/app/"), "Tenha mais sucesso")
        self.client.post("/guia/ocultar-aviso/")
        self.assertNotContains(self.client.get("/app/"), "Tenha mais sucesso")

    def test_concluir_esconde_o_aviso(self):
        self._login(guia_visto=True)
        self.client.post("/guia/concluir/")
        self.assertNotContains(self.client.get("/app/"), "Tenha mais sucesso")

    def test_simulacao_sem_cta_real_para_quem_tem_processo(self):
        u = self._login(guia_visto=True)
        Processo.objects.create(user=u)
        self.assertNotContains(
            self.client.get("/simulacao/"), "Agora com o seu processo real"
        )

    def test_simulacao_com_cta_real_para_quem_nao_tem_processo(self):
        self._login(guia_visto=True)
        self.assertContains(
            self.client.get("/simulacao/"), "Agora com o seu processo real"
        )
