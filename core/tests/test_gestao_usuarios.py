"""Dashboard de gestão de negócio (/gestao/usuarios/)."""

from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.utils import timezone

from core.models import Indicacao, Subscription
from core.services import gestao_usuarios as g
from pareceres.models import AuditLog, Processo

URL = "/gestao/usuarios/"


class GestaoUsuariosTest(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user("admin", password="x", is_superuser=True)
        self.comum = User.objects.create_user("comum", password="x")
        self.tester = User.objects.create_user("tester1", password="x", email="t1@ex.com",
                                               first_name="Ana", last_name="Teste")
        self.vazio = User.objects.create_user("tester2", password="x")
        Processo.objects.create(user=self.tester)
        self.pagante = User.objects.create_user("pagante", password="x", email="p@ex.com")
        self.pagante.profile.is_pro = True
        self.pagante.profile.save()
        agora = timezone.now()
        Subscription.objects.create(
            user=self.pagante, plano="pro_sem", creditos_base=480,
            data_inicio=agora, data_expiracao=agora + timedelta(days=100),
        )
        self.canc = User.objects.create_user("cancelado", password="x")
        self.canc.profile.subscription_status = "canceled"
        self.canc.profile.save()
        Indicacao.objects.create(indicador=self.tester, codigo="abc")
        Indicacao.objects.create(
            indicador=self.tester, indicado=self.vazio, codigo="abc",
            status=Indicacao.STATUS_CONVERTIDO, converted_at=agora,
        )
        AuditLog.objects.create(categoria="ia_request", fase="parecer",
                                model_name="m1", latency_ms=2000)
        AuditLog.objects.create(categoria="ia_request", fase="parecer",
                                model_name="m1", latency_ms=4000)

    def test_anonimo_redireciona_e_comum_recebe_403(self):
        self.assertEqual(Client().get(URL).status_code, 302)
        c = Client(); c.login(username="comum", password="x")
        self.assertEqual(c.get(URL).status_code, 403)

    def test_can_view_global_stats_acessa(self):
        self.comum.profile.can_view_global_stats = True
        self.comum.profile.save()
        c = Client(); c.login(username="comum", password="x")
        self.assertEqual(c.get(URL).status_code, 200)

    def test_renderiza_blocos(self):
        c = Client(); c.login(username="admin", password="x")
        r = c.get(URL)
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        for trecho in ["Visão da empresa", "Testadores", "Ticket médio (mensal)",
                       "Onboarding", "Convidados que se cadastraram",
                       "Testers (trial)", "Ana Teste", "Pagantes", "Funil de onboarding",
                       "Indicações", "Tempo médio de geração", "Profissional (semestral)",
                       "R$ 487,00", "3,0s"]:
            self.assertIn(trecho, html)
        self.assertNotIn("admin", [t["nome"] for t in r.context["testers"]])  # superusuário fora

    def test_filtros_de_testers(self):
        c = Client(); c.login(username="admin", password="x")
        r = c.get(URL, {"q": "Ana"})
        self.assertEqual([t["nome"] for t in r.context["testers"]], ["Ana Teste"])
        r = c.get(URL, {"situacao": "sem_processo"})
        nomes = [t["nome"] for t in r.context["testers"]]
        self.assertIn("tester2", nomes)
        self.assertNotIn("Ana Teste", nomes)

    def test_servicos(self):
        p = g.pagantes()
        self.assertEqual(p["ativos"], 1)
        self.assertEqual(p["mrr"], Decimal("2922") / 6)
        self.assertEqual(len(p["cancelados"]), 1)
        ind = g.indicacoes()
        self.assertEqual(ind["convertidas"], 1)
        self.assertEqual(ind["ranking"][0]["nome"], "Ana Teste")
        self.assertEqual(g.latencia()["media_s"], 3.0)
        f = g.funil()
        self.assertEqual(f["etapas"][0]["n"], 0)
        self.assertEqual(f["etapas"][-1]["titulo"], "Completou as 5 missões")

    def test_saude_produto(self):
        proc = Processo.objects.get(user=self.tester)
        AuditLog.objects.create(categoria="fase", fase="parecer_gerado",
                                user=self.tester, processo=proc)
        s = g.saude_produto()
        self.assertGreaterEqual(s["ativos_7d"], 1)
        self.assertEqual(s["pareceres_7d"], 1)
        etapas = {e["titulo"]: e["n"] for e in s["funil"]}
        self.assertEqual(etapas["Cadastraram"], 5)            # 5 não-superusuários
        self.assertEqual(etapas["Criaram o 1º processo"], 1)  # só o tester tem processo
        self.assertEqual(etapas["Geraram o 1º parecer"], 1)
        self.assertGreaterEqual(etapas["Ativos nos últimos 7 dias"], 1)

    def test_atividade_usuarios(self):
        proc = Processo.objects.get(user=self.tester)
        AuditLog.objects.create(categoria="fase", fase="parecer_gerado",
                                user=self.tester, processo=proc)
        AuditLog.objects.create(categoria="decisao", fase="admissibilidade_confirmada",
                                user=self.tester, processo=proc)
        AuditLog.objects.create(categoria="credito", fase="credito_consumido",
                                user=self.tester, processo=proc)
        AuditLog.objects.create(categoria="ia_request", fase="parecer", user=self.tester,
                                processo=proc, input_tokens=100, output_tokens=50)
        linhas = g.atividade_usuarios()
        self.assertIn("admin", [l["nome"] for l in linhas])  # inclui superusuário (todos)
        row = next(l for l in linhas if l["id"] == self.tester.id)
        self.assertEqual(row["situacao"], "Testador")
        self.assertEqual(row["processos"], 1)
        self.assertEqual(row["pareceres"], 1)
        self.assertEqual(row["decisoes"], 1)
        self.assertEqual(row["creditos_consumidos"], 1)
        self.assertEqual(row["ia_chamadas"], 1)
        self.assertEqual(row["ia_tokens"], 150)
        self.assertFalse(row["frio"])  # atividade registrada agora
        self.assertEqual([l["nome"] for l in g.atividade_usuarios("Ana")], ["Ana Teste"])
        # onboarding por usuário
        self.assertEqual(row["missoes_total"], 5)
        self.assertFalse(row["tour"])
        self.tester.profile.has_seen_tour = True
        self.tester.profile.guia_concluido = True
        self.tester.profile.save()
        row2 = next(l for l in g.atividade_usuarios() if l["id"] == self.tester.id)
        self.assertTrue(row2["tour"])
        self.assertTrue(row2["guia"])

    def test_detalhe_usuario_e_view(self):
        proc = Processo.objects.get(user=self.tester)
        AuditLog.objects.create(categoria="fase", fase="parecer_gerado",
                                user=self.tester, processo=proc)
        d = g.detalhe_usuario(self.tester.id)
        self.assertEqual(d["user"]["nome"], "Ana Teste")
        self.assertEqual(d["kpis"]["processos"], 1)
        self.assertEqual(d["kpis"]["pareceres"], 1)
        self.assertEqual(len(d["onboarding"]["missoes"]), 5)
        self.assertEqual(d["onboarding"]["total"], 5)
        self.assertIsNone(g.detalhe_usuario(99999999))

        url = f"/gestao/usuarios/{self.tester.id}/"
        c = Client(); c.login(username="admin", password="x")
        r = c.get(url)
        self.assertEqual(r.status_code, 200)
        self.assertIn("Ana Teste", r.content.decode())
        self.assertEqual(c.get("/gestao/usuarios/99999999/").status_code, 404)
        c2 = Client(); c2.login(username="comum", password="x")
        self.assertEqual(c2.get(url).status_code, 403)
        self.assertEqual(Client().get(url).status_code, 302)

    def test_visao_empresa(self):
        e = g.visao_empresa()
        self.assertEqual(e["total_usuarios"], 5)      # 5 não-superusuários
        self.assertEqual(e["testadores"], 4)          # pagante (PRO) fora
        self.assertEqual(e["converteram"], 1)
        self.assertEqual(e["taxa_conversao"], 20)     # 1 de 5
        self.assertEqual(e["assinantes_ativos"], 1)
        self.assertEqual(e["ticket_medio"], Decimal("2922") / 6)  # 487,00
        self.assertEqual(e["convidados_cadastrados"], 1)
        self.assertEqual(e["tempo_ate_cliente_dias"], 0.0)        # cadastro e assinatura no mesmo instante
        self.assertEqual(len(e["onboard_etapas"]), 3)            # tour, guia, missões
        titulos = [et["titulo"] for et in e["onboard_etapas"]]
        self.assertIn("Concluiu o guia (simulação)", titulos)
        self.assertEqual([et["n"] for et in e["onboard_etapas"]], [0, 0, 0])
        # marcar etapas de um usuário move só os contadores certos
        self.tester.profile.has_seen_tour = True
        self.tester.profile.guia_concluido = True
        self.tester.profile.save()
        e2 = g.visao_empresa()
        self.assertEqual(e2["onboard_etapas"][0]["n"], 1)  # tour
        self.assertEqual(e2["onboard_etapas"][1]["n"], 1)  # guia
