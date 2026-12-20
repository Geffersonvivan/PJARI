from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.test import TestCase

from core.models import Indicacao
from core.services.indicacao import (
    converter_indicacao,
    obter_convite,
)
from pareceres.models import Processo


def _usuario(nome, processos=0, resolvidos=0):
    u = User.objects.create_user(username=nome, password="x")
    u.profile.guia_visto = True  # evita o auto-abrir do guia ao acessar /app/
    u.profile.save(update_fields=["guia_visto"])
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


class ConviteLandingTest(TestCase):
    """A landing mostra quem convidou + o bônus quando chega um código válido."""

    def setUp(self):
        self.indicador = _usuario("peterson", resolvidos=2)
        self.indicador.first_name = "Peterson"
        self.indicador.save()
        self.convite = obter_convite(self.indicador)

    def test_ref_valido_mostra_nome_e_bonus(self):
        resp = self.client.get(reverse("landing"), {"ref": self.convite.codigo})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Peterson")
        self.assertContains(resp, "+5 créditos")

    def test_sem_ref_nao_mostra_convite(self):
        resp = self.client.get(reverse("landing"))
        self.assertNotContains(resp, "convidou você para o P-JARI")

    def test_ref_invalido_nao_mostra_convite(self):
        resp = self.client.get(reverse("landing"), {"ref": "naoexiste"})
        self.assertNotContains(resp, "convidou você para o P-JARI")

    def test_convite_view_grava_cookie_e_landing_le_do_cookie(self):
        resp = self.client.get(reverse("convite", args=[self.convite.codigo]))
        self.assertEqual(resp.status_code, 302)
        self.assertIn("pjari_ref", resp.cookies)
        resp2 = self.client.get(reverse("landing"))
        self.assertContains(resp2, "Peterson")


class BoasVindasBannerTest(TestCase):
    """O convidado recém-convertido vê o banner de boas-vindas uma única vez."""

    def setUp(self):
        self.indicador = _usuario("ind", resolvidos=2)
        self.convite = obter_convite(self.indicador)
        self.novo = _usuario("convidado")

    def test_banner_aparece_uma_vez_apos_conversao(self):
        self.client.force_login(self.novo)
        self.client.cookies["pjari_ref"] = self.convite.codigo
        resp = self.client.get(reverse("pareceres:home"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "boas-vindas pela indicação")
        self.assertEqual(_creditos(self.novo), 10)
        self.assertEqual(_creditos(self.indicador), 10)
        # segunda visita: cookie já consumido, flag já exibida -> sem banner
        resp2 = self.client.get(reverse("pareceres:home"))
        self.assertNotContains(resp2, "boas-vindas pela indicação")

    def test_sem_cookie_nao_mostra_banner(self):
        self.client.force_login(self.novo)
        resp = self.client.get(reverse("pareceres:home"))
        self.assertNotContains(resp, "boas-vindas pela indicação")


class AvisoIndicadorTest(TestCase):
    """O indicador é avisado na home quando ganha créditos por novos cadastros."""

    def setUp(self):
        self.indicador = _usuario("ind", resolvidos=2)
        self.convite = obter_convite(self.indicador)

    def test_banner_aparece_uma_vez_apos_conversao(self):
        ana = _usuario("ana"); ana.first_name = "Ana"; ana.save()
        converter_indicacao(self.convite, ana)
        self.client.force_login(self.indicador)
        resp = self.client.get(reverse("pareceres:home"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "se cadastrou pelo seu link")
        self.assertContains(resp, "Ana")
        self.assertContains(resp, "+5 créditos")
        # segunda visita: já avisado -> sem banner
        resp2 = self.client.get(reverse("pareceres:home"))
        self.assertNotContains(resp2, "se cadastrou pelo seu link")

    def test_multiplas_conversoes_acumulam_no_banner(self):
        converter_indicacao(self.convite, _usuario("a"))
        converter_indicacao(self.convite, _usuario("b"))
        self.client.force_login(self.indicador)
        resp = self.client.get(reverse("pareceres:home"))
        self.assertContains(resp, "2 pessoas")
        self.assertContains(resp, "+10 créditos")
        self.assertNotContains(self.client.get(reverse("pareceres:home")), "se cadastrou pelo seu link")

    def test_sem_conversao_nova_sem_banner(self):
        self.client.force_login(self.indicador)
        self.assertNotContains(self.client.get(reverse("pareceres:home")), "se cadastrou pelo seu link")

    def test_servico_marca_como_avisado_e_nao_repete(self):
        from core.services.indicacao import avisos_indicador_pendentes
        converter_indicacao(self.convite, _usuario("a"))
        aviso = avisos_indicador_pendentes(self.indicador)
        self.assertEqual(aviso["quantidade"], 1)
        self.assertEqual(aviso["creditos"], 5)
        self.assertIsNone(avisos_indicador_pendentes(self.indicador))

    def test_conversao_antiga_ja_avisada_nao_reaparece(self):
        from core.services.indicacao import avisos_indicador_pendentes
        conv = converter_indicacao(self.convite, _usuario("a"))
        Indicacao.objects.filter(pk=conv.pk).update(indicador_avisado=True)
        self.assertIsNone(avisos_indicador_pendentes(self.indicador))


class ExtratoIndicacaoTest(TestCase):
    def test_lista_quem_se_cadastrou_e_total_de_creditos(self):
        from core.services.indicacao import (
            converter_indicacao,
            extrato_indicacoes,
            obter_convite,
        )

        indicador = _usuario("ind", resolvidos=2)
        convite = obter_convite(indicador)
        ana = _usuario("colega_ana"); ana.first_name = "Ana"; ana.save()
        bruno = _usuario("colega_bruno"); bruno.first_name = "Bruno"; bruno.save()
        converter_indicacao(convite, ana)
        converter_indicacao(convite, bruno)

        ext = extrato_indicacoes(indicador)
        self.assertEqual(len(ext["itens"]), 2)
        self.assertEqual(ext["total_creditos"], 10)
        self.assertEqual({i["nome"] for i in ext["itens"]}, {"Ana", "Bruno"})
        self.assertTrue(all(i["creditos"] == 5 and i["data"] for i in ext["itens"]))

    def test_sem_conversoes_extrato_vazio(self):
        from core.services.indicacao import extrato_indicacoes

        ext = extrato_indicacoes(_usuario("sozinho"))
        self.assertEqual(ext["itens"], [])
        self.assertEqual(ext["total_creditos"], 0)
