from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.test import TestCase

from core.models import Indicacao
from core.services.indicacao import (
    converter_indicacao,
    obter_convite,
)
from pareceres.models import Processo


def _usuario(nome, processos=0, resolvidos=0):
    u = User.objects.create_user(username=nome, password="x")
    for _ in range(processos):
        Processo.objects.create(user=u)
    for i in range(resolvidos):
        Processo.objects.create(user=u, resultado_final="DEFERIDO" if i % 2 == 0 else "INDEFERIDO")
    return u


def _creditos(u):
    u.profile.refresh_from_db()
    return u.profile.credits


class ConverterIndicacaoTest(TestCase):
    def setUp(self):
        self.indicador = _usuario("indicador", resolvidos=2)
        self.convite = obter_convite(self.indicador)

    def test_conversao_concede_5_a_cada_lado(self):
        novo = _usuario("novo")
        conv = converter_indicacao(self.convite, novo)
        self.assertEqual(_creditos(self.indicador), 10)
        self.assertEqual(_creditos(novo), 10)
        self.assertEqual(conv.status, "convertido")
        self.assertEqual(conv.indicado, novo)
        self.assertIsNotNone(conv.converted_at)
        self.assertTrue(conv.creditos_indicador_concedidos)
        self.assertTrue(conv.creditos_indicado_concedidos)

    def test_repetir_conversao_nao_concede_de_novo(self):
        novo = _usuario("novo")
        converter_indicacao(self.convite, novo)
        converter_indicacao(self.convite, novo)
        self.assertEqual(_creditos(self.indicador), 10)
        self.assertEqual(_creditos(novo), 10)
        self.assertEqual(Indicacao.objects.filter(indicado=novo).count(), 1)

    def test_indicado_so_pode_ser_indicado_uma_vez(self):
        outro = _usuario("outro", resolvidos=2)
        convite2 = obter_convite(outro)
        novo = _usuario("novo")
        converter_indicacao(self.convite, novo)
        self.assertIsNone(converter_indicacao(convite2, novo))
        self.assertEqual(_creditos(outro), 5)
        self.assertEqual(_creditos(novo), 10)

    def test_indicacao_ilimitada_indicador_sempre_ganha(self):
        for i in range(15):
            conv = converter_indicacao(self.convite, _usuario(f"n{i}"))
            self.assertTrue(conv.creditos_indicador_concedidos)
        self.assertEqual(_creditos(self.indicador), 5 + 5 * 15)

    def test_autoindicacao_e_impedida(self):
        self.assertIsNone(converter_indicacao(self.convite, self.indicador))
        self.assertEqual(_creditos(self.indicador), 5)
        self.assertFalse(Indicacao.objects.filter(indicado=self.indicador).exists())

    def test_constraint_bloqueia_autoindicacao_e_par_duplicado(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Indicacao.objects.create(indicador=self.indicador, indicado=self.indicador, codigo="x")
        novo = _usuario("novo")
        Indicacao.objects.create(indicador=self.indicador, indicado=novo, codigo="x")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Indicacao.objects.create(indicador=self.indicador, indicado=novo, codigo="x")


class ConviteTest(TestCase):
    def test_sem_2_resolvidos_nao_ha_convite(self):
        # criados e em andamento não contam; 1 resolvido ainda não basta
        self.assertIsNone(obter_convite(_usuario("a", processos=5, resolvidos=1)))
        self.assertIsNotNone(obter_convite(_usuario("b", resolvidos=2)))

    def test_nao_conhecido_nao_conta_como_resolvido(self):
        u = _usuario("a", resolvidos=1)
        Processo.objects.create(user=u, resultado_final="NAO_CONHECIDO")
        self.assertIsNone(obter_convite(u))

    def test_convite_e_estavel(self):
        u = _usuario("a", resolvidos=2)
        self.assertEqual(obter_convite(u).pk, obter_convite(u).pk)


from django.test import Client  # noqa: E402

from core.middleware_indicacao import COOKIE_REF  # noqa: E402


class CapturaRefTest(TestCase):
    def setUp(self):
        self.indicador = _usuario("indicador", resolvidos=2)
        self.convite = obter_convite(self.indicador)
        self.client = Client()

    def _cadastra_e_entra(self, nome="novo", ref=None):
        novo = _usuario(nome)
        if ref is not None:
            self.client.cookies[COOKIE_REF] = ref
        self.client.force_login(novo)
        self.client.get("/app/")
        return novo

    def test_ref_na_landing_grava_cookie(self):
        r = self.client.get("/", {"ref": self.convite.codigo})
        self.assertEqual(r.cookies[COOKIE_REF].value, self.convite.codigo)

    def test_link_curto_grava_cookie_e_redireciona(self):
        r = self.client.get(f"/convite/{self.convite.codigo}/")
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r.cookies[COOKIE_REF].value, self.convite.codigo)

    def test_ref_malformado_nao_grava_cookie(self):
        r = self.client.get("/", {"ref": "<script>"})
        self.assertNotIn(COOKIE_REF, r.cookies)

    def test_visitante_com_ref_valido_converte_uma_vez(self):
        novo = self._cadastra_e_entra(ref=self.convite.codigo)
        self.assertEqual(_creditos(novo), 10)
        self.assertEqual(_creditos(self.indicador), 10)
        # nova requisição não repete (cookie é consumido)
        self.client.get("/app/")
        self.assertEqual(_creditos(novo), 10)
        self.assertEqual(_creditos(self.indicador), 10)
        self.assertEqual(Indicacao.objects.filter(indicado=novo).count(), 1)

    def test_ref_invalido_nao_quebra_e_nao_concede(self):
        novo = self._cadastra_e_entra(ref="naoexiste")
        self.assertEqual(_creditos(novo), 5)
        self.assertEqual(_creditos(self.indicador), 5)

    def test_ref_proprio_nao_concede(self):
        self.client.cookies[COOKIE_REF] = self.convite.codigo
        self.client.force_login(self.indicador)
        r = self.client.get("/app/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(_creditos(self.indicador), 5)

    def test_sem_ref_cadastro_normal(self):
        novo = self._cadastra_e_entra()
        self.assertEqual(_creditos(novo), 5)
        self.assertFalse(Indicacao.objects.filter(indicado=novo).exists())

    def test_usuario_antigo_nao_converte(self):
        from datetime import timedelta
        from django.utils import timezone
        velho = _usuario("velho")
        User.objects.filter(pk=velho.pk).update(date_joined=timezone.now() - timedelta(days=30))
        self.client.cookies[COOKIE_REF] = self.convite.codigo
        self.client.force_login(velho)
        self.client.get("/app/")
        self.assertEqual(_creditos(velho), 5)
        self.assertEqual(_creditos(self.indicador), 5)


class ApiIndicacaoTest(TestCase):
    def test_bloqueada_com_menos_de_2_resolvidos(self):
        u = _usuario("a", processos=5, resolvidos=1)
        self.client.force_login(u)
        d = self.client.get("/api/indicacao/").json()
        self.assertFalse(d["desbloqueado"])
        self.assertEqual(d["faltam"], 1)
        self.assertIsNone(d["link"])
        self.assertFalse(Indicacao.objects.filter(indicador=u).exists())

    def test_libera_link_com_2_resolvidos(self):
        u = _usuario("a", resolvidos=2)
        self.client.force_login(u)
        d = self.client.get("/api/indicacao/").json()
        self.assertTrue(d["desbloqueado"])
        self.assertIn("/convite/", d["link"])
        self.assertEqual(d["link"], self.client.get("/api/indicacao/").json()["link"])
