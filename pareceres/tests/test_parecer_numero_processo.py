"""Linha PROCESSO no cabeçalho do parecer. Dados fictícios; a IA é sempre simulada."""

import datetime
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase

from core.models import UserProfile
from pareceres.estado import FaseProcesso
from pareceres.models import Admissibilidade, Parecer, Processo
from pareceres.services import service_auditoria, service_parecer
from pareceres.services.service_parecer import _inserir_numero_processo as inserir

NUMERO = "12345/2024"
CORPO = (
    "**RESULTADO:** DEFERIDO\n\n"
    "**EMENTA**\nRECURSO DEFERIDO.\n\n"
    "**RELATÓRIO**\nPROCESSO: 99999/2020 citado na defesa.\n"
    "PA: 88888/2019, juntado aos autos.\nEste é o relatório.\n\n"
    "**FUNDAMENTAÇÃO JURÍDICA**\n" + "Fundamentação fictícia do parecer. " * 10
)


def parecer(*linhas_antes, corpo=CORPO):
    return "\n".join([
        "**PARECER JARI**", *linhas_antes, "**RECORRENTE:** FULANO FICTICIO",
        "**RELATOR:** RELATOR FICTICIO", "**DATA DA SESSÃO:** 15/06/2025", "", corpo,
    ])


ESPERADO = parecer(f"**PROCESSO:** {NUMERO}")


class InserirNumeroTest(SimpleTestCase):
    def test_insere_antes_do_recorrente(self):
        self.assertEqual(inserir(parecer(), NUMERO), ESPERADO)

    def test_sem_numero_nao_muda_nada(self):
        self.assertEqual(inserir(parecer(), ""), parecer())

    def test_sem_numero_remove_rotulo_vazio_escrito_pela_ia(self):
        for linha in ("**PROCESSO:** N/A", "**PROCESSO:**", "PA:"):
            with self.subTest(linha=linha):
                self.assertEqual(inserir(parecer(linha), ""), parecer())

    def test_ia_ja_escreveu_igual_ou_diferente(self):
        for linha in (
            f"**PROCESSO:** {NUMERO}", "**PROCESSO:** 777/2021", "**PA:** 12345/2024",
            "PROCESSO Nº: 777/2021", "PROCESSO Nº 777/2021", "**PROCESSO: 777/2021**",
            "**PROCESSO:** **777/2021**", "**Processo Administrativo (PA):** 777/2021",
            "- **NÚMERO DO PROCESSO:** 777/2021",
        ):
            with self.subTest(linha=linha):
                self.assertEqual(inserir(parecer(linha), NUMERO), ESPERADO)

    def test_ia_escreveu_depois_do_recorrente(self):
        texto = parecer().replace("**RELATOR:**", "**PROCESSO:** 777/2021\n**RELATOR:**")
        self.assertEqual(inserir(texto, NUMERO), ESPERADO)

    def test_outro_campo_na_mesma_linha_nao_se_perde(self):
        self.assertEqual(
            inserir(parecer("**PROCESSO:** 777/2021 | **SGPE:** F-1"), NUMERO),
            parecer("**SGPE:** F-1", f"**PROCESSO:** {NUMERO}"))

    def test_segue_o_estilo_das_outras_linhas(self):
        sem_negrito = parecer().replace("**", "")
        self.assertIn(f"\nPROCESSO: {NUMERO}\nRECORRENTE:", inserir(sem_negrito, NUMERO))
        com_quebra = parecer().replace("FULANO FICTICIO", "FULANO FICTICIO  ")
        self.assertIn(f"**PROCESSO:** {NUMERO}  \n**RECORRENTE:**", inserir(com_quebra, NUMERO))
        paragrafos = "**PARECER JARI**\n\n**RECORRENTE:** F\n\n**RELATOR:** R\n\n" + CORPO
        esperado = f"**PARECER JARI**\n\n**PROCESSO:** {NUMERO}\n\n**RECORRENTE:** F\n\n**RELATOR:** R\n\n" + CORPO
        self.assertEqual(inserir(paragrafos, NUMERO), esperado)
        self.assertEqual(inserir(esperado, NUMERO), esperado)

    def test_numero_sai_exatamente_como_esta(self):
        for numero in (r"SSP \1 12.345/2024-a", "a_b_c 1*2", "n° 5"):
            with self.subTest(numero=numero):
                self.assertIn(f"**PROCESSO:** {numero}\n", inserir(parecer(), numero))

    def test_corpo_nunca_muda(self):
        self.assertTrue(inserir(parecer("**PROCESSO:** 777/2021"), NUMERO).endswith(CORPO))

    def test_sem_recorrente_entra_depois_do_titulo(self):
        self.assertEqual(
            inserir("**PARECER JARI**\n**RELATOR:** R\n" + CORPO, NUMERO),
            f"**PARECER JARI**\n**PROCESSO:** {NUMERO}\n**RELATOR:** R\n" + CORPO)

    def test_cabecalho_fora_do_formato_devolve_o_texto_intacto(self):
        for texto in (
            CORPO,                                            # começa no resultado
            "Texto corrido, sem cabeçalho nem seções.",
            "Trata-se de recurso.\nPROCESSO: 777/2021\n" + CORPO,
            "**PARECER JARI**\n**RECORRENTE:** F\nTexto corrido sem seções.",
            "",
        ):
            with self.subTest(texto=texto[:30]):
                self.assertEqual(inserir(texto, NUMERO), texto)


class GeracaoEAuditoriaTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("relator_ficticio", password="x")
        UserProfile.objects.filter(user=self.user).update(credits=5)

    def _gerar(self, anthropic, gemini=None, pa=NUMERO):
        processo = Processo.objects.create(
            user=self.user, pa=pa, recorrente="FULANO FICTICIO", fase=FaseProcesso.PARECER,
            data_sessao=datetime.date(2025, 6, 15))
        Admissibilidade.objects.create(
            processo=processo, data_infracao=datetime.date(2018, 3, 1), is_tempestivo=True,
            julgador_prescricao_punitiva=True)
        with patch("pareceres.integrations.anthropic.AnthropicClient") as a, \
                patch("pareceres.integrations.gemini.GeminiClient") as g:
            a.return_value.generate_text.return_value = anthropic
            g.return_value.generate.return_value = (type("R", (), {"text": gemini})(), "modelo-ficticio")
            resultado = service_parecer.execute(processo)
        self.assertTrue(resultado.ok, resultado.erro)
        self.assertEqual(g.return_value.generate.called, gemini is not None)
        return processo, Parecer.objects.get(processo=processo)

    def _item_1(self, processo):
        service_auditoria.execute(Processo.objects.get(pk=processo.pk))
        return Parecer.objects.get(processo=processo).checklist_auditoria[0]

    def test_anthropic_grava_o_numero_e_a_auditoria_aprova(self):
        processo, salvo = self._gerar(parecer())
        self.assertIn(f"**PROCESSO:** {NUMERO}\n**RECORRENTE:**", salvo.texto_ia)
        item = self._item_1(processo)
        self.assertTrue(item["ok"], item["detalhe"])
        self.assertIn(NUMERO, item["detalhe"])

    def test_fallback_gemini_tambem_recebe_o_numero(self):
        processo, salvo = self._gerar(None, gemini=parecer("PA: 777/2021"))
        self.assertIn(f"**PROCESSO:** {NUMERO}\n**RECORRENTE:**", salvo.texto_ia)
        self.assertNotIn("777/2021", salvo.texto_ia)
        self.assertTrue(self._item_1(processo)["ok"])

    def test_sem_numero_nao_cria_linha(self):
        processo, salvo = self._gerar(parecer("**PROCESSO:** N/A"), pa="")
        self.assertIn("**PARECER JARI**\n**RECORRENTE:**", salvo.texto_ia)
        self.assertTrue(self._item_1(processo)["ok"])

    def test_cabecalho_fora_do_formato_gera_e_a_auditoria_acusa(self):
        processo, salvo = self._gerar(CORPO)
        self.assertEqual(salvo.texto_ia, CORPO.strip())
        self.assertIn("PA ausente", self._item_1(processo)["detalhe"])

    def test_texto_editado_nao_e_tocado(self):
        processo, salvo = self._gerar(parecer())
        Parecer.objects.filter(pk=salvo.pk).update(texto_editado="Edição fictícia do julgador")
        Processo.objects.filter(pk=processo.pk).update(fase=FaseProcesso.PARECER)
        processo.refresh_from_db()
        with patch("pareceres.integrations.anthropic.AnthropicClient") as a:
            a.return_value.generate_text.return_value = parecer()
            service_parecer.execute(processo)
        salvo.refresh_from_db()
        self.assertEqual(salvo.texto_editado, "Edição fictícia do julgador")
