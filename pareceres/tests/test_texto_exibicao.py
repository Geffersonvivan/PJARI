from django.contrib.auth.models import User
from django.test import TestCase

from pareceres.models import Admissibilidade, Processo
from pareceres.services.texto_exibicao import limpar_texto_admissibilidade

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
