"""Tornar administrador e remover o acesso pela Gestão de usuários."""

from django.contrib.admin.models import LogEntry
from django.contrib.auth.models import User
from django.test import Client, TestCase

from core.services.acesso_admin import AcessoNegado, definir_admin


class AcessoAdminTest(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user("admin", password="x", is_superuser=True)
        self.alvo = User.objects.create_user("alvo", password="x", email="alvo@ex.com", first_name="Alvo")
        self.client.login(username="admin", password="x")

    def _url(self, user=None):
        return f"/gestao/usuarios/{(user or self.alvo).pk}/"

    def _mudar(self, acao, user=None, client=None):
        return (client or self.client).post(self._url(user) + "admin/", {"acao": acao}, follow=True)

    def _e_admin(self, user):
        return User.objects.get(pk=user.pk).is_superuser

    def test_torna_admin_libera_o_menu_e_registra_quem_mudou(self):
        c = Client()
        c.login(username="alvo", password="x")
        self.assertEqual(c.get("/gestao/banco/").status_code, 403)

        self.assertContains(self._mudar("tornar"), "Agora é administrador.")
        self.assertTrue(self._e_admin(self.alvo))
        self.assertEqual(c.get("/gestao/banco/").status_code, 200)
        registro = LogEntry.objects.get()
        self.assertEqual((registro.user, registro.object_id, registro.change_message),
                         (self.admin, str(self.alvo.pk), "Tornou administrador"))

    def test_remove_o_acesso_inclusive_do_admin_do_django(self):
        User.objects.filter(pk=self.alvo.pk).update(is_superuser=True, is_staff=True)
        self.assertContains(self._mudar("remover"), "Deixou de ser administrador.")
        self.alvo.refresh_from_db()
        self.assertEqual((self.alvo.is_superuser, self.alvo.is_staff), (False, False))
        self.assertEqual(LogEntry.objects.get().change_message, "Removeu o acesso de administrador")

    def test_repetir_nao_registra_de_novo(self):
        self._mudar("tornar")
        self._mudar("tornar")
        self.assertEqual(LogEntry.objects.count(), 1)

    def test_ninguem_muda_o_proprio_acesso(self):
        self.assertContains(self._mudar("remover", self.admin), "seu próprio acesso")
        self.assertTrue(self._e_admin(self.admin))
        self.assertNotContains(self.client.get(self._url(self.admin)), "Remover acesso de administrador")

    def test_quem_nao_e_admin_nao_muda_nem_ve_o_botao(self):
        self.alvo.profile.can_view_global_stats = True  # vê a gestão, mas não é administrador
        self.alvo.profile.save()
        c = Client()
        c.login(username="alvo", password="x")
        outro = User.objects.create_user("outro", password="x")
        self.assertNotContains(c.get(self._url(outro)), "Tornar administrador")
        for user in (outro, self.alvo):
            self.assertEqual(self._mudar("tornar", user, c).status_code, 403)
            self.assertFalse(self._e_admin(user))
        self.assertEqual(Client().post(self._url() + "admin/", {"acao": "tornar"}).status_code, 302)
        self.assertFalse(self._e_admin(self.alvo))

    def test_acesso_removido_no_meio_do_caminho_vale(self):
        User.objects.filter(pk=self.admin.pk).update(is_superuser=False)
        with self.assertRaises(AcessoNegado):  # self.admin ainda diz is_superuser=True em memória
            definir_admin(self.admin, self.alvo.pk, True)
        self.assertFalse(self._e_admin(self.alvo))

    def test_so_post_com_csrf_e_acao_valida(self):
        self.assertEqual(self.client.get(self._url() + "admin/").status_code, 405)
        self.assertEqual(self._mudar("outra").status_code, 400)
        self.assertEqual(self.client.post("/gestao/usuarios/999999/admin/", {"acao": "tornar"}).status_code, 404)
        c = Client(enforce_csrf_checks=True)
        c.login(username="admin", password="x")
        self.assertEqual(self._mudar("tornar", client=c).status_code, 403)
        self.assertFalse(self._e_admin(self.alvo))
