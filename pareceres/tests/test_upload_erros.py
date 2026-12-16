"""Mensagens claras quando o PDF enviado é inválido, vazio ou grande demais."""
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from pareceres.models import Processo


class UploadErrosTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="adv", password="x")
        self.client.login(username="adv", password="x")
        self.p = Processo.objects.create(user=self.user, recorrente="R")
        self.url = f"/api/processo/{self.p.pk}/documentos/"

    def _post(self, nome, conteudo):
        return self.client.post(self.url, {"consolidado": SimpleUploadedFile(nome, conteudo)})

    def test_arquivo_que_nao_e_pdf_de_verdade(self):
        r = self._post("a.pdf", b"isto nao e um pdf")
        self.assertEqual(r.status_code, 400)
        self.assertIn("não parece ser um PDF válido", r.json()["error"])

    def test_arquivo_vazio(self):
        r = self._post("a.pdf", b"")
        self.assertEqual(r.status_code, 400)

    def test_arquivo_grande_demais(self):
        with patch("pareceres.views.MAX_PDF_BYTES", 10):
            r = self._post("a.pdf", b"%PDF-1.4 conteudo grande")
        self.assertEqual(r.status_code, 400)
        self.assertIn("limite", r.json()["error"])

    def test_extensao_errada(self):
        r = self._post("a.docx", b"%PDF-1.4")
        self.assertIn("Apenas arquivos PDF", r.json()["error"])
