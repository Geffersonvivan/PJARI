"""
Smoke tests para views e endpoints da app pareceres.
Valida fluxo principal do wizard, CRUD de pastas, exclusão de processo,
edição de parecer e feedback.
"""

import json
import re
from datetime import date

from django.contrib.auth.models import User
from django.test import TestCase, Client

from pareceres.estado import FaseProcesso
from pareceres.models import (
    Parecer, Pasta, Processo,
)


class BaseViewTest(TestCase):
    """Base com user autenticado e processo de teste."""

    def setUp(self):
        self.user = User.objects.create_user(username="julgador", password="test123")
        self.client = Client()
        self.client.login(username="julgador", password="test123")
        self.processo = Processo.objects.create(
            user=self.user,
            pa="PA-001/2025",
            sgpe="SGPE-999",
            recorrente="FULANO DE TAL",
        )


# ── Excluir Processo ─────────────────────────────────────────────────────────


class ExcluirProcessoTest(BaseViewTest):

    def test_excluir_processo(self):
        pk = self.processo.pk
        resp = self.client.post(f"/api/processo/{pk}/excluir/")
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(Processo.objects.filter(pk=pk).exists())

    def test_excluir_processo_outro_user(self):
        outro = User.objects.create_user(username="outro", password="test")
        proc2 = Processo.objects.create(user=outro, pa="PA-002")
        resp = self.client.post(f"/api/processo/{proc2.pk}/excluir/")
        self.assertEqual(resp.status_code, 404)

    def test_excluir_processo_nao_autenticado(self):
        self.client.logout()
        resp = self.client.post(f"/api/processo/{self.processo.pk}/excluir/")
        self.assertEqual(resp.status_code, 302)


# ── Editor de Parecer ────────────────────────────────────────────────────────


class EditarParecerTest(BaseViewTest):

    def setUp(self):
        super().setUp()
        self.processo.fase = FaseProcesso.AUDITORIA
        self.processo.save()
        self.parecer = Parecer.objects.create(
            processo=self.processo,
            texto_ia="Texto gerado pela IA.",
            provider="gemini",
        )

    def test_editar_parecer(self):
        resp = self.client.post(
            f"/api/processo/{self.processo.pk}/parecer/editar/",
            data=json.dumps({"texto_editado": "<p>Texto editado</p>"}),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)
        self.parecer.refresh_from_db()
        self.assertEqual(self.parecer.texto_editado, "<p>Texto editado</p>")
        self.assertEqual(self.parecer.conteudo_final, "<p>Texto editado</p>")

    def test_editar_parecer_vazio(self):
        resp = self.client.post(
            f"/api/processo/{self.processo.pk}/parecer/editar/",
            data=json.dumps({"texto_editado": ""}),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 400)

    def test_leitura_parecer(self):
        resp = self.client.get(f"/api/processo/{self.processo.pk}/parecer/")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["texto_ia"], "Texto gerado pela IA.")
        self.assertEqual(data["provider"], "gemini")


# ── Pastas CRUD ──────────────────────────────────────────────────────────────


class PastasCRUDTest(BaseViewTest):

    def test_criar_pasta(self):
        resp = self.client.post(
            "/api/pastas/criar/",
            data=json.dumps({"nome": "Minha Pasta"}),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["nome"], "Minha Pasta")
        self.assertTrue(Pasta.objects.filter(nome="Minha Pasta", user=self.user).exists())

    def test_criar_pasta_sem_nome(self):
        resp = self.client.post(
            "/api/pastas/criar/",
            data=json.dumps({"nome": ""}),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 400)

    def test_listar_pastas(self):
        # api_pastas_listar chama _garantir_pastas_mensais, que cria 12 pastas
        # mensais automaticamente — então o total é 2 (criadas aqui) + 12.
        Pasta.objects.create(user=self.user, nome="P1", posicao=0)
        Pasta.objects.create(user=self.user, nome="P2", posicao=1)
        resp = self.client.get("/api/pastas/")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(len(data["pastas"]), 14)
        nomes = {p["nome"] for p in data["pastas"]}
        self.assertIn("P1", nomes)
        self.assertIn("P2", nomes)

    def test_renomear_pasta(self):
        pasta = Pasta.objects.create(user=self.user, nome="Old", posicao=0)
        resp = self.client.post(
            f"/api/pastas/{pasta.id}/renomear/",
            data=json.dumps({"nome": "New"}),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)
        pasta.refresh_from_db()
        self.assertEqual(pasta.nome, "New")

    def test_excluir_pasta_nao_exclui_processos(self):
        pasta = Pasta.objects.create(user=self.user, nome="X", posicao=0)
        self.processo.pasta = pasta
        self.processo.save()
        resp = self.client.post(f"/api/pastas/{pasta.id}/excluir/")
        self.assertEqual(resp.status_code, 200)
        self.processo.refresh_from_db()
        self.assertIsNone(self.processo.pasta)

    def test_reordenar_pastas(self):
        p1 = Pasta.objects.create(user=self.user, nome="A", posicao=0)
        p2 = Pasta.objects.create(user=self.user, nome="B", posicao=1)
        resp = self.client.post(
            "/api/pastas/reordenar/",
            data=json.dumps({"ordem": [p2.id, p1.id]}),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)
        p1.refresh_from_db()
        p2.refresh_from_db()
        self.assertEqual(p2.posicao, 0)
        self.assertEqual(p1.posicao, 1)

    def test_mover_processo_para_pasta(self):
        pasta = Pasta.objects.create(user=self.user, nome="Dest", posicao=0)
        resp = self.client.post(
            f"/api/processo/{self.processo.pk}/mover/",
            data=json.dumps({"pasta_id": pasta.id}),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)
        self.processo.refresh_from_db()
        self.assertEqual(self.processo.pasta, pasta)


