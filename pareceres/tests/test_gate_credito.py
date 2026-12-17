"""
Gate de crédito do parecer.

Regra coberta: nenhum parecer é lido, editado ou baixado em PDF por um processo
que não pagou o seu crédito; o débito é único por processo e acompanha o
lançamento em MovimentoCredito.
"""

import json
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from core.models import MovimentoCredito, UserProfile
from pareceres.estado import FaseProcesso
from pareceres.models import Admissibilidade, AnaliseTese, Parecer, Processo
from pareceres.services import service_auditoria
from pareceres.services.liberacao import (
    SemCredito, liberar_parecer, pode_liberar,
)

User = get_user_model()

_TEXTO = (
    "PARECER JARI\nPA-G-1\nRECORRENTE: FULANO\nRELATOR: X\n"
    "TRECHO-SECRETO-DO-PARECER\nDiante do exposto, voto."
)

_AUDITORIA_OK = patch(
    "pareceres.services.service_auditoria._check_item_2_resultado",
    return_value=(True, "ok"),
)
# Sem broker nos testes: força o caminho síncrono da view de finalização.
_SEM_BROKER = patch(
    "pareceres.tasks.auditar_parecer_task.delay", side_effect=RuntimeError("sem broker")
)


class GateBase(TestCase):
    creditos = 1

    def setUp(self):
        self.user = User.objects.create_user("gate", password="x")
        UserProfile.objects.filter(user=self.user).update(
            credits=self.creditos, creditos_infinitos=False
        )
        self.client.force_login(self.user)

    def novo_processo(self, n=1, fase=FaseProcesso.AUDITORIA, user=None):
        processo = Processo.objects.create(
            user=user or self.user, pa=f"PA-G-{n}", recorrente=f"FULANO {n}", fase=fase,
            resultado_final="INDEFERIDO",
        )
        Admissibilidade.objects.create(processo=processo)
        Parecer.objects.create(processo=processo, texto_ia=_TEXTO)
        return processo

    def saldo(self, user=None):
        return UserProfile.objects.get(user=user or self.user).credits

    def consumos(self, user=None):
        return MovimentoCredito.objects.filter(
            user=user or self.user, motivo=MovimentoCredito.MOTIVO_CONSUMO
        )

    def url_dados(self, p):
        return reverse("pareceres:api_parecer_dados", args=[p.pk])

    def url_pdf(self, p):
        return reverse("pareceres:exportar_parecer_pdf", args=[p.pk])

    def url_editar(self, p):
        return reverse("pareceres:api_parecer_editar", args=[p.pk])

    def url_finalizar(self, p):
        return reverse("pareceres:api_auditoria_finalizar", args=[p.pk])

    def assert_bloqueado(self, resp):
        self.assertEqual(resp.status_code, 402)
        dados = resp.json()
        self.assertTrue(dados["sem_credito"])
        self.assertEqual(dados["planos_url"], "/planos/")
        self.assertNotIn("texto", dados)
        self.assertNotIn("TRECHO-SECRETO", resp.content.decode())
        self.assertNotIn("Entre em contato", dados["error"])


class VariosProcessosUmCreditoTest(GateBase):
    """Com 1 crédito e 3 pareceres gerados, só um parecer fica acessível."""

    def test_so_um_parecer_e_entregue(self):
        p1, p2, p3 = (self.novo_processo(n) for n in (1, 2, 3))

        r1 = self.client.get(self.url_dados(p1))
        self.assertEqual(r1.status_code, 200)
        self.assertIn("TRECHO-SECRETO", r1.json()["texto"])
        self.assertEqual(self.saldo(), 0)

        self.assert_bloqueado(self.client.get(self.url_dados(p2)))
        self.assert_bloqueado(self.client.get(self.url_dados(p3)))

        # O que pagou segue abrindo, sem nova cobrança.
        self.assertEqual(self.client.get(self.url_dados(p1)).status_code, 200)
        self.assertEqual(self.consumos().count(), 1)
        mov = self.consumos().get()
        self.assertEqual((mov.delta, mov.saldo_depois), (-1, 0))

        p2.refresh_from_db()
        self.assertIsNone(p2.parecer_liberado_em)

    def test_pdf_e_edicao_negados_para_os_que_nao_pagaram(self):
        p1, p2 = self.novo_processo(1), self.novo_processo(2)
        self.client.get(self.url_dados(p1))

        r_pdf = self.client.get(self.url_pdf(p2))
        self.assertRedirects(r_pdf, "/planos/", fetch_redirect_response=False)

        r_edit = self.client.post(
            self.url_editar(p2), json.dumps({"texto_editado": "x"}),
            content_type="application/json",
        )
        self.assert_bloqueado(r_edit)
        self.assertEqual(Parecer.objects.get(processo=p2).texto_editado, "")

    @_AUDITORIA_OK
    @_SEM_BROKER
    def test_finalizar_sem_saldo_manda_para_planos(self, *_):
        p1, p2 = self.novo_processo(1), self.novo_processo(2)
        self.client.get(self.url_dados(p1))

        resp = self.client.post(self.url_finalizar(p2), "{}", content_type="application/json")
        self.assert_bloqueado(resp)
        p2.refresh_from_db()
        self.assertEqual(p2.fase, FaseProcesso.AUDITORIA)

    def test_auditoria_bloqueada_nao_da_leitura_gratis(self):
        """Parecer com auditoria bloqueada (não finalizado) continua exigindo crédito."""
        UserProfile.objects.filter(user=self.user).update(credits=0)
        p = self.novo_processo(1)
        Parecer.objects.filter(processo=p).update(blindagem_score=40)
        self.assert_bloqueado(self.client.get(self.url_dados(p)))


