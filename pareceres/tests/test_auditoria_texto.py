"""
Regressão: a auditoria de conformidade deve avaliar o texto que realmente vai
para o PDF/DETRAN — o texto editado pelo julgador quando existe, não o texto
original da IA. (service_auditoria.execute usa parecer.conteudo_final.)
"""

from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase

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


class TempestividadeNarrativaTest(SimpleTestCase):
    """Item 3: a negação ("não está configurada") não pode ser lida como afirmação."""

    NEGAM = [
        "O protocolo ocorreu 44 dias antes do término do prazo legal, razão pela "
        "qual a intempestividade não está configurada. O recurso é conhecido.",
        "A intempestividade não configurada.",
        "A intempestividade nao restou configurada.",
        "A intempestividade não se encontra, portanto, configurada.",
        "Não há intempestividade configurada.",
        "INTEMPESTIVIDADE DO RECURSO: [NÃO CONFIGURADA]",
    ]
    AFIRMAM = [
        "A intempestividade está configurada.",
        "A intempestividade restou configurada, não havendo prescrição.",
        "O recurso não é tempestivo, estando a intempestividade configurada.",
        "INTEMPESTIVIDADE DO RECURSO: [CONFIGURADA]",
    ]
    # "configurada" se refere a outra matéria, não à intempestividade.
    NEUTROS = [
        "A intempestividade foi afastada. A prescrição bienal está configurada.",
        "Afastada a intempestividade, a prescrição bienal está configurada.",
        "O recurso foi protocolado dentro do prazo legal.",
    ]

    def _ok(self, flag_tempestivo, texto):
        adm = SimpleNamespace(flag_tempestivo=flag_tempestivo)
        return service_auditoria._check_item_3_admissibilidade(adm, texto.upper())[0]

    def test_julgador_tempestivo(self):
        for texto in self.NEGAM + self.NEUTROS:
            with self.subTest(texto=texto):
                self.assertTrue(self._ok(True, texto))
        for texto in self.AFIRMAM:
            with self.subTest(texto=texto):
                self.assertFalse(self._ok(True, texto))

    def test_julgador_intempestivo(self):
        for texto in self.AFIRMAM + self.NEUTROS:
            with self.subTest(texto=texto):
                self.assertTrue(self._ok(False, texto))
        for texto in self.NEGAM:
            with self.subTest(texto=texto):
                self.assertFalse(self._ok(False, texto))
