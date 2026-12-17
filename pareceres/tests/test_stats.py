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


class PeriodoPainelUsuarioTest(TestCase):
    """Filtro de período do painel pessoal: mês, 3/6/12 meses e intervalo livre."""

    def setUp(self):
        from datetime import datetime
        from unittest import mock

        from django.utils import timezone

        from pareceres.models import Processo

        self.user = User.objects.create_user("periodo", password="x")
        self.client.force_login(self.user)
        tz = timezone.get_current_timezone()

        def criar(ano, mes, dia, resultado="DEFERIDO"):
            p = Processo.objects.create(user=self.user, resultado_final=resultado)
            Processo.objects.filter(pk=p.pk).update(
                created_at=datetime(ano, mes, dia, 12, tzinfo=tz)
            )

        criar(2026, 12, 10)                  # mês atual
        criar(2026, 11, 5, "INDEFERIDO")     # 2 meses
        criar(2026, 8, 20)                   # 5 meses
        criar(2026, 1, 15)                   # 12 meses
        criar(2025, 12, 31)                  # fora dos 12 meses

        # "hoje" fixo em 17/12/2026
        agora = datetime(2026, 12, 17, 15, tzinfo=tz)
        patcher = mock.patch("pareceres.views_stats.timezone.now", return_value=agora)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _get(self, **params):
        r = self.client.get("/estatisticas/", params)
        self.assertEqual(r.status_code, 200)
        return r.context

    def test_padrao_e_o_mes_atual(self):
        c = self._get()
        self.assertEqual(c["periodo"], "mes")
        self.assertEqual(c["total_julgados"], 1)
        self.assertEqual(c["grafico_granularidade"], "dia")
        self.assertEqual(len(c["grafico_barras"]), 31)

    def test_mes_escolhido(self):
        c = self._get(periodo="mes", mes=11, ano=2026)
        self.assertEqual(c["total_julgados"], 1)
        self.assertEqual(c["indeferidos"], 1)

    def test_ultimos_meses_contam_o_mes_atual(self):
        self.assertEqual(self._get(periodo="3m")["total_julgados"], 2)   # out–dez
        self.assertEqual(self._get(periodo="6m")["total_julgados"], 3)   # jul–dez
        c = self._get(periodo="12m")                                      # jan–dez/2026
        self.assertEqual(c["total_julgados"], 4)
        self.assertEqual(c["grafico_granularidade"], "mes")
        self.assertEqual(len(c["grafico_barras"]), 12)
        self.assertEqual(c["grafico_barras"][0]["rotulo"], "jan/26")
        self.assertEqual(c["grafico_barras"][-1]["total"], 1)

    def test_intervalo_livre_inclui_as_pontas_e_aceita_invertido(self):
        c = self._get(periodo="intervalo", de="2026-11-05", ate="2026-12-10")
        self.assertEqual(c["total_julgados"], 2)
        c = self._get(periodo="intervalo", de="2026-12-10", ate="2026-11-05")
        self.assertEqual(c["total_julgados"], 2)
        self.assertEqual(str(c["periodo_inicio"]), "2026-11-05")

    def test_intervalo_invalido_cai_no_mes_atual(self):
        c = self._get(periodo="intervalo", de="xx", ate="2026-12-10")
        self.assertEqual(c["periodo"], "mes")
        self.assertEqual(c["total_julgados"], 1)
