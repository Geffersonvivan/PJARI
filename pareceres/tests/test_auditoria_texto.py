"""
Regressão: a auditoria de conformidade deve avaliar o texto que realmente vai
para o PDF/DETRAN — o texto editado pelo julgador quando existe, não o texto
original da IA. (service_auditoria.execute usa parecer.conteudo_final.)
"""

from django.contrib.auth import get_user_model
from django.test import TestCase

from pareceres.estado import FaseProcesso
from pareceres.models import Admissibilidade, Parecer, Processo
from pareceres.services import service_auditoria

User = get_user_model()

# Texto que satisfaz o item 1 (Identificação): contém PA, sobrenome do
# recorrente e o campo RELATOR.
_TEXTO_OK = (
    "PARECER JARI\n"
    "PA-AUD-1\n"
    "RECORRENTE: MARIA DAS DORES\n"
    "RELATOR: Fulano de Tal\n"
    "Diante do exposto, voto."
)
# Mesmo parecer, mas com o nome do recorrente removido na edição — o item 1
# deve reprovar quando a auditoria lê este texto.
_TEXTO_EDITADO_SEM_RECORRENTE = (
    "PARECER JARI\n"
    "PA-AUD-1\n"
    "RECORRENTE: (nome removido na edicao)\n"
    "RELATOR: Fulano de Tal\n"
    "Diante do exposto, voto."
)


class AuditoriaUsaTextoEditadoTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="audit_tester", password="x")
        self.processo = Processo.objects.create(
            user=self.user,
            pa="PA-AUD-1",
            recorrente="MARIA DAS DORES",
            fase=FaseProcesso.AUDITORIA,
        )
        Admissibilidade.objects.create(processo=self.processo)

    def _item_identificacao(self, parecer):
        parecer.refresh_from_db()
        return next(
            i for i in parecer.checklist_auditoria
            if i["label"].startswith("Identificacao")
        )

    def test_audita_texto_editado_quando_existe(self):
        """Com texto_editado presente, a auditoria avalia o texto editado."""
        parecer = Parecer.objects.create(
            processo=self.processo,
            texto_ia=_TEXTO_OK,  # na IA o recorrente está presente (passaria)
            texto_editado=_TEXTO_EDITADO_SEM_RECORRENTE,  # mas foi removido na edição
        )
        service_auditoria.execute(self.processo)
        item = self._item_identificacao(parecer)
        self.assertFalse(
            item["ok"],
            "Auditoria deveria reprovar o item 1: o texto EDITADO (que vai ao "
            "DETRAN) não contém o recorrente, embora o texto da IA contivesse.",
        )

    def test_usa_texto_ia_quando_nao_ha_edicao(self):
        """Sem edição, a auditoria avalia o texto da IA (conteudo_final cai nele)."""
        parecer = Parecer.objects.create(
            processo=self.processo,
            texto_ia=_TEXTO_OK,
            texto_editado="",
        )
        service_auditoria.execute(self.processo)
        item = self._item_identificacao(parecer)
        self.assertTrue(
            item["ok"],
            "Sem edição, a auditoria usa o texto da IA, que identifica o recorrente.",
        )
