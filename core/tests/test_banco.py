"""
Tela "Banco de dados" (superusuário): acesso, consulta somente leitura,
exportação e carga da exportação.
"""

import io
import json
import zipfile
from unittest import skipUnless

from django.contrib.auth.models import User
from django.db import connection
from django.test import Client, TestCase

from core import banco
from pareceres.models import DocumentoNormativo, Processo

SO_POSTGRES = skipUnless(connection.vendor == "postgresql", "exige PostgreSQL")


class BaseBancoTest(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username="admin", password="x", is_superuser=True, is_staff=True
        )
        self.comum = User.objects.create_user(username="julgador", password="x")
        self.client = Client()
        self.client.login(username="admin", password="x")


class AcessoTest(BaseBancoTest):
    def test_anonimo_e_redirecionado(self):
        self.client.logout()
        self.assertEqual(self.client.get("/gestao/banco/").status_code, 302)
        self.assertEqual(self.client.post("/gestao/banco/exportar/").status_code, 302)

    def test_usuario_comum_recebe_403(self):
        self.client.login(username="julgador", password="x")
        self.assertEqual(self.client.get("/gestao/banco/").status_code, 403)
        self.assertEqual(
            self.client.post("/gestao/banco/", {"sql": "SELECT 1"}).status_code, 403
        )
        self.assertEqual(self.client.post("/gestao/banco/exportar/").status_code, 403)

    def test_exportar_nao_aceita_get(self):
        self.assertEqual(self.client.get("/gestao/banco/exportar/").status_code, 405)

    def test_post_sem_csrf_e_recusado(self):
        cliente = Client(enforce_csrf_checks=True)
        cliente.login(username="admin", password="x")
        self.assertEqual(cliente.post("/gestao/banco/", {"sql": "SELECT 1"}).status_code, 403)
        self.assertEqual(cliente.post("/gestao/banco/exportar/").status_code, 403)

    @SO_POSTGRES
    def test_superusuario_ve_a_tela_e_as_tabelas(self):
        resp = self.client.get("/gestao/banco/")
        self.assertEqual(resp.status_code, 200)
        nomes = [t["nome"] for t in resp.context["tabelas"]]
        self.assertIn("pareceres_processo", nomes)
        self.assertIn("auth_user", nomes)

    def test_item_de_menu_so_para_superusuario(self):
        self.assertContains(self.client.get("/estatisticas/"), "/gestao/banco/")
        self.client.login(username="julgador", password="x")
        from core.middleware_termos import VERSAO_VIGENTE
        from core.models import TermoAceite
        TermoAceite.objects.create(user=self.comum, versao=VERSAO_VIGENTE)
        self.assertNotContains(self.client.get("/estatisticas/"), "/gestao/banco/")


class ValidacaoTest(TestCase):
    def test_aceita_leitura(self):
        for sql in ("SELECT 1", "  select 1 ;", "WITH a AS (SELECT 1) SELECT * FROM a",
                    "EXPLAIN SELECT 1", "(SELECT 1) UNION (SELECT 2)", "SHOW server_version"):
            banco.validar_consulta(sql)

    def test_recusa_escrita_e_multiplas(self):
        for sql in ("", "   ;", "DELETE FROM auth_user", "UPDATE auth_user SET email=''",
                    "DROP TABLE auth_user", "COPY auth_user TO STDOUT",
                    "SET statement_timeout = 0", "SELECT 1; DELETE FROM auth_user",
                    "DO $$ BEGIN END $$"):
            with self.assertRaises(banco.ConsultaInvalida, msg=sql):
                banco.validar_consulta(sql)


@SO_POSTGRES
class ConsultaTest(BaseBancoTest):
    def test_select_mostra_resultado(self):
        resp = self.client.post(
            "/gestao/banco/",
            {"sql": "SELECT username, is_superuser FROM auth_user ORDER BY username"},
        )
        self.assertEqual(resp.status_code, 200)
        r = resp.context["resultado"]
        self.assertEqual(r["colunas"], ["username", "is_superuser"])
        self.assertEqual(r["linhas"], [["admin", "True"], ["julgador", "False"]])

    def test_percentual_no_like_funciona(self):
        r = banco.executar_consulta("SELECT count(*) FROM auth_user WHERE username LIKE 'adm%'")
        self.assertEqual(r["linhas"], [["1"]])

    def test_escrita_disfarcada_de_leitura_e_barrada(self):
        """Passa na validação por começar com WITH/EXPLAIN, mas a transação é READ ONLY."""
        for sql in (
            "WITH x AS (DELETE FROM auth_user RETURNING id) SELECT count(*) FROM x",
            "EXPLAIN ANALYZE DELETE FROM auth_user",
            "SELECT set_config('transaction_read_only', 'off', true)",
        ):
            resp = self.client.post("/gestao/banco/", {"sql": sql})
            self.assertEqual(resp.status_code, 200)
            self.assertIn("erro", resp.context, sql)
        self.assertEqual(User.objects.count(), 2)

    def test_banco_continua_gravavel_depois_da_consulta(self):
        banco.executar_consulta("SELECT 1")
        User.objects.create_user(username="depois", password="x")
        self.assertEqual(User.objects.count(), 3)

    def test_erro_de_sql_aparece_na_tela(self):
        resp = self.client.post("/gestao/banco/", {"sql": "SELECT * FROM tabela_que_nao_existe"})
        self.assertEqual(resp.status_code, 200)
        self.assertIn("tabela_que_nao_existe", resp.context["erro"])

    def test_corte_no_limite(self):
        r = banco.executar_consulta("SELECT generate_series(1, 50)", limite=10)
        self.assertEqual(len(r["linhas"]), 10)
        self.assertTrue(r["cortado"])

    def test_csv(self):
        resp = self.client.post(
            "/gestao/banco/",
            {"sql": "SELECT username, last_login FROM auth_user ORDER BY username", "formato": "csv"},
        )
        self.assertEqual(resp["Content-Type"], "text/csv; charset=utf-8")
        self.assertIn("attachment", resp["Content-Disposition"])
        linhas = resp.content.decode("utf-8-sig").splitlines()
        self.assertEqual(linhas[0], "username,last_login")
        self.assertTrue(linhas[1].startswith("admin,"))


