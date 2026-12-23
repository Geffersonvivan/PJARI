"""
"Refazer auditoria": atualiza nota e checklist de um processo finalizado sem
mexer na fase, no texto do parecer nem no crédito.
"""

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from core.models import MovimentoCredito, UserProfile
from pareceres.estado import FaseProcesso
from pareceres.models import Admissibilidade, AuditLog, Parecer, Processo

User = get_user_model()

_TEXTO = (
    "**PARECER JARI**\n**RECORRENTE:** FULANO\n**RELATOR:** X\n"
    "**RESULTADO:** INDEFERIDO\n\nPA-R-1\n\n"
    "**ADMISSIBILIDADE**\n\nA intempestividade não está configurada."
)


@override_settings(AUDIT_ASYNC=False)
class ReauditoriaTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("reaudita", password="x")
        UserProfile.objects.filter(user=self.user).update(credits=1, creditos_infinitos=False)
        self.client.force_login(self.user)
        self.processo = Processo.objects.create(
            user=self.user, pa="PA-R-1", recorrente="FULANO",
            fase=FaseProcesso.FINALIZADO, resultado_final="INDEFERIDO",
        )
        Admissibilidade.objects.create(processo=self.processo, is_tempestivo=True)
        # Auditoria antiga, com o falso "Não conforme" do item 3.
        self.parecer = Parecer.objects.create(
            processo=self.processo, texto_ia=_TEXTO, blindagem_score=95,
            checklist_auditoria=[{"label": "Tempestividade Narrativa", "ok": False, "detalhe": "x"}],
        )
        self.url = reverse("pareceres:api_auditoria_refazer", args=[self.processo.pk])

    def test_atualiza_so_a_auditoria(self):
        r = self.client.post(self.url)
        self.assertEqual(r.status_code, 200, r.content)

        self.parecer.refresh_from_db()
        self.processo.refresh_from_db()
        item = next(i for i in self.parecer.checklist_auditoria
                    if i["label"] == "Tempestividade Narrativa")
        self.assertTrue(item["ok"])
        self.assertEqual(self.parecer.blindagem_score, r.json()["score"])
        self.assertEqual(self.parecer.texto_ia, _TEXTO)
        self.assertEqual(self.parecer.texto_editado, "")
        self.assertEqual(self.processo.fase, FaseProcesso.FINALIZADO)
        self.assertEqual(UserProfile.objects.get(user=self.user).credits, 1)
        self.assertFalse(MovimentoCredito.objects.filter(user=self.user).exists())

        log = AuditLog.objects.get(processo=self.processo, fase="reauditoria")
        self.assertEqual(log.user, self.user)
        self.assertEqual(log.dados["score_anterior"], 95)

    def test_erro_fatal_avisa_sem_reabrir(self):
        self.parecer.texto_editado = _TEXTO.replace("INDEFERIDO", "DEFERIDO")
        self.parecer.save()
        r = self.client.post(self.url)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["inconsistencias"])
        self.processo.refresh_from_db()
        self.assertEqual(self.processo.fase, FaseProcesso.FINALIZADO)

    def test_recusa_processo_nao_finalizado(self):
        self.processo.fase = FaseProcesso.AUDITORIA
        self.processo.save()
        self.assertEqual(self.client.post(self.url).status_code, 400)
        self.parecer.refresh_from_db()
        self.assertEqual(self.parecer.blindagem_score, 95)

    def test_recusa_outro_usuario_e_get(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.client.force_login(User.objects.create_user("outro", password="x"))
        self.assertEqual(self.client.post(self.url).status_code, 404)

    def test_botao_so_aparece_no_finalizado(self):
        pagina = reverse("pareceres:processo_wizard", args=[self.processo.pk])
        self.assertContains(self.client.get(pagina), 'id="btn-refazer-auditoria"')
        self.processo.fase = FaseProcesso.AUDITORIA
        self.processo.save()
        self.assertNotContains(self.client.get(pagina), 'id="btn-refazer-auditoria"')
