"""Número do processo (Processo.pa) digitado no passo 2. Todos os dados são fictícios."""

import datetime
import json
import sys
from unittest.mock import MagicMock, patch

from django.contrib.auth.models import User
from django.test import TestCase

from core.models import UserProfile
from pareceres.estado import FaseProcesso
from pareceres.models import Admissibilidade, Parecer, Processo
from pareceres.validacao import validar_dados_extraidos

D = datetime.date


class NumeroProcessoTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="julgador_numero", password="test123")
        UserProfile.objects.filter(user=self.user).update(jari="JARI REGIONAL FICTICIA")
        self.client.login(username="julgador_numero", password="test123")
        self.processo = Processo.objects.create(
            user=self.user, recorrente="FULANO FICTICIO", fase=FaseProcesso.DOCUMENTOS_EXTRAIDOS,
            data_sessao=D(2025, 6, 15), data_protocolo=D(2024, 7, 5), prazo_final=D(2024, 7, 10),
            paginas_defesa="1-2",
        )
        Admissibilidade.objects.create(
            processo=self.processo, data_infracao=D(2023, 3, 1), data_np=D(2023, 5, 1),
            tipo_penalidade="multa")

    def _confirmar(self, **body):
        with patch("pareceres.tasks.calcular_admissibilidade_task.delay") as delay:
            delay.return_value.id = "task-ficticia"
            resp = self.client.post(
                f"/api/processo/{self.processo.pk}/confirmar-dados/",
                data=json.dumps(body), content_type="application/json",
            )
        self.processo.refresh_from_db()
        return resp

    def _avisos(self):
        return [e for e in validar_dados_extraidos(self.processo) if e.campo == "pa"]

    def test_grava_como_digitado_sem_espacos_nas_pontas_e_devolve(self):
        resp = self._confirmar(pa="  SSP 12345/2024 a \n")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(self.processo.pa, "SSP 12345/2024 a")
        lido = self.client.get(f"/api/processo/{self.processo.pk}/dados-extraidos/").json()
        self.assertEqual(lido["pa"], "SSP 12345/2024 a")

    def test_corrige_apaga_e_preserva_quando_ausente(self):
        Processo.objects.filter(pk=self.processo.pk).update(pa="12345/2024")
        # Data da sessão vazia não altera nada; sem "pa" no corpo, o número fica.
        self.assertEqual(self._confirmar(data_sessao="").status_code, 200)
        self.assertEqual(self.processo.pa, "12345/2024")

        Processo.objects.filter(pk=self.processo.pk).update(fase=FaseProcesso.DOCUMENTOS_EXTRAIDOS)
        self.assertEqual(self._confirmar(pa="").status_code, 422)
        self.assertEqual(self.processo.pa, "")

        self.assertEqual(self._confirmar(pa="54321/2024").status_code, 200)
        self.assertEqual(self.processo.pa, "54321/2024")

    def test_limite_de_cem_caracteres(self):
        resp = self._confirmar(pa="1" * 101, recorrente="OUTRO NOME")
        self.assertEqual(resp.status_code, 422)
        self.assertFalse(resp.json()["pode_forcar"])
        self.assertEqual((self.processo.pa, self.processo.recorrente), ("", "FULANO FICTICIO"))
        # Forçar não contorna o limite.
        self.assertEqual(self._confirmar(pa="1" * 101, force=True).status_code, 422)

        self.assertEqual(self._confirmar(pa=f" {'1' * 100} ").status_code, 200)
        self.assertEqual(len(self.processo.pa), 100)

    def test_sem_numero_avisa_e_permite_avancar(self):
        resp = self._confirmar(pa="   ")
        self.assertEqual(resp.status_code, 422)
        self.assertTrue(resp.json()["pode_forcar"])
        self.assertEqual([e["campo"] for e in resp.json()["validation_errors"]], ["pa"])

        self.assertEqual(self._confirmar(pa="", force_validacao=True).status_code, 200)
        self.assertEqual(self.processo.pa, "")
        self.assertEqual(self.processo.fase, FaseProcesso.ADMISSIBILIDADE)

    def test_aviso_so_aparece_sem_numero(self):
        self.assertEqual(len(self._avisos()), 1)
        self.assertFalse(self._avisos()[0].bloqueante)
        self.processo.pa = "12345/2024"
        self.assertEqual(self._avisos(), [])

    def test_nome_do_arquivo_pdf_nao_leva_barra(self):
        Parecer.objects.create(processo=self.processo, texto_ia="Texto fictício do parecer.")
        casos = {
            "12345/2024": "parecer_12345-2024.pdf",
            'SSP "1"\n/24': "parecer_SSP-1-24.pdf",
            "": f"parecer_{self.processo.pk}.pdf",
            "///": f"parecer_{self.processo.pk}.pdf",
        }
        weasy = MagicMock()
        weasy.HTML.return_value.write_pdf.return_value = b"%PDF-ficticio"
        for numero, nome in casos.items():
            with self.subTest(numero=numero), patch.dict(sys.modules, {"weasyprint": weasy}), \
                    patch("pareceres.views_pdf.liberar_parecer"):
                Processo.objects.filter(pk=self.processo.pk).update(pa=numero)
                resp = self.client.get(f"/processo/{self.processo.pk}/pdf/exportar/")
                self.assertEqual(resp.status_code, 200)
                self.assertEqual(resp["Content-Disposition"], f'attachment; filename="{nome}"')
