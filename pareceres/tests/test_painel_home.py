"""Painel do advogado na home: números do usuário e dado agregado rotativo da comunidade."""

from django.contrib.auth.models import User
from django.test import TestCase

from pareceres.models import Processo


class PainelHomeTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="adv", password="x")
        self.user.profile.guia_visto = True  # evita o auto-abrir do guia nas telas de home
        self.user.profile.save(update_fields=["guia_visto"])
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

    def _tempo_parecer(self, segundos):
        from pareceres.models import AuditLog
        AuditLog.objects.create(categoria="fase", fase="parecer_gerado", dados={"latency_s": segundos})

    def test_comunidade_so_processos_resolvidos_sem_contar_pessoas(self):
        self._proc(self.user, "DEFERIDO")
        self._proc(self.outro, "INDEFERIDO")
        self._proc(self.outro, "")
        r = self.client.get("/app/")
        # com 2 resolvidos só entra o total (amostra pequena esconde % e média)
        self.assertEqual(r.context["comunidade_fato"]["destaque"], "2")
        self.assertContains(r, "já concluídos no P-JARI")
        self.assertNotContains(r, "outro-secreto")
        self.assertNotIn("comunidade_advogados", r.context)
        self.assertNotContains(r, "usando o P-JARI")

    def test_comunidade_aparece_no_primeiro_acesso(self):
        self._proc(self.outro, "DEFERIDO")
        r = self.client.get("/app/")
        self.assertContains(r, "já concluído")

    def test_comunidade_sem_dado_nao_exibe_linha(self):
        r = self.client.get("/app/")
        self.assertIsNone(r.context["comunidade_fato"])
        self.assertNotContains(r, 'class="pa-comm"')

    def test_rotacao_traz_os_quatro_dados_e_nunca_contagem_de_pessoas(self):
        from pareceres.views import _fatos_comunidade
        for _ in range(3):
            self._proc(self.outro, "DEFERIDO")
        for _ in range(2):
            self._proc(self.user, "INDEFERIDO")
        for t in (30, 60, 90, 120, 150):
            self._tempo_parecer(t)
        textos = [f["antes"] + f["destaque"] + f["depois"] for f in _fatos_comunidade()]
        self.assertEqual(len(textos), 4)
        self.assertIn("5 recursos já concluídos no P-JARI", textos)
        self.assertIn("Dos recursos julgados no mérito, 60% resultaram em deferimento", textos)
        self.assertIn("Dos recursos julgados no mérito, 40% resultaram em indeferimento", textos)
        self.assertIn("Um parecer fica pronto em 1 min 30 s, em média", textos)
        for t in textos:
            self.assertNotIn("advogado", t)
        # a home mostra exatamente um deles
        r = self.client.get("/app/")
        self.assertIn(r.context["comunidade_fato"]["destaque"], {"5", "60%", "40%", "1 min 30 s"})
        self.assertNotContains(r, "usando o P-JARI")

    def test_nao_conhecido_conta_concluido_mas_fica_fora_do_percentual(self):
        from pareceres.views import _fatos_comunidade
        for _ in range(3):
            self._proc(self.outro, "DEFERIDO")
        for _ in range(2):
            self._proc(self.user, "INDEFERIDO")
        for _ in range(2):
            self._proc(self.outro, "NAO_CONHECIDO")
        textos = [f["antes"] + f["destaque"] + f["depois"] for f in _fatos_comunidade()]
        # concluídos conta os 7 (inclui os Não Conhecido)
        self.assertIn("7 recursos já concluídos no P-JARI", textos)
        # percentual só sobre os 5 do mérito
        self.assertIn("Dos recursos julgados no mérito, 60% resultaram em deferimento", textos)
        self.assertIn("Dos recursos julgados no mérito, 40% resultaram em indeferimento", textos)

    def test_tempo_do_parecer_fica_fora_sem_amostra_minima(self):
        from pareceres.views import _fatos_comunidade
        self._tempo_parecer(40)
        self.assertEqual(_fatos_comunidade(), [])
