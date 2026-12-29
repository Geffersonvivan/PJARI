import json

from django.contrib.auth.models import User
from django.test import TestCase

from pareceres.models import Admissibilidade, Parecer, Processo
from pareceres.services.texto_exibicao import limpar_texto_admissibilidade, sem_cabecalho

BRUTO = (
    "<u>**INTEMPESTIVIDADE DO RECURSO: [CONFIGURADA]**</u>\n\n"
    "**Cálculo fundamentado:** O Python calculou intervalo de 1.512 dias, em 2022-05-30.\n"
    "[DECISAO_ADMISSIBILIDADE_PUNITIVA:NAO]\n\n\n"
    "[DECISAO_ADMISSIBILIDADE_INTERCORRENTE_BIENAL:NAO_SE_APLICA]"
)


class LimpezaTextoTest(TestCase):
    def test_remove_placeholders_python_e_iso(self):
        out = limpar_texto_admissibilidade(BRUTO)
        self.assertNotIn("DECISAO_", out)
        self.assertNotIn("Python", out)
        self.assertIn("O sistema calculou", out)
        self.assertIn("30/05/2022", out)
        self.assertIn("RECURSO: CONFIGURADA**", out)

    def test_vazio(self):
        self.assertEqual(limpar_texto_admissibilidade(""), "")

    def test_api_entrega_texto_limpo(self):
        u = User.objects.create_user(username="adv", password="x")
        self.client.login(username="adv", password="x")
        p = Processo.objects.create(user=u, recorrente="R")
        Admissibilidade.objects.create(processo=p, texto_resultado=BRUTO,
                                       fundamentacoes={"tempestivo": "Prazo: 2022-05-30"})
        r = self.client.get(f"/api/processo/{p.pk}/admissibilidade/").json()
        self.assertNotIn("DECISAO_", r["texto"])
        self.assertEqual(r["fundamentacoes"]["tempestivo"], "Prazo: 30/05/2022")


CABECALHO = (
    "**PARECER JARI**\n"
    "**PROCESSO:** 12345/2024\n"
    "**RECORRENTE:** FULANO FICTÍCIO\n"
    "**RELATOR:** Relator Fictício\n"
    "**DATA DA SESSÃO:** 04/12/2026\n\n"
    "**RESULTADO:** INDEFERIDO\n\n"
)
CORPO = (
    "**EMENTA**\nRECURSO. INDEFERIMENTO.\n\n"
    "**RELATÓRIO**\nRECORRENTE: citado no corpo.\n\nEste é o relatório.\n\n"
    "**PARECER FINAL**\n\n"
    '<div style="text-align: center;">\nVoto pelo <b>INDEFERIMENTO</b>.<br>\n</div>'
)


class SemCabecalhoTest(TestCase):
    """O passo 6 mostra e copia o parecer a partir da ementa: o DETRAN já tem cabeçalho."""

    def test_tira_so_o_cabecalho(self):
        self.assertEqual(sem_cabecalho(CABECALHO + CORPO), CORPO)

    def test_tira_o_separador_antes_da_ementa(self):
        self.assertEqual(sem_cabecalho(CABECALHO + "---\n\n" + CORPO), CORPO)

    def test_variacoes_da_linha_de_resultado(self):
        for linha in ("**RESULTADO: DEFERIDO**", "**RESULTADO:** **DEFERIDO**",
                      "**RESULTADO:** NÃO CONHECIDO", "**RESULTADO:**\nDEFERIDO", ""):
            with self.subTest(linha=linha):
                cab = CABECALHO.replace("**RESULTADO:** INDEFERIDO", linha)
                self.assertEqual(sem_cabecalho(cab + CORPO), CORPO)

    def test_nota_escrita_antes_da_ementa_continua(self):
        self.assertEqual(sem_cabecalho(CABECALHO + "Nota do julgador.\n\n" + CORPO),
                         "Nota do julgador.\n\n" + CORPO)

    def test_sem_cabecalho_ou_sem_secao_volta_igual(self):
        for texto in ("", CORPO, "Texto livre do julgador."):
            self.assertEqual(sem_cabecalho(texto), texto)

    def test_api_entrega_sem_cabecalho_no_gerado_e_no_editado(self):
        u = User.objects.create_user(username="julgador", password="x")
        self.client.login(username="julgador", password="x")
        p = Processo.objects.create(user=u, fase="finalizado")
        Parecer.objects.create(processo=p, texto_ia=CABECALHO + CORPO)
        gerado = self.client.get(f"/api/processo/{p.pk}/parecer/").json()
        self.assertEqual(gerado["texto"], CABECALHO + CORPO)
        self.assertEqual(gerado["texto_sem_cabecalho"], CORPO)

        editado = CORPO.replace("RECURSO.", "RECURSO EDITADO.")
        r = self.client.post(
            f"/api/processo/{p.pk}/parecer/editar/",
            json.dumps({"texto_editado": CABECALHO + editado}),
            content_type="application/json").json()
        self.assertEqual(r["conteudo_final"], CABECALHO + editado)
        self.assertEqual(r["texto_sem_cabecalho"], editado)