class PdfTest(GateBase):
    creditos = 0

    def test_pdf_negado_sem_pagamento(self):
        p = self.novo_processo()
        with patch("weasyprint.HTML") as html:
            resp = self.client.get(self.url_pdf(p))
        self.assertRedirects(resp, "/planos/", fetch_redirect_response=False)
        html.assert_not_called()
        self.assertEqual(self.consumos().count(), 0)

    def test_pdf_cobra_uma_vez_e_entrega(self):
        UserProfile.objects.filter(user=self.user).update(credits=2)
        p = self.novo_processo()
        with patch("weasyprint.HTML") as html:
            html.return_value.write_pdf.return_value = b"%PDF-fake"
            r1 = self.client.get(self.url_pdf(p))
            r2 = self.client.get(self.url_pdf(p))
        self.assertEqual((r1.status_code, r2.status_code), (200, 200))
        self.assertEqual(r1["Content-Type"], "application/pdf")
        self.assertEqual(self.saldo(), 1)
        self.assertEqual(self.consumos().count(), 1)


class NaoCobraDuasVezesTest(GateBase):
    creditos = 5

    @_AUDITORIA_OK
    @_SEM_BROKER
    def test_ler_editar_pdf_e_finalizar_cobram_uma_vez(self, *_):
        p = self.novo_processo()

        self.client.get(self.url_dados(p))
        self.client.get(self.url_dados(p))
        self.client.post(
            self.url_editar(p), json.dumps({"texto_editado": _TEXTO}),
            content_type="application/json",
        )
        with patch("weasyprint.HTML") as html:
            html.return_value.write_pdf.return_value = b"%PDF-fake"
            self.client.get(self.url_pdf(p))
        r = self.client.post(self.url_finalizar(p), "{}", content_type="application/json")
        self.assertEqual(r.status_code, 200, r.content)

        p.refresh_from_db()
        self.assertEqual(p.fase, FaseProcesso.FINALIZADO)
        self.assertEqual(self.saldo(), 4)
        self.assertEqual(self.consumos().count(), 1)

    @_AUDITORIA_OK
    @_SEM_BROKER
    def test_ultimo_credito_gasto_na_leitura_ainda_finaliza(self, *_):
        """Quem pagou ao abrir o parecer finaliza mesmo com saldo zerado."""
        UserProfile.objects.filter(user=self.user).update(credits=1)
        p = self.novo_processo()
        self.client.get(self.url_dados(p))
        self.assertEqual(self.saldo(), 0)

        r = self.client.post(self.url_finalizar(p), "{}", content_type="application/json")
        self.assertEqual(r.status_code, 200, r.content)
        p.refresh_from_db()
        self.assertEqual(p.fase, FaseProcesso.FINALIZADO)
        self.assertEqual(self.consumos().count(), 1)

    @_AUDITORIA_OK
    def test_auditoria_repetida_nao_cobra_de_novo(self, _m):
        p = self.novo_processo()
        service_auditoria.execute(Processo.objects.get(pk=p.pk))
        # Reabre a fase (como um reprocessamento) e audita outra vez.
        Processo.objects.filter(pk=p.pk).update(fase=FaseProcesso.AUDITORIA)
        service_auditoria.execute(Processo.objects.get(pk=p.pk))
        self.assertEqual(self.saldo(), 4)
        self.assertEqual(self.consumos().count(), 1)

    def test_instancias_defasadas_do_mesmo_processo(self):
        """Clique duplo: duas requisições leram o processo antes de qualquer débito."""
        p = self.novo_processo()
        a, b = Processo.objects.get(pk=p.pk), Processo.objects.get(pk=p.pk)
        self.assertTrue(liberar_parecer(a))
        self.assertFalse(liberar_parecer(b))
        self.assertEqual(self.saldo(), 4)
        self.assertEqual(self.consumos().count(), 1)

    def test_sem_saldo_nao_deixa_marca_nem_movimento(self):
        UserProfile.objects.filter(user=self.user).update(credits=0)
        p = self.novo_processo()
        with self.assertRaises(SemCredito):
            liberar_parecer(p)
        p.refresh_from_db()
        self.assertIsNone(p.parecer_liberado_em)
        self.assertEqual(self.consumos().count(), 0)
        self.assertEqual(self.saldo(), 0)


