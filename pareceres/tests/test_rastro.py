"""Rastro de depuração da IA: só grava com a chave ligada, expira e só superusuário vê."""

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.utils import timezone

from core.models import UserProfile
from pareceres.integrations.anthropic import AnthropicClient
from pareceres.integrations.gemini import GeminiClient
from pareceres.models import Processo, RastroIA
from pareceres.services import rastro


def _resposta_anthropic(texto="RESPOSTA", pensamento=None):
    blocos = []
    if pensamento:
        blocos.append(SimpleNamespace(type="thinking", thinking=pensamento))
    blocos.append(SimpleNamespace(type="text", text=texto))
    return SimpleNamespace(
        content=blocos, stop_reason="end_turn",
        usage=SimpleNamespace(input_tokens=10, output_tokens=5),
    )


def _cliente_anthropic(create):
    c = AnthropicClient.__new__(AnthropicClient)
    c.api_key = "x"
    c.client = MagicMock()
    c.client.messages.create = create
    c.client.with_options.return_value = c.client
    return c


class Base(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("tester", "t@example.com", "x")
        self.perfil, _ = UserProfile.objects.get_or_create(user=self.user)
        self.processo = Processo.objects.create(user=self.user)

    def ligar(self, raciocinio=False):
        self.perfil.rastro_ia = True
        self.perfil.rastro_ia_raciocinio = raciocinio
        self.perfil.save()
        self.processo.refresh_from_db()


class GravacaoTest(Base):
    def test_desligado_nao_grava_e_nao_muda_a_chamada(self):
        create = MagicMock(return_value=_resposta_anthropic())
        texto = _cliente_anthropic(create).generate_text(
            self.processo, "DADOS", system_prompt="REGRAS", temperature=0.3, fase_label="Parecer F5")
        self.assertEqual(texto, "RESPOSTA")
        self.assertEqual(RastroIA.objects.count(), 0)
        kwargs = create.call_args.kwargs
        self.assertEqual(kwargs["temperature"], 0.3)
        self.assertNotIn("thinking", kwargs)

    def test_ligado_grava_prompt_e_resposta_sem_mudar_a_chamada(self):
        self.ligar()
        create = MagicMock(return_value=_resposta_anthropic())
        _cliente_anthropic(create).generate_text(
            self.processo, "DADOS", system_prompt="REGRAS", max_tokens=8192,
            temperature=0.3, fase_label="Parecer F5")
        r = RastroIA.objects.get()
        self.assertEqual((r.etapa, r.provider), ("Parecer F5", "Anthropic"))
        self.assertEqual((r.prompt_sistema, r.prompt_usuario, r.resposta), ("REGRAS", "DADOS", "RESPOSTA"))
        self.assertEqual(r.raciocinio, "")
        kwargs = create.call_args.kwargs
        self.assertEqual((kwargs["temperature"], kwargs["max_tokens"]), (0.3, 8192))
        self.assertNotIn("thinking", kwargs)

    def test_raciocinio_ligado_pede_e_guarda_o_raciocinio(self):
        self.ligar(raciocinio=True)
        create = MagicMock(return_value=_resposta_anthropic("FINAL", pensamento="PENSEI"))
        texto = _cliente_anthropic(create).generate_text(
            self.processo, "DADOS", system_prompt="REGRAS", max_tokens=8192, temperature=0.3)
        self.assertEqual(texto, "FINAL")
        kwargs = create.call_args.kwargs
        self.assertEqual(kwargs["thinking"], {"type": "adaptive"})
        self.assertNotIn("temperature", kwargs)
        self.assertEqual(kwargs["max_tokens"], 16192)
        r = RastroIA.objects.get()
        self.assertEqual((r.raciocinio, r.resposta), ("PENSEI", "FINAL"))

    def test_raciocinio_que_falha_repete_a_chamada_normal(self):
        self.ligar(raciocinio=True)
        create = MagicMock(side_effect=[ValueError("400 thinking"), _resposta_anthropic("NORMAL")])
        texto = _cliente_anthropic(create).generate_text(
            self.processo, "DADOS", system_prompt="REGRAS", temperature=0.3, fase_label="Parecer F5")
        self.assertEqual(texto, "NORMAL")
        self.assertEqual(create.call_args.kwargs["temperature"], 0.3)
        self.assertNotIn("thinking", create.call_args.kwargs)
        etapas = list(RastroIA.objects.values_list("etapa", flat=True))
        self.assertEqual(etapas, ["Parecer F5 (raciocínio falhou)", "Parecer F5"])

    def test_erro_do_provedor_fica_no_rastro(self):
        self.ligar()
        create = MagicMock(side_effect=RuntimeError("caiu"))
        self.assertIsNone(_cliente_anthropic(create).generate_text(self.processo, "DADOS"))
        self.assertIn("caiu", RastroIA.objects.get().erro)

    def test_falha_ao_gravar_nao_derruba_a_chamada(self):
        self.ligar()
        create = MagicMock(return_value=_resposta_anthropic())
        with patch("pareceres.models.RastroIA.objects.create", side_effect=RuntimeError("banco")):
            self.assertEqual(_cliente_anthropic(create).generate_text(self.processo, "DADOS"), "RESPOSTA")

    def test_gemini_grava_e_so_pede_raciocinio_quando_ligado(self):
        parte = lambda t, pensamento=False: SimpleNamespace(text=t, thought=pensamento)
        resp = SimpleNamespace(
            text="SAIDA",
            candidates=[SimpleNamespace(
                finish_reason="STOP",
                content=SimpleNamespace(parts=[parte("PENSEI", True), parte("SAIDA")]))],
        )
        g = GeminiClient.__new__(GeminiClient)
        g.client = MagicMock()
        g.client.models.generate_content.return_value = resp
        arquivo = SimpleNamespace(name="files/abc")
        cfg = {"temperature": 0.1, "system_instruction": "REGRAS"}

        g.generate("gemini-2.5-flash", [arquivo, "PERGUNTA"], cfg, processo=self.processo, etapa="Extração F2")
        self.assertEqual(RastroIA.objects.count(), 0)
        self.assertEqual(g.client.models.generate_content.call_args.kwargs["config"], cfg)

        self.ligar()
        g.generate("gemini-2.5-flash", [arquivo, "PERGUNTA"], cfg, processo=self.processo, etapa="Extração F2")
        self.assertEqual(g.client.models.generate_content.call_args.kwargs["config"], cfg)
        r = RastroIA.objects.get()
        self.assertEqual((r.prompt_sistema, r.resposta, r.raciocinio), ("REGRAS", "SAIDA", "PENSEI"))
        self.assertIn("[arquivo anexado: files/abc]", r.prompt_usuario)
        self.assertIn("PERGUNTA", r.prompt_usuario)

        self.ligar(raciocinio=True)
        g.generate("gemini-2.5-flash", ["PERGUNTA"], cfg, processo=self.processo, etapa="Extração F2")
        enviado = g.client.models.generate_content.call_args.kwargs["config"]
        self.assertEqual(enviado["thinking_config"], {"include_thoughts": True})
        self.assertNotIn("thinking_config", cfg)

    def test_imagem_nao_e_guardada(self):
        conteudo = [
            {"type": "image", "source": {"type": "base64", "data": "AAAA" * 1000}},
            {"type": "text", "text": "PROMPT"},
        ]
        texto = rastro.descrever_conteudo(conteudo)
        self.assertEqual(texto, "[image anexado]\n\nPROMPT")

    def test_registro_vencido_e_apagado_na_proxima_gravacao(self):
        self.ligar()
        rastro.gravar(self.processo, "antiga", provider="RAG", usuario="q", resposta="r")
        RastroIA.objects.update(expira_em=timezone.now() - timedelta(days=1))
        rastro.gravar(self.processo, "nova", provider="RAG", usuario="q", resposta="r")
        self.assertEqual(list(RastroIA.objects.values_list("etapa", flat=True)), ["nova"])
        r = RastroIA.objects.get()
        self.assertAlmostEqual((r.expira_em - r.criado_em).days, rastro.DIAS_RETENCAO, delta=1)


class TelaTest(Base):
    def setUp(self):
        super().setUp()
        self.ligar()
        rastro.gravar(self.processo, "Parecer F5", provider="Anthropic", sistema="REGRAS-XYZ",
                      usuario="DADOS-XYZ", resposta="SAIDA-XYZ", raciocinio="PENSEI-XYZ")

    def test_usuario_comum_nao_ve(self):
        c = Client()
        c.force_login(self.user)
        for url in ("/gestao/rastro/", f"/gestao/rastro/{self.processo.id}/"):
            self.assertEqual(c.get(url).status_code, 403, url)

    def test_anonimo_nao_ve(self):
        self.assertNotEqual(Client().get(f"/gestao/rastro/{self.processo.id}/").status_code, 200)

    def test_superusuario_ve_lista_e_chamadas(self):
        admin = User.objects.create_superuser("adm", "a@example.com", "x")
        c = Client()
        c.force_login(admin)
        lista = c.get("/gestao/rastro/")
        self.assertContains(lista, f"Processo #{self.processo.id}")
        detalhe = c.get(f"/gestao/rastro/{self.processo.id}/")
        for trecho in ("REGRAS-XYZ", "DADOS-XYZ", "SAIDA-XYZ", "PENSEI-XYZ", "Parecer F5"):
            self.assertContains(detalhe, trecho)


class ChaveTest(Base):
    def test_superusuario_liga_pede_raciocinio_e_desliga(self):
        admin = User.objects.create_superuser("adm", "a@example.com", "x")
        c = Client()
        c.force_login(admin)
        url = f"/gestao/rastro/usuario/{self.user.id}/"
        self.assertContains(c.get("/gestao/rastro/"), "t@example.com")

        c.post(url, {"rastro": "1"})
        self.perfil.refresh_from_db()
        self.assertEqual((self.perfil.rastro_ia, self.perfil.rastro_ia_raciocinio), (True, False))
        c.post(url, {"rastro": "1", "raciocinio": "1"})
        self.perfil.refresh_from_db()
        self.assertEqual((self.perfil.rastro_ia, self.perfil.rastro_ia_raciocinio), (True, True))
        c.post(url, {})
        self.perfil.refresh_from_db()
        self.assertEqual((self.perfil.rastro_ia, self.perfil.rastro_ia_raciocinio), (False, False))

    def test_usuario_comum_nao_liga(self):
        c = Client()
        c.force_login(self.user)
        self.assertEqual(c.post(f"/gestao/rastro/usuario/{self.user.id}/", {"rastro": "1"}).status_code, 403)
        self.perfil.refresh_from_db()
        self.assertFalse(self.perfil.rastro_ia)