@SO_POSTGRES
class ExportacaoTest(BaseBancoTest):
    def setUp(self):
        super().setUp()
        self.processo = Processo.objects.create(
            user=self.comum, pa="PA-001/2025", recorrente="FULANO; COM\tTAB E\nQUEBRA"
        )
        self.vetor = [round(i / 1000, 3) for i in range(384)]
        DocumentoNormativo.objects.create(
            nome_arquivo="ctb.pdf", pagina_inicio=1, texto="Art. 281", embedding=self.vetor
        )

    def _exportar(self):
        resp = self.client.post("/gestao/banco/exportar/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Content-Type"], "application/zip")
        return io.BytesIO(b"".join(resp.streaming_content))

    def test_zip_tem_manifesto_e_tabelas(self):
        zf = zipfile.ZipFile(self._exportar())
        manifesto = json.loads(zf.read("manifest.json"))
        self.assertEqual(manifesto["formato"], banco.FORMATO)
        por_nome = {t["nome"]: t for t in manifesto["tabelas"]}
        self.assertEqual(por_nome["auth_user"]["linhas"], 2)
        self.assertEqual(por_nome["pareceres_documentonormativo"]["linhas"], 1)
        self.assertIn("tabelas/pareceres_processo.copy", zf.namelist())
        self.assertTrue(any(m.startswith("pareceres.") for m in manifesto["migrations"]))

    def test_sessoes_nao_sao_exportadas(self):
        zf = zipfile.ZipFile(self._exportar())
        manifesto = json.loads(zf.read("manifest.json"))
        sessao = next(t for t in manifesto["tabelas"] if t["nome"] == "django_session")
        self.assertFalse(sessao["dados"])
        self.assertNotIn("tabelas/django_session.copy", zf.namelist())

    def test_ida_e_volta_preserva_os_dados(self):
        arquivo = self._exportar()
        migrations_antes = self._migrations()

        # Estraga o banco: apaga e cria coisa que não estava na exportação.
        DocumentoNormativo.objects.all().delete()
        Processo.objects.all().delete()
        User.objects.create_user(username="intruso", password="x")

        resultado = banco.carregar_zip(arquivo)

        for item in resultado:
            self.assertEqual(item["esperadas"], item["carregadas"], item["nome"])
        self.assertEqual(
            sorted(User.objects.values_list("username", flat=True)), ["admin", "julgador"]
        )
        processo = Processo.objects.get(pk=self.processo.pk)
        self.assertEqual(processo.recorrente, "FULANO; COM\tTAB E\nQUEBRA")
        self.assertEqual(processo.user_id, self.comum.pk)
        norma = DocumentoNormativo.objects.get()
        self.assertEqual(len(norma.embedding), 384)
        self.assertAlmostEqual(float(norma.embedding[383]), self.vetor[383], places=5)
        self.assertEqual(self._migrations(), migrations_antes)

        # Sequência reposicionada: criar registro novo não colide com id existente.
        novo = Processo.objects.create(user=self.comum, pa="PA-002/2025")
        self.assertGreater(novo.pk, self.processo.pk)

    def test_carga_recusa_arquivo_estranho(self):
        lixo = io.BytesIO()
        with zipfile.ZipFile(lixo, "w") as zf:
            zf.writestr("qualquer.txt", "x")
        with self.assertRaises(banco.CargaInvalida):
            banco.carregar_zip(lixo)

    def test_carga_recusa_esquema_diferente(self):
        arquivo = self._exportar()
        manifesto = banco.ler_manifesto(arquivo)
        for t in manifesto["tabelas"]:
            if t["nome"] == "auth_user":
                t["colunas"].append("coluna_que_nao_existe")
        problemas = banco.conferir_carga(manifesto)["problemas"]
        self.assertEqual(len(problemas), 1)
        self.assertIn("coluna_que_nao_existe", problemas[0])

    @staticmethod
    def _migrations():
        with connection.cursor() as cur:
            cur.execute("SELECT count(*) FROM django_migrations")
            return cur.fetchone()[0]
