"""
Regressão: a auditoria de conformidade deve avaliar o texto que realmente vai
para o PDF/DETRAN — o texto editado pelo julgador quando existe, não o texto
original da IA. (service_auditoria.execute usa parecer.conteudo_final.)
"""

from datetime import date
from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase

from pareceres.estado import FaseProcesso
from pareceres.models import Admissibilidade, Parecer, Processo
from pareceres.services import service_auditoria
from pareceres.services.service_admissibilidade import gerar_texto_prescricao_decadencia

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
        "A intempestividade **não** está configurada.",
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


class PrescricaoPunitivaTest(SimpleTestCase):
    """Item 4: a conclusão da seção 3.1 tem de bater com a decisão do julgador."""

    NEGAM = [
        "A prescrição punitiva não está configurada.",
        "Não se configurou a prescrição punitiva, nos termos do art. 1º da Lei 9.873/99.",
        "A prescrição punitiva do art. 1º da Lei 9.873/99 não restou, portanto, configurada.",
        "Não há prescrição punitiva configurada.",
        "Afastada a prescrição punitiva.",
        "A prescrição punitiva não ocorreu.",
        "A prescrição punitiva **não** se configurou.",
        "Prescrição punitiva: NÃO",
        "Prescricao punitiva: NAO",
    ]
    AFIRMAM = [
        "A prescrição punitiva está configurada.",
        "Não houve causa interruptiva, restando configurada a prescrição punitiva.",
        "A prescrição punitiva ocorreu em 10/05/2024.",
        "Prescrição punitiva: SIM",
    ]
    # Enunciado da regra ou outra matéria: não é conclusão sobre a punitiva.
    NEUTROS = [
        "A prescrição punitiva configura-se quando ultrapassado o prazo de cinco anos.",
        "A prescrição intercorrente está configurada.",
        "A infração ocorreu em 25/03/2019.",
    ]

    def _ok(self, flag, texto):
        adm = SimpleNamespace(flag_prescricao_punitiva=flag)
        return service_auditoria._check_item_4_punitiva(adm, texto.upper())[0]

    def _secao(self, corpo):
        return (
            f"**3.1 Prescrição punitiva**\n\n{corpo}\n\n"
            "**3.2 Prescrição intercorrente trienal**\n\nTexto."
        )

    def _texto_do_sistema(self, punitiva, tipo="", fim_da_multa=None):
        processo = SimpleNamespace(
            data_sessao=date(2026, 11, 7), data_protocolo=date(2024, 9, 25))
        adm = SimpleNamespace(
            data_infracao=date(2019, 3, 25), data_na=None, data_np=None,
            data_instauracao=date(2022, 5, 31), tipo_penalidade=tipo,
            data_totalizacao_pontos=fim_da_multa,
            has_prescricao_punitiva=punitiva, has_prescricao_intercorrente=False,
            has_prescricao_intercorrente_bienal=True, has_decadencia=False,
        )
        return gerar_texto_prescricao_decadencia(processo, adm)

    def test_texto_gerado_pelo_sistema(self):
        for no_texto in (True, False):
            for julgador in (True, False):
                with self.subTest(no_texto=no_texto, julgador=julgador):
                    self.assertEqual(
                        self._ok(julgador, self._texto_do_sistema(no_texto)),
                        no_texto == julgador,
                    )

    def test_texto_do_sistema_na_suspensao_por_pontos(self):
        """A 3.1 com o marco da multa que atingiu o limite também tem de ser lida."""
        for no_texto in (True, False):
            texto = self._texto_do_sistema(no_texto, "suspensao", date(2021, 5, 10))
            self.assertIn("11/05/2021", texto)
            for julgador in (True, False):
                with self.subTest(no_texto=no_texto, julgador=julgador):
                    self.assertEqual(self._ok(julgador, texto), no_texto == julgador)

    def test_redacoes(self):
        casos = [(t, True, False) for t in self.NEGAM]
        casos += [(t, False, True) for t in self.AFIRMAM]
        casos += [(t, True, True) for t in self.NEUTROS]
        for corpo, ok_se_nao, ok_se_sim in casos:
            with self.subTest(corpo=corpo):
                self.assertEqual(self._ok(False, self._secao(corpo)), ok_se_nao)
                self.assertEqual(self._ok(True, self._secao(corpo)), ok_se_sim)

    def test_numero_de_lei_nao_e_confundido_com_a_secao(self):
        """"Lei 13.281" contém "3.2" e não pode encerrar a seção 3.1."""
        corpo = "Observada a Lei 13.281/2016, a prescrição punitiva não se configurou."
        self.assertFalse(self._ok(True, self._secao(corpo)))


