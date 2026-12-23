"""Roteamento: folha, hub, 404, trailing slash, robots e cabeçalho SEO."""

import json
import os
from unittest import mock

from django.test import TestCase, override_settings

from conteudo import registro

PATH_PILOTO = "/prazos/prescricao-intercorrente-trienal/"


@override_settings(DEBUG=True)
class PreviewLigadoTest(TestCase):
    """Em DEBUG + SEO_PREVIEW=1, os pilotos (rascunho) renderizam."""

    def setUp(self):
        self._env = mock.patch.dict(os.environ, {"SEO_PREVIEW": "1"})
        self._env.start()

    def tearDown(self):
        self._env.stop()

    def test_folha_200_com_head_seo(self):
        r = self.client.get(PATH_PILOTO)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Prescrição intercorrente trienal")
        self.assertContains(r, 'rel="canonical"')
        self.assertContains(r, "https://www.pjarisc.com.br" + PATH_PILOTO)
        self.assertContains(r, 'name="description"')
        self.assertContains(r, "application/ld+json")
        # rascunho não deve ser indexável mesmo em preview
        self.assertContains(r, "noindex")

    def test_jsonld_valido_e_com_organization(self):
        r = self.client.get(PATH_PILOTO)
        html = r.content.decode()
        bruto = html.split('application/ld+json">', 1)[1].split("</script>", 1)[0]
        dados = json.loads(bruto.replace("\\u003c", "<"))
        tipos = {n.get("@type") for n in dados["@graph"]}
        self.assertIn("Organization", tipos)
        self.assertIn("BreadcrumbList", tipos)
        self.assertIn("Article", tipos)
        org = next(n for n in dados["@graph"] if n.get("@type") == "Organization")
        self.assertEqual(org["@id"], "https://www.pjarisc.com.br/#organization")

    def test_hub_lista_o_piloto(self):
        r = self.client.get("/prazos/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, PATH_PILOTO)

    def test_slug_inexistente_404(self):
        self.assertEqual(self.client.get("/prazos/nao-existe-xyz/").status_code, 404)

    def test_eixo_inexistente_404(self):
        self.assertEqual(self.client.get("/eixo-fake/").status_code, 404)
        self.assertEqual(self.client.get("/eixo-fake/slug/").status_code, 404)


class RoteamentoBasicoTest(TestCase):
    def test_trailing_slash_redireciona(self):
        r = self.client.get("/prazos")  # sem barra
        self.assertIn(r.status_code, (301, 302))
        self.assertTrue(r["Location"].endswith("/prazos/"))

    def test_robots_txt(self):
        r = self.client.get("/robots.txt")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "text/plain")
        self.assertContains(r, "Sitemap: https://www.pjarisc.com.br/sitemap.xml")

    @override_settings(DEBUG=True)
    def test_piloto_rascunho_404_sem_preview(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SEO_PREVIEW", None)
            self.assertEqual(self.client.get(PATH_PILOTO).status_code, 404)

    def test_registro_tem_tres_pilotos_unicos(self):
        ids = [p.id for p in registro.todas()]
        self.assertEqual(sorted(ids), ["P1-002", "P2-001", "P6-001"])
        self.assertEqual(len(ids), len(set(ids)))
