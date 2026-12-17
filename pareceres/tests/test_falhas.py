"""Nada falha em silêncio: busca indisponível, falha de etapa e indeferimento resumido."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.contrib.auth.models import User
from django.core import mail
from django.core.cache import cache
from django.test import Client, SimpleTestCase, TestCase, override_settings

from pareceres import tasks
from pareceres.estado import FaseProcesso
from pareceres.models import Admissibilidade, AnaliseTese, CacheTese, Parecer, Processo
from pareceres.prompts.phase_5 import INSTRUCAO_TESES_RESUMIDAS
from pareceres.services import ServiceResult, service_parecer, service_teses
from pareceres.services.falhas import (
    MSG_BASE_NORMATIVA_FORA,
    falha_atual,
    limpar_falha,
    registrar_falha,
    resultado_util,
)

NORMA_OK = "**CTB (p.10, relevância 80%)**\nArt. 281. A autoridade de trânsito..."
PARECER_OK = (
    "**PARECER JARI**\n\n**TESES DEFENSIVAS**\n\nResumo das teses.\n\n"
    "**PRESCRIÇÃO E DECADÊNCIA**\n\nNada.\n\n**MATERIALIDADE**\n\n" + "Texto do parecer. " * 30
)


class ResultadoUtilTest(SimpleTestCase):
    def test_frases_de_indisponibilidade_nao_sao_resultado(self):
        for frase in (
            "",
            None,
            "   ",
            "Erro na busca de fundamentação normativa.",
            "Nenhum normativo indexado na base local.",
            "Pesquisa jurisprudencial indisponível (serviço não configurado).",
            "Pesquisa jurisprudencial indisponível (erro na consulta).",
            "Vertex AI indisponível.",
            "Perplexity indisponível.",
        ):
            self.assertFalse(resultado_util(frase), frase)

    def test_texto_de_norma_e_resultado(self):
        self.assertTrue(resultado_util(NORMA_OK))

    def test_cliente_sem_chave_devolve_frase_reconhecida(self):
        """Se o texto do cliente mudar, este teste avisa antes da produção."""
        from pareceres.integrations.perplexity import PerplexityClient

        with patch.dict("os.environ", {"PERPLEXITY_API_KEY": ""}):
            self.assertFalse(resultado_util(PerplexityClient().search_tese(None, "tese")))


# Os testes não dependem de Redis: o registro de falha usa o cache do Django.
CACHE_EM_MEMORIA = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}


@override_settings(CACHES=CACHE_EM_MEMORIA)
class _Base(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(username="julgador", password="x")
        self.processo = Processo.objects.create(
            user=self.user, pa="PA-1", recorrente="Fulano", fase=FaseProcesso.TESE
        )
        self.adm = Admissibilidade.objects.create(
            processo=self.processo, is_tempestivo=True, texto_resultado="ok"
        )
        self.t1 = AnaliseTese.objects.create(processo=self.processo, ordem=1, titulo="Falta de notificação")
        self.t2 = AnaliseTese.objects.create(processo=self.processo, ordem=2, titulo="Sem laudo do INMETRO")


class AnaliseTesesSemBaseTest(_Base):
    def _rodar(self, norma, juris):
        gemini = MagicMock()
        gemini.generate.return_value = (SimpleNamespace(text="**Tese 1 – Síntese da alegação:** a"), "m")
        with patch("pareceres.integrations.vertex.VertexRAGClient") as v, \
             patch("pareceres.integrations.perplexity.PerplexityClient") as p, \
             patch("pareceres.integrations.gemini.GeminiClient", return_value=gemini), \
             patch("django.db.close_old_connections"):  # fecharia a conexão do TestCase
            v.return_value.search.return_value = norma
            p.return_value.search_tese.return_value = juris
            return service_teses.execute_analise(self.processo), gemini

    def test_base_normativa_fora_nao_analisa(self):
        result, gemini = self._rodar("Erro na busca de fundamentação normativa.", "Jurisprudência X")
        self.assertFalse(result.ok)
        self.assertEqual(result.erro, MSG_BASE_NORMATIVA_FORA)
        gemini.generate.assert_not_called()
        self.processo.refresh_from_db()
        self.assertEqual(self.processo.fase, FaseProcesso.TESE)

    def test_frase_de_indisponibilidade_nao_vai_para_o_cache(self):
        self._rodar("Erro na busca de fundamentação normativa.",
                    "Pesquisa jurisprudencial indisponível (erro na consulta).")
        self.assertEqual(CacheTese.objects.count(), 0)

    def test_sem_jurisprudencia_analisa_e_nao_grava_a_frase(self):
        result, gemini = self._rodar(NORMA_OK, "Pesquisa jurisprudencial indisponível (erro na consulta).")
        self.assertTrue(result.ok, result.erro)
        self.assertIn("Não disponível", gemini.generate.call_args.kwargs["contents"][0]["parts"][0]["text"])
        self.t1.refresh_from_db()
        self.assertEqual(self.t1.perplexity_resultado, "")
        self.assertEqual(self.t1.vertex_resultado, NORMA_OK)
        self.processo.refresh_from_db()
        self.assertEqual(self.processo.fase, FaseProcesso.TESE_AGUARDANDO)

    def test_cache_antigo_com_frase_de_erro_e_ignorado(self):
        result, _ = self._rodar("Erro na busca de fundamentação normativa.", "J")
        self.assertFalse(result.ok)
        # Simula entrada antiga envenenada com a mesma chave e uma busca que agora funciona.
        import hashlib

        texto = "\n".join(f"Tese {t.ordem}: {t.titulo}" for t in (self.t1, self.t2))
        chave = "tese_" + hashlib.sha256(texto[:500].encode()).hexdigest()[:16]
        CacheTese.objects.update_or_create(
            cache_key=chave,
            defaults={
                "vertex_resultado": "Erro na busca de fundamentação normativa.",
                "perplexity_resultado": "J",
            },
        )
        result, _ = self._rodar(NORMA_OK, "J")
        self.assertTrue(result.ok, result.erro)
        self.assertEqual(CacheTese.objects.get(cache_key=chave).vertex_resultado, NORMA_OK)


class ParecerTest(_Base):
    def setUp(self):
        super().setUp()
        self.processo.fase = FaseProcesso.PARECER
        self.processo.save()
        for t in (self.t1, self.t2):
            t.vertex_resultado = NORMA_OK
            t.perplexity_resultado = "J"
            t.fundamentacao = "análise"
            t.acolhida = False
            t.save()

    def _rodar(self, norma=NORMA_OK):
        cliente = MagicMock()
        cliente.generate_text.return_value = PARECER_OK
        with patch("pareceres.integrations.anthropic.AnthropicClient", return_value=cliente), \
             patch("pareceres.integrations.vertex.VertexRAGClient") as v, \
             patch("pareceres.integrations.perplexity.PerplexityClient") as p:
            v.return_value.search.return_value = norma
            p.return_value.search_tese.return_value = "J"
            result = service_parecer.execute(self.processo)
        return result, cliente

    def _prompt(self, cliente):
        return cliente.generate_text.call_args.args[1]

    def test_indeferido_pede_teses_resumidas(self):
        result, cliente = self._rodar()
        self.assertTrue(result.ok, result.erro)
        self.assertIn(INSTRUCAO_TESES_RESUMIDAS, self._prompt(cliente))
        self.processo.refresh_from_db()
        self.assertEqual(self.processo.resultado_final, "INDEFERIDO")
        self.assertEqual(self.processo.fase, FaseProcesso.AUDITORIA)

    def test_deferido_por_tese_acolhida_mantem_analise_por_tese(self):
        self.t2.acolhida = True
        self.t2.save()
        result, cliente = self._rodar()
        self.assertTrue(result.ok, result.erro)
        self.assertNotIn("FORMA RESUMIDA (INDEFERIMENTO)", self._prompt(cliente))
        self.processo.refresh_from_db()
        self.assertEqual(self.processo.resultado_final, "DEFERIDO")

    def test_prompt_leva_a_analise_de_todas_as_teses_e_a_decisao_de_cada_uma(self):
        self.t1.fundamentacao = "ANALISE-DA-TESE-UM"
        self.t1.save()
        self.t2.fundamentacao = "ANALISE-DA-TESE-DOIS"
        self.t2.acolhida = True
        self.t2.save()
        result, cliente = self._rodar()
        self.assertTrue(result.ok, result.erro)
        prompt = self._prompt(cliente)
        self.assertIn("ANALISE-DA-TESE-UM", prompt)
        self.assertIn("ANALISE-DA-TESE-DOIS", prompt)
        self.assertIn("- Tese 1 (Falta de notificação): NÃO ACOLHIDA", prompt)
        self.assertIn("- Tese 2 (Sem laudo do INMETRO): ACOLHIDA", prompt)
        self.assertIn("RESULTADO DETERMINADO PELAS DECISÕES ACIMA: DEFERIDO.", prompt)

    def test_merito_prejudicado_nao_recebe_decisoes_por_tese(self):
        self.adm.julgador_prescricao_punitiva = True
        self.adm.save()
        _, cliente = self._rodar()
        self.assertNotIn("DECISÃO DO JULGADOR POR TESE", self._prompt(cliente))

    def test_merito_prejudicado_nao_recebe_bloco_resumido(self):
        self.adm.julgador_prescricao_punitiva = True
        self.adm.save()
        result, cliente = self._rodar()
        self.assertTrue(result.ok, result.erro)
        self.assertNotIn("FORMA RESUMIDA (INDEFERIMENTO)", self._prompt(cliente))

    def test_sem_base_normativa_nao_gera_parecer(self):
        AnaliseTese.objects.filter(processo=self.processo).update(
            vertex_resultado="Erro na busca de fundamentação normativa."
        )
        result, cliente = self._rodar(norma="Erro na busca de fundamentação normativa.")
        self.assertFalse(result.ok)
        self.assertEqual(result.erro, MSG_BASE_NORMATIVA_FORA)
        cliente.generate_text.assert_not_called()
        self.assertFalse(Parecer.objects.filter(processo=self.processo).exists())
        self.processo.refresh_from_db()
        self.assertEqual(self.processo.fase, FaseProcesso.PARECER)

    def test_frase_antiga_de_erro_dispara_nova_busca(self):
        AnaliseTese.objects.filter(processo=self.processo).update(
            vertex_resultado="Erro na busca de fundamentação normativa."
        )
        result, cliente = self._rodar(norma=NORMA_OK)
        self.assertTrue(result.ok, result.erro)
        self.assertIn(NORMA_OK, self._prompt(cliente))


@override_settings(ADMIN_EMAIL="admin@example.com", CACHES=CACHE_EM_MEMORIA)
class RegistroDeFalhaTest(_Base):
    def test_falha_aparece_na_api_de_fase_e_some_ao_limpar(self):
        registrar_falha(self.processo, "analisar_teses_task", "A base não respondeu.")
        c = Client()
        c.force_login(self.user)
        data = c.get(f"/api/processo/{self.processo.pk}/fase/").json()
        self.assertEqual(data["erro"], "A base não respondeu.")
        self.assertEqual(data["erro_etapa"], "analisar_teses_task")
        limpar_falha(self.processo.pk)
        self.assertEqual(c.get(f"/api/processo/{self.processo.pk}/fase/").json()["erro"], "")

    def test_alerta_um_email_por_etapa_e_sem_dado_do_recorrente(self):
        registrar_falha(self.processo, "gerar_parecer_task", "erro 1")
        registrar_falha(self.processo, "gerar_parecer_task", "erro 2")
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(f"processo {self.processo.pk}", mail.outbox[0].subject)
        self.assertNotIn("Fulano", mail.outbox[0].body)

    def test_resultado_de_falha_da_task_fica_registrado(self):
        fake_task = SimpleNamespace(name="pareceres.tasks.analisar_teses_task")
        saida = tasks._handle_result(
            ServiceResult.falha("deu ruim"), fake_task, self.processo.pk, self.processo
        )
        self.assertEqual(saida, {"erro": "deu ruim"})
        self.assertEqual(falha_atual(self.processo.pk)["mensagem"], "deu ruim")

    def test_bloqueio_da_auditoria_nao_vira_alerta(self):
        fake_task = SimpleNamespace(name="pareceres.tasks.auditar_parecer_task")
        tasks._handle_result(
            ServiceResult.falha("BLOQUEIO"), fake_task, self.processo.pk, self.processo, registrar=False
        )
        self.assertIsNone(falha_atual(self.processo.pk))
        self.assertEqual(len(mail.outbox), 0)

    def test_task_esgotada_registra_falha(self):
        fake_task = MagicMock()
        fake_task.name = "pareceres.tasks.gerar_parecer_task"
        fake_task.max_retries = 2
        fake_task.request.retries = 2
        fake_task.retry.side_effect = RuntimeError("retry")
        with self.assertRaises(RuntimeError):
            tasks._repetir_ou_registrar(fake_task, ValueError("x"), self.processo.pk, 60)
        self.assertEqual(falha_atual(self.processo.pk)["mensagem"], tasks.MSG_ERRO_INESPERADO)

    def test_nova_tentativa_ainda_disponivel_nao_registra(self):
        fake_task = MagicMock()
        fake_task.name = "pareceres.tasks.gerar_parecer_task"
        fake_task.max_retries = 2
        fake_task.request.retries = 0
        fake_task.retry.side_effect = RuntimeError("retry")
        with self.assertRaises(RuntimeError):
            tasks._repetir_ou_registrar(fake_task, ValueError("x"), self.processo.pk, 60)
        self.assertIsNone(falha_atual(self.processo.pk))


class AuditoriaResultadoRotaDTest(_Base):
    """Item 2 da auditoria: sem tese acolhida, o parecer tem de dizer INDEFERIDO."""

    def _checar(self, texto):
        from pareceres.services.service_auditoria import _check_item_2_resultado

        return _check_item_2_resultado(self.processo, self.adm, texto, texto.upper())

    def setUp(self):
        super().setUp()
        AnaliseTese.objects.filter(processo=self.processo).update(acolhida=False)

    def test_deferido_sem_tese_acolhida_e_reprovado(self):
        ok, msg = self._checar("**RESULTADO:** DEFERIDO\n\nvoto pelo DEFERIMENTO")
        self.assertFalse(ok)
        self.assertIn("INDEFERIDO", msg)

    def test_palavra_indeferido_solta_nao_salva_resultado_deferido(self):
        ok, _ = self._checar(
            "**RESULTADO:** DEFERIDO\n\nO pedido foi indeferido na defesa prévia."
        )
        self.assertFalse(ok)

    def test_indeferido_e_aprovado_mesmo_citando_pedido_deferido(self):
        ok, _ = self._checar(
            "**RESULTADO:** INDEFERIDO\n\nO efeito suspensivo foi deferido em 2023."
        )
        self.assertTrue(ok)

    def test_sem_linha_de_resultado_vale_a_palavra_do_texto(self):
        self.assertTrue(self._checar("Voto pelo indeferimento. Recurso INDEFERIDO.")[0])
        self.assertFalse(self._checar("Recurso DEFERIDO.")[0])

    def test_tese_acolhida_continua_exigindo_deferido(self):
        self.t1.acolhida = True
        self.t1.save()
        self.assertTrue(self._checar("**RESULTADO:** DEFERIDO")[0])
        self.assertFalse(self._checar("**RESULTADO:** INDEFERIDO")[0])