class FinalizadoContinuaAcessivelTest(GateBase):
    creditos = 0

    def test_finalizado_antigo_abre_texto_e_pdf_sem_cobrar(self):
        # Finalizado no fluxo antigo: sem a marca de liberação e sem saldo.
        p = self.novo_processo(fase=FaseProcesso.FINALIZADO)
        self.assertIsNone(p.parecer_liberado_em)

        r = self.client.get(self.url_dados(p))
        self.assertEqual(r.status_code, 200)
        self.assertIn("TRECHO-SECRETO", r.json()["texto"])

        with patch("weasyprint.HTML") as html:
            html.return_value.write_pdf.return_value = b"%PDF-fake"
            self.assertEqual(self.client.get(self.url_pdf(p)).status_code, 200)

        r_edit = self.client.post(
            self.url_editar(p), json.dumps({"texto_editado": _TEXTO + " ok"}),
            content_type="application/json",
        )
        self.assertEqual(r_edit.status_code, 200)
        self.assertEqual(self.consumos().count(), 0)
        self.assertEqual(self.saldo(), 0)


class IsentosTest(GateBase):
    creditos = 0

    @_AUDITORIA_OK
    @_SEM_BROKER
    def test_creditos_infinitos_nao_paga_e_nao_e_barrado(self, *_):
        UserProfile.objects.filter(user=self.user).update(creditos_infinitos=True)
        processos = [self.novo_processo(n) for n in (1, 2, 3)]
        for p in processos:
            self.assertEqual(self.client.get(self.url_dados(p)).status_code, 200)
        r = self.client.post(
            self.url_finalizar(processos[0]), "{}", content_type="application/json"
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(MovimentoCredito.objects.filter(user=self.user).exists())
        self.assertEqual(self.saldo(), 0)

    def test_superusuario_nao_paga_e_nao_e_barrado(self):
        User.objects.filter(pk=self.user.pk).update(is_superuser=True)
        p = self.novo_processo()
        self.assertEqual(self.client.get(self.url_dados(p)).status_code, 200)
        self.assertFalse(MovimentoCredito.objects.filter(user=self.user).exists())

    def test_processo_de_outro_usuario_continua_404(self):
        outro = User.objects.create_user("outro-gate", password="x")
        p = self.novo_processo(user=outro)
        self.assertEqual(self.client.get(self.url_dados(p)).status_code, 404)
        self.assertEqual(self.client.get(self.url_pdf(p)).status_code, 404)


class GeracaoSemSaldoTest(GateBase):
    creditos = 0

    def test_pode_liberar(self):
        p = self.novo_processo(fase=FaseProcesso.TESE_AGUARDANDO)
        self.assertFalse(pode_liberar(p))
        UserProfile.objects.filter(user=self.user).update(credits=1)
        self.assertTrue(pode_liberar(p))

    @patch("pareceres.views.validar_teses", return_value=[])
    def test_confirmar_teses_sem_saldo_nao_dispara_geracao(self, _v):
        p = self.novo_processo(fase=FaseProcesso.TESE_AGUARDANDO)
        Parecer.objects.filter(processo=p).delete()
        AnaliseTese.objects.create(processo=p, titulo="Tese 1")
        with patch("pareceres.tasks.gerar_parecer_task.delay") as delay:
            resp = self.client.post(
                reverse("pareceres:api_teses_confirmar", args=[p.pk]),
                json.dumps({"decisoes": {}}), content_type="application/json",
            )
        self.assert_bloqueado(resp)
        delay.assert_not_called()
        p.refresh_from_db()
        self.assertEqual(p.fase, FaseProcesso.TESE_AGUARDANDO)


class ResultadoDaTaskTest(GateBase):
    """O polling da task de geração não pode devolver o texto do parecer."""

    def test_status_da_task_nao_vaza_texto(self):
        fake = MagicMock()
        fake.status = "SUCCESS"
        fake.ready.return_value = True
        fake.result = {"texto": _TEXTO, "dossie": "fontes", "rota": "D"}
        with patch("celery.result.AsyncResult", return_value=fake):
            resp = self.client.get(reverse("pareceres:api_task_status", args=["abc"]))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["result"], {"rota": "D"})
        self.assertNotIn("TRECHO-SECRETO", resp.content.decode())