# ── Feedback ─────────────────────────────────────────────────────────────────


class FeedbackTest(BaseViewTest):

    def setUp(self):
        super().setUp()
        self.parecer = Parecer.objects.create(
            processo=self.processo, texto_ia="Texto."
        )

    def test_feedback_completo(self):
        resp = self.client.post(
            f"/api/processo/{self.processo.pk}/feedback/",
            data=json.dumps({"score": 85, "tags": "bom,rapido", "notas": "Muito bom!"}),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)
        self.parecer.refresh_from_db()
        self.assertEqual(self.parecer.feedback_score, 85)
        self.assertEqual(self.parecer.feedback_tags, "bom,rapido")

    def test_feedback_score_invalido(self):
        resp = self.client.post(
            f"/api/processo/{self.processo.pk}/feedback/",
            data=json.dumps({"score": 150}),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 400)


# ── Wizard Flow (smoke) ──────────────────────────────────────────────────────


class WizardFlowTest(BaseViewTest):

    def test_home_authenticated(self):
        resp = self.client.get("/app/")
        self.assertEqual(resp.status_code, 200)

    def test_processo_novo(self):
        resp = self.client.get("/processo/novo/")
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(Processo.objects.filter(user=self.user).count(), 2)

    def test_wizard_view(self):
        resp = self.client.get(f"/processo/{self.processo.pk}/")
        self.assertEqual(resp.status_code, 200)

    def test_api_fase_atual(self):
        resp = self.client.get(f"/api/processo/{self.processo.pk}/fase/")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["fase"], FaseProcesso.DOCUMENTOS)
        self.assertEqual(data["passo"], 1)

    def test_admissibilidade_dados_404(self):
        resp = self.client.get(f"/api/processo/{self.processo.pk}/admissibilidade/")
        self.assertEqual(resp.status_code, 404)


# ── Relatório por sessão de julgamento ───────────────────────────────────────


