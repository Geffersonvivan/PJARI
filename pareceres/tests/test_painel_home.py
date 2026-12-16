"""Painel do advogado na home: números do usuário e contador anônimo de comunidade."""

from django.contrib.auth.models import User
from django.test import TestCase

from pareceres.models import Processo


class PainelHomeTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="adv", password="x")
        self.outro = User.objects.create_user(username="outro-secreto", password="x")
        self.client.login(username="adv", password="x")

    def _proc(self, user, res=""):
        return Processo.objects.create(user=user, recorrente="R", resultado_final=res)

    def test_primeiro_acesso_sem_faixa_e_com_boas_vindas(self):
        r = self.client.get("/app/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context["painel_resolvidos"], 0)
        self.assertContains(r, "primeiro processo")
        self.assertNotContains(r, 'class="pa-strip"')

    def test_numeros_do_usuario(self):
        self._proc(self.user, "DEFERIDO")
        self._proc(self.user, "DEFERIDO")
        self._proc(self.user, "INDEFERIDO")
        self._proc(self.user, "")  # em andamento: não conta
        self._proc(self.outro, "DEFERIDO")  # de outro: não conta
        r = self.client.get("/app/")
        self.assertEqual(r.context["painel_resolvidos"], 3)
        self.assertEqual(r.context["painel_deferidos"], 2)
        self.assertEqual(r.context["painel_indeferidos"], 1)
        self.assertContains(r, 'class="pa-strip"')
        self.assertNotContains(r, "primeiro processo")

    def test_creditos_numero_e_ilimitado(self):
        self._proc(self.user, "DEFERIDO")
        self.user.profile.credits = 7
        self.user.profile.save()
        r = self.client.get("/app/")
        self.assertEqual(r.context["painel_creditos"], 7)
        self.assertFalse(r.context["painel_creditos_ilimitado"])
        self.user.profile.creditos_infinitos = True
        self.user.profile.save()
        r = self.client.get("/app/")
        self.assertContains(r, "Ilimitado")

    def test_comunidade_anonima(self):
        self._proc(self.user, "DEFERIDO")
        self._proc(self.outro, "INDEFERIDO")
        self._proc(self.outro, "")
        r = self.client.get("/app/")
        self.assertEqual(r.context["comunidade_advogados"], 2)
        self.assertEqual(r.context["comunidade_resolvidos"], 2)
        self.assertNotContains(r, "outro-secreto")

    def test_comunidade_aparece_no_primeiro_acesso(self):
        self._proc(self.outro, "DEFERIDO")
        r = self.client.get("/app/")
        self.assertContains(r, "já resolvido")
