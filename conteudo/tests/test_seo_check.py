"""O comando seo_check: passa nos dados reais e falha nas violações."""

from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from conteudo import registro

from ._fabrica import pagina


class SeoCheckTest(TestCase):
    def tearDown(self):
        registro._reset_para_teste()

    def test_dados_reais_passam(self):
        # Pilotos reais (rascunho, com fontes, Classe 2) devem passar o check.
        out = StringIO()
        call_command("seo_check", stdout=out, stderr=StringIO())
        self.assertIn("OK", out.getvalue())

    def test_gate_classe2_publicada_sem_fonte_falha(self):
        p = pagina(
            id="C2", eixo="prazos", slug="viola-gate", classe=2,
            status="publicado", fontes=[], aprovado_por="",
        )
        registro._set_para_teste([p])
        with self.assertRaises(SystemExit):
            call_command("seo_check", stdout=StringIO(), stderr=StringIO())

    def test_title_longo_demais_falha(self):
        p = pagina(id="T", title="X" * 80, status="publicado", classe=1)
        registro._set_para_teste([p])
        with self.assertRaises(SystemExit):
            call_command("seo_check", stdout=StringIO(), stderr=StringIO())

    def test_description_curta_falha(self):
        p = pagina(id="D", description="curta demais", status="publicado", classe=1)
        registro._set_para_teste([p])
        with self.assertRaises(SystemExit):
            call_command("seo_check", stdout=StringIO(), stderr=StringIO())

    def test_poucos_links_internos_falha(self):
        # Sem cta, sem relacionados, sem links no corpo → só breadcrumb (2) < 5.
        p = pagina(id="L", status="publicado", classe=1, cta="", relacionados=[])
        registro._set_para_teste([p])
        with self.assertRaises(SystemExit):
            call_command("seo_check", stdout=StringIO(), stderr=StringIO())