class RelatorioSessaoTest(BaseViewTest):

    def setUp(self):
        super().setUp()
        from datetime import date
        self.pasta = Pasta.objects.create(user=self.user, nome="12 - Dezembro", posicao=11)
        self.url = f"/relatorio/{self.pasta.pk}/"
        self.pdf_url = f"/relatorio/{self.pasta.pk}/pdf/"
        self.a = self._proc("ALFA", date(2026, 12, 4))
        self.b = self._proc("BRAVO", date(2026, 12, 11))
        self.c = self._proc("CHARLIE", None)

    def _proc(self, nome, data):
        return Processo.objects.create(
            user=self.user, pasta=self.pasta, recorrente=nome,
            data_sessao=data, resultado_final="DEFERIDO",
        )

    def _nomes(self, resp):
        return [i["processo"].recorrente for i in resp.context["itens"]]

    def test_mes_inteiro_inalterado(self):
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(sorted(self._nomes(resp)), ["ALFA", "BRAVO", "CHARLIE"])
        self.assertEqual(resp.context["sessao"], "")
        self.assertEqual(
            [s["valor"] for s in resp.context["sessoes"]],
            ["2026-12-11", "2026-12-04", "sem-data"],
        )

    def test_filtra_por_data(self):
        resp = self.client.get(self.url, {"sessao": "2026-12-11"})
        self.assertEqual(self._nomes(resp), ["BRAVO"])
        self.assertEqual(resp.context["sessao_rotulo"], "Sessão 11/12/2026")
        self.assertEqual(resp.context["ano"], 2026)
        self.assertContains(resp, "?sessao=2026-12-11")

    def test_ano_vem_da_data_da_sessao(self):
        from datetime import date
        self._proc("DELTA", date(2025, 12, 5))
        resp = self.client.get(self.url, {"sessao": "2025-12-05"})
        self.assertEqual(resp.context["ano"], 2025)

    def test_filtra_sem_data(self):
        resp = self.client.get(self.url, {"sessao": "sem-data"})
        self.assertEqual(self._nomes(resp), ["CHARLIE"])
        self.assertEqual(resp.context["sessao_rotulo"], "Sem data de sessão")

    def test_valor_invalido_404(self):
        for v in ("abc", "2026-13-01", "11/12/2026", ""):
            self.assertEqual(self.client.get(self.url, {"sessao": v}).status_code, 404, v)
            self.assertEqual(self.client.get(self.pdf_url, {"sessao": v}).status_code, 404, v)

    def test_pasta_de_outro_usuario_404(self):
        outro = User.objects.create_user(username="outro", password="x")
        pasta = Pasta.objects.create(user=outro, nome="12 - Dezembro", posicao=11)
        self.assertEqual(self.client.get(f"/relatorio/{pasta.pk}/").status_code, 404)
        self.assertEqual(
            self.client.get(f"/relatorio/{pasta.pk}/", {"sessao": "2026-12-11"}).status_code, 404
        )

    def test_sessao_sem_processos_lista_vazia(self):
        resp = self.client.get(self.url, {"sessao": "2026-01-01"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(self._nomes(resp), [])

    def test_pdf_nome_com_data(self):
        from unittest import mock
        fake = mock.MagicMock()
        fake.return_value.write_pdf.return_value = b"%PDF"
        with mock.patch.dict("sys.modules", {"weasyprint": mock.MagicMock(HTML=fake)}):
            resp = self.client.get(self.pdf_url, {"sessao": "2026-12-11"})
            self.assertEqual(resp.status_code, 200)
            self.assertIn("relatorio_sessao_2026-12-11.pdf", resp["Content-Disposition"])
            resp = self.client.get(self.pdf_url)
            self.assertNotIn("sessao", resp["Content-Disposition"])

    def test_home_agrupa_por_sessao(self):
        from datetime import date
        Processo.objects.create(
            user=self.user, pasta=self.pasta, recorrente="RASCUNHO",
            data_sessao=date(2026, 12, 18),
        )
        resp = self.client.get("/app/")
        self.assertEqual(resp.status_code, 200)
        pasta = next(p for p in resp.context["pastas"] if p.pk == self.pasta.pk)
        grupos = pasta.grupos_sessao
        self.assertEqual(
            [g["valor"] for g in grupos],
            ["2026-12-18", "2026-12-11", "2026-12-04", "sem-data"],
        )
        self.assertEqual(
            [g["tem_finalizado"] for g in grupos], [False, True, True, True]
        )
        self.assertContains(resp, "11/12")
        self.assertContains(resp, "Sem data")
        self.assertContains(resp, f"/relatorio/{self.pasta.pk}/?sessao=2026-12-11")
        self.assertNotContains(resp, f"/relatorio/{self.pasta.pk}/?sessao=2026-12-18")
        self.assertContains(resp, f'href="/relatorio/{self.pasta.pk}/"')

    def test_home_sem_n_mais_1(self):
        def consultas(n_extra):
            from datetime import date
            for i in range(n_extra):
                self._proc(f"X{i}", date(2026, 11, 1 + i))
            from django.db import connection
            from django.test.utils import CaptureQueriesContext
            with CaptureQueriesContext(connection) as ctx:
                self.client.get("/app/")
            return len(ctx)
        self.client.get("/app/")  # aquece: cria as 12 pastas mensais
        base = consultas(0)
        self.assertEqual(consultas(5), base)


class MesDaSessaoNoSalvarTest(TestCase):
    """O menu Salvar do passo 6 sugere o mês da sessão, sem tirar a escolha do julgador."""

    def setUp(self):
        self.user = User.objects.create_user("julgador_mes", password="x")
        self.client.force_login(self.user)

    def _menu(self, data_sessao):
        processo = Processo.objects.create(
            user=self.user, fase="finalizado", data_sessao=data_sessao)
        html = self.client.get(f"/processo/{processo.pk}/").content.decode()
        return html, re.findall(r'data-pasta-nome="([^"]+)"', html)

    def test_mes_da_sessao_vem_primeiro_e_uma_vez_so(self):
        html, meses = self._menu(date(2026, 10, 8))
        self.assertEqual(meses[0], "10 - Outubro")
        self.assertEqual(len(meses), 12)
        self.assertEqual(len(set(meses)), 12)
        self.assertIn("Mês da sessão (08/10/2026)", html)

    def test_sem_data_de_sessao_nao_sugere(self):
        html, meses = self._menu(None)
        self.assertEqual(meses[0], "01 - Janeiro")
        self.assertEqual(len(meses), 12)
        self.assertNotIn('id="mes-da-sessao"', html)

    def test_outro_mes_escolhido_a_mao_e_respeitado(self):
        processo = Processo.objects.create(
            user=self.user, fase="finalizado", data_sessao=date(2026, 12, 4))
        janeiro = Pasta.objects.create(user=self.user, nome="01 - Janeiro")
        self.client.post(f"/api/processo/{processo.pk}/mover/",
                         json.dumps({"pasta_id": janeiro.pk}), content_type="application/json")
        processo.refresh_from_db()
        self.assertEqual(processo.pasta, janeiro)
