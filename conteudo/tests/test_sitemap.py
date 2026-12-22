"""Sitemaps: só páginas publicadas entram; rascunho fica de fora."""

from django.test import TestCase

from conteudo import registro

from ._fabrica import fonte, pagina


class SitemapTest(TestCase):
    def tearDown(self):
        registro._reset_para_teste()

    def test_indice_200(self):
        r = self.client.get("/sitemap.xml")
        self.assertEqual(r.status_code, 200)

    def test_publicada_aparece_rascunho_nao(self):
        publicada = pagina(
            id="G-pub", eixo="glossario", slug="termo-publicado",
            classe=1, status="publicado",
        )
        rascunho = pagina(
            id="G-ras", eixo="glossario", slug="termo-rascunho",
            classe=1, status="rascunho",
        )
        registro._set_para_teste([publicada, rascunho])

        r = self.client.get("/sitemap-glossario.xml")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "/glossario/termo-publicado/")
        self.assertNotContains(r, "/glossario/termo-rascunho/")

    def test_classe2_sem_gate_nao_entra_no_sitemap(self):
        boa = pagina(
            id="P-ok", eixo="prazos", slug="prazo-ok", classe=2, status="publicado",
            fontes=[fonte()], aprovado_por="Peterson",
        )
        barrada = pagina(
            id="P-no", eixo="prazos", slug="prazo-sem-fonte", classe=2,
            status="publicado", fontes=[], aprovado_por="",
        )
        registro._set_para_teste([boa, barrada])
        r = self.client.get("/sitemap-prazos.xml")
        self.assertContains(r, "/prazos/prazo-ok/")
        self.assertNotContains(r, "/prazos/prazo-sem-fonte/")

    def test_pilotos_reais_rascunho_fora_do_sitemap(self):
        # Sem injeção: dados reais (3 pilotos rascunho) → sitemap de prazos vazio.
        r = self.client.get("/sitemap-prazos.xml")
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, "/prazos/prescricao-intercorrente-trienal/")
