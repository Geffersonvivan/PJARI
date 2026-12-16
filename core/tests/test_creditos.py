"""Extrato de créditos: registro de movimentos, totais por período e a tela."""
import datetime
from unittest.mock import patch

from django.contrib.admin.sites import AdminSite
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.admin import UserProfileAdmin
from core.models import MovimentoCredito, UserProfile
from core.services import creditos as svc
from core.services.indicacao import _creditar
from pareceres.estado import FaseProcesso
from pareceres.models import Admissibilidade, Parecer, Processo
from pareceres.services import service_auditoria

User = get_user_model()

_PARECER_TXT = (
    "PARECER JARI\nPA-C-1\nRECORRENTE: FULANO\nRELATOR: X\nDiante do exposto, voto."
)


class RegistrarMovimentoTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("mov", password="x")
        UserProfile.objects.filter(user=self.user).update(credits=10)

    def test_grava_movimento_com_saldo_atual(self):
        svc.registrar_movimento(
            self.user.id, 5, MovimentoCredito.MOTIVO_ASSINATURA, "Teste"
        )
        m = MovimentoCredito.objects.get(user=self.user)
        self.assertEqual(m.delta, 5)
        self.assertEqual(m.motivo, MovimentoCredito.MOTIVO_ASSINATURA)
        self.assertEqual(m.descricao, "Teste")
        # saldo_depois espelha o saldo já gravado no profile
        self.assertEqual(m.saldo_depois, 10)

    def test_delta_zero_nao_grava(self):
        self.assertIsNone(
            svc.registrar_movimento(self.user.id, 0, MovimentoCredito.MOTIVO_AJUSTE)
        )
        self.assertFalse(MovimentoCredito.objects.filter(user=self.user).exists())


class ExtratoTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("ext", password="x")
        UserProfile.objects.filter(user=self.user).update(credits=0)

    def _mov(self, delta, motivo, dias_atras=0):
        m = MovimentoCredito.objects.create(
            user=self.user, delta=delta, motivo=motivo, saldo_depois=0
        )
        if dias_atras:
            novo = timezone.now() - datetime.timedelta(days=dias_atras)
            MovimentoCredito.objects.filter(pk=m.pk).update(created_at=novo)
        return m

    def test_totais_entrou_saiu_consumido(self):
        self._mov(30, MovimentoCredito.MOTIVO_ASSINATURA)
        self._mov(5, MovimentoCredito.MOTIVO_INDICACAO)
        self._mov(-1, MovimentoCredito.MOTIVO_CONSUMO)
        self._mov(-1, MovimentoCredito.MOTIVO_CONSUMO)
        dados = svc.extrato(self.user, "mes")
        self.assertEqual(dados["entrou"], 35)
        self.assertEqual(dados["saiu"], 2)
        self.assertEqual(dados["consumido"], 2)
        self.assertEqual(len(dados["movimentos"]), 4)

    def test_filtro_periodo_exclui_antigos(self):
        self._mov(5, MovimentoCredito.MOTIVO_INDICACAO, dias_atras=200)
        self._mov(3, MovimentoCredito.MOTIVO_INDICACAO)
        self.assertEqual(len(svc.extrato(self.user, "mes")["movimentos"]), 1)
        self.assertEqual(len(svc.extrato(self.user, "ano")["movimentos"]), 2)

    def test_periodo_invalido_cai_no_padrao(self):
        self.assertEqual(svc.extrato(self.user, "xpto")["periodo"], svc.PERIODO_PADRAO)


class CreditarLogaMovimentoTest(TestCase):
    def test_creditar_indicacao_gera_movimento(self):
        user = User.objects.create_user("cred", password="x")
        UserProfile.objects.filter(user=user).update(credits=0)
        _creditar(user.id, 5, "Indicação de colega")
        m = MovimentoCredito.objects.get(user=user)
        self.assertEqual(m.delta, 5)
        self.assertEqual(m.motivo, MovimentoCredito.MOTIVO_INDICACAO)
        self.assertEqual(m.descricao, "Indicação de colega")


class CreditosViewTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("view", password="x")
        UserProfile.objects.filter(user=self.user).update(credits=7)

    def test_exige_login(self):
        self.assertEqual(self.client.get(reverse("core:creditos")).status_code, 302)

    def test_renderiza_com_movimentos(self):
        MovimentoCredito.objects.create(
            user=self.user, delta=5, motivo=MovimentoCredito.MOTIVO_INDICACAO,
            descricao="Indicação", saldo_depois=7,
        )
        self.client.force_login(self.user)
        resp = self.client.get(reverse("core:creditos"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Créditos")
        self.assertContains(resp, "Indicação")

    def test_filtro_periodo_no_contexto(self):
        self.client.force_login(self.user)
        resp = self.client.get(reverse("core:creditos") + "?periodo=ano")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["periodo"], "ano")


class ConsumoCreditoTest(TestCase):
    """Finalizar um processo consome 1 crédito e grava o lançamento de consumo."""

    def setUp(self):
        self.user = User.objects.create_user("consumo", password="x")
        UserProfile.objects.filter(user=self.user).update(
            credits=5, creditos_infinitos=False
        )
        self.processo = Processo.objects.create(
            user=self.user, pa="PA-C-1", recorrente="FULANO",
            fase=FaseProcesso.AUDITORIA,
        )
        Admissibilidade.objects.create(processo=self.processo)
        Parecer.objects.create(
            processo=self.processo, texto_ia=_PARECER_TXT, texto_editado=""
        )

    @patch(
        "pareceres.services.service_auditoria._check_item_2_resultado",
        return_value=(True, "ok"),
    )
    def test_consome_e_grava_movimento(self, _m):
        # processo recarregado do banco: perfil fresco (sem cache do signal)
        service_auditoria.execute(Processo.objects.get(pk=self.processo.pk))
        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.profile.credits, 4)
        mov = MovimentoCredito.objects.get(
            user=self.user, motivo=MovimentoCredito.MOTIVO_CONSUMO
        )
        self.assertEqual(mov.delta, -1)
        self.assertEqual(mov.saldo_depois, 4)

    @patch(
        "pareceres.services.service_auditoria._check_item_2_resultado",
        return_value=(True, "ok"),
    )
    def test_creditos_infinitos_nao_consome(self, _m):
        UserProfile.objects.filter(user=self.user).update(creditos_infinitos=True)
        service_auditoria.execute(Processo.objects.get(pk=self.processo.pk))
        self.assertFalse(MovimentoCredito.objects.filter(user=self.user).exists())


class AdminAjusteTest(TestCase):
    """Editar créditos pelo admin grava um lançamento de ajuste."""

    def _admin(self):
        return UserProfileAdmin(UserProfile, AdminSite())

    def test_save_model_loga_ajuste(self):
        user = User.objects.create_user("adm", password="x")
        UserProfile.objects.filter(user=user).update(credits=5)
        prof = UserProfile.objects.get(user=user)
        prof.credits = 12
        self._admin().save_model(request=None, obj=prof, form=None, change=True)
        mov = MovimentoCredito.objects.get(
            user=user, motivo=MovimentoCredito.MOTIVO_AJUSTE
        )
        self.assertEqual(mov.delta, 7)
        self.assertEqual(mov.saldo_depois, 12)

    def test_sem_mudanca_nao_loga(self):
        user = User.objects.create_user("adm2", password="x")
        UserProfile.objects.filter(user=user).update(credits=5)
        prof = UserProfile.objects.get(user=user)
        prof.credits = 5  # sem alteração
        self._admin().save_model(request=None, obj=prof, form=None, change=True)
        self.assertFalse(MovimentoCredito.objects.filter(user=user).exists())
