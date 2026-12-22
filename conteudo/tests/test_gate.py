"""Gate de publicação (Classe 2) e visibilidade/preview."""

import os
from unittest import mock

from django.test import TestCase, override_settings

from conteudo import registro
from conteudo.tipos import BlocoRegulatorio

from ._fabrica import fonte, pagina


class GateClasse2Test(TestCase):
    def tearDown(self):
        registro._reset_para_teste()

    def test_classe2_publicada_sem_fonte_e_aprovacao_nao_e_visivel(self):
        p = pagina(id="C2-0", classe=2, status="publicado", fontes=[], aprovado_por="")
        registro._set_para_teste([p])
        self.assertFalse(registro.gate_ok(p))
        self.assertFalse(registro.visivel(p))
        self.assertEqual(registro.publicadas(), [])
        self.assertTrue(registro.erros_gate())

    def test_classe2_publicada_sem_aprovacao_mas_com_fonte_falha(self):
        p = pagina(id="C2-1", classe=2, status="publicado", fontes=[fonte()], aprovado_por="")
        registro._set_para_teste([p])
        self.assertFalse(registro.gate_ok(p))
        self.assertFalse(registro.visivel(p))

    def test_classe2_publicada_com_fonte_e_aprovacao_e_visivel(self):
        p = pagina(id="C2-2", classe=2, status="publicado", fontes=[fonte()], aprovado_por="Peterson")
        registro._set_para_teste([p])
        self.assertTrue(registro.gate_ok(p))
        self.assertTrue(registro.visivel(p))
        self.assertEqual(registro.erros_gate(), [])

    def test_classe1_publicada_sem_fonte_e_visivel(self):
        p = pagina(id="C1-0", classe=1, status="publicado", fontes=[], aprovado_por="")
        registro._set_para_teste([p])
        self.assertTrue(registro.visivel(p))

    def test_bloco_regulatorio_exige_fonte(self):
        with self.assertRaises(ValueError):
            BlocoRegulatorio(texto="afirmação de direito", fonte="")


class PreviewRascunhoTest(TestCase):
    def tearDown(self):
        registro._reset_para_teste()

    def test_rascunho_invisivel_por_padrao(self):
        p = pagina(id="R-0", classe=1, status="rascunho")
        registro._set_para_teste([p])
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SEO_PREVIEW", None)
            self.assertFalse(registro.visivel(p))

    @override_settings(DEBUG=True)
    def test_rascunho_visivel_em_debug_com_preview(self):
        p = pagina(id="R-1", classe=1, status="rascunho")
        registro._set_para_teste([p])
        with mock.patch.dict(os.environ, {"SEO_PREVIEW": "1"}):
            self.assertTrue(registro.visivel(p))

    def test_rascunho_invisivel_sem_debug_mesmo_com_preview(self):
        # DEBUG=False (padrão de teste): preview não libera rascunho.
        p = pagina(id="R-2", classe=1, status="rascunho")
        registro._set_para_teste([p])
        with mock.patch.dict(os.environ, {"SEO_PREVIEW": "1"}):
            self.assertFalse(registro.visivel(p))