class IntercorrenteEDecadenciaTest(SimpleTestCase):
    """Itens 5 e 6: a conclusão das seções 3.2 a 3.4 tem de bater com o julgador."""

    def _texto(self, *, trienal=False, bienal=False, decadencia=False,
               infracao=date(2023, 3, 25), protocolo=date(2024, 9, 25), tipo=""):
        processo = SimpleNamespace(data_sessao=date(2026, 11, 7), data_protocolo=protocolo)
        adm = SimpleNamespace(
            data_infracao=infracao, data_na=None, data_np=None, data_instauracao=None,
            tipo_penalidade=tipo, data_totalizacao_pontos=None, data_conclusao_multa=None,
            tem_defesa_previa=None, tem_flagrante=None, data_conhecimento_infracao=None,
            has_prescricao_punitiva=False,
            has_prescricao_intercorrente=trienal,
            has_prescricao_intercorrente_bienal=bienal, has_decadencia=decadencia,
        )
        texto = gerar_texto_prescricao_decadencia(processo, adm)
        return f"**PRESCRIÇÃO E DECADÊNCIA**\n\n{texto}\n\n**MATERIALIDADE**\n\nTexto."

    def _item5(self, texto, trienal, bienal):
        adm = SimpleNamespace(
            flag_prescricao_intercorrente=trienal, flag_prescricao_intercorrente_bienal=bienal)
        return service_auditoria._check_item_5_intercorrente(adm, texto.upper())[0]

    def _item6(self, texto, decadencia, infracao=date(2023, 3, 25)):
        adm = SimpleNamespace(flag_decadencia=decadencia, data_infracao=infracao)
        return service_auditoria._check_item_6_decadencia(adm, texto.upper())[0]

    def test_item_5_texto_gerado_pelo_sistema(self):
        opcoes = [(t, b) for t in (True, False) for b in (True, False)]
        for no_texto in opcoes:
            texto = self._texto(trienal=no_texto[0], bienal=no_texto[1])
            for julgador in opcoes:
                with self.subTest(no_texto=no_texto, julgador=julgador):
                    self.assertEqual(self._item5(texto, *julgador), no_texto == julgador)

    def test_item_5_bienal_nao_se_aplica_antes_de_2024(self):
        texto = self._texto(bienal=True, protocolo=date(2023, 12, 31))
        self.assertTrue(self._item5(texto, False, False))
        self.assertFalse(self._item5(texto, False, True))

    def test_item_5_secao_apagada(self):
        texto = self._texto(bienal=True)
        sem_33 = texto[:texto.index("**3.3")] + texto[texto.index("**3.4"):]
        self.assertFalse(self._item5(sem_33, False, True))
        self.assertTrue(self._item5(sem_33, False, False))
        # A 3.2 continua sendo lida mesmo sem a 3.3 para delimitá-la.
        self.assertFalse(self._item5(sem_33, True, False))

    def test_item_6_texto_gerado_pelo_sistema(self):
        for no_texto in (True, False):
            for julgador in (True, False):
                with self.subTest(no_texto=no_texto, julgador=julgador):
                    self.assertEqual(
                        self._item6(self._texto(decadencia=no_texto), julgador),
                        no_texto == julgador,
                    )

    def test_item_6_decadencia_nao_se_aplica(self):
        for infracao, tipo in ((date(2019, 3, 25), ""), (date(2021, 6, 1), "suspensao")):
            with self.subTest(infracao=infracao):
                texto = self._texto(infracao=infracao, tipo=tipo)
                self.assertTrue(self._item6(texto, False, infracao))
                self.assertFalse(self._item6(texto, True, infracao))

    def test_item_6_vedada_para_infracao_ate_11_04_2021(self):
        for infracao, ok in ((date(2021, 4, 11), False), (date(2021, 4, 12), True)):
            with self.subTest(infracao=infracao):
                texto = self._texto(decadencia=True, infracao=infracao)
                self.assertEqual(self._item6(texto, True, infracao), ok)

    def test_redacoes_do_julgador(self):
        for corpo, nega in (
            ("Não há decadência configurada.", True),
            ("A decadência não ocorreu.", True),
            ("Decadência: NÃO SE APLICA", True),
            ("Decadência: NÃO", True),
            ("Restou configurada a decadência.", False),
            ("A decadência ocorreu em 10/05/2024.", False),
            ("Decadência: SIM", False),
        ):
            with self.subTest(corpo=corpo):
                texto = f"**3.4 Decadência**\n\n{corpo}\n\n**MATERIALIDADE**"
                self.assertEqual(self._item6(texto, False), nega)
                self.assertEqual(self._item6(texto, True), not nega)
