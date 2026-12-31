"""
Suite de regressão para JariMath — cálculos de prazos jurídicos.
Portado de P-Jari_antigo/chat/tests/test_jari_math.py.
"""

import datetime

from django.test import TestCase

from pareceres.math import JariMath


class JariMathBasicTests(TestCase):

    def test_is_leap_year(self):
        self.assertTrue(JariMath.is_leap_year(2020))
        self.assertTrue(JariMath.is_leap_year(2024))
        self.assertFalse(JariMath.is_leap_year(2021))
        self.assertFalse(JariMath.is_leap_year(2023))

    def test_count_leap_years(self):
        self.assertEqual(JariMath.count_leap_years(2020, 2025), 2)
        self.assertEqual(JariMath.count_leap_years(2022, 2025), 1)

    def test_calculate_days_diff(self):
        self.assertEqual(JariMath.calculate_days_diff("2024-01-01", "2024-01-02"), 1)
        self.assertEqual(JariMath.calculate_days_diff("2021-01-01", "2022-01-01"), 365)
        self.assertEqual(JariMath.calculate_days_diff("2023-03-01", "2024-03-01"), 366)


# ---------------------------------------------------------------------------
# Tempestividade
# ---------------------------------------------------------------------------


class TestTempestividade(TestCase):

    def test_tempestivo_mesmo_dia(self):
        self.assertTrue(JariMath.check_tempestividade("2024-05-10", "2024-05-10"))

    def test_tempestivo_antes_prazo(self):
        self.assertTrue(JariMath.check_tempestividade("2024-05-09", "2024-05-10"))

    def test_intempestivo_apos_prazo(self):
        self.assertFalse(JariMath.check_tempestividade("2024-05-11", "2024-05-10"))

    def test_nenhuma_data_retorna_none(self):
        self.assertIsNone(JariMath.check_tempestividade(None, datetime.date(2024, 1, 1)))
        self.assertIsNone(JariMath.check_tempestividade(datetime.date(2024, 1, 1), None))
        self.assertIsNone(JariMath.check_tempestividade(None, None))

    def test_intempestivo_um_dia_apos_prazo(self):
        prazo = datetime.date(2024, 3, 15)
        protocolo = prazo + datetime.timedelta(days=1)
        self.assertFalse(JariMath.check_tempestividade(protocolo, prazo))

    def test_string_input(self):
        self.assertTrue(JariMath.check_tempestividade("2024-06-01", "2024-06-10"))
        self.assertFalse(JariMath.check_tempestividade("2024-06-11", "2024-06-10"))


# ---------------------------------------------------------------------------
# Prescrição Intercorrente (3 anos)
# ---------------------------------------------------------------------------


class TestPrescricaoIntercorrente(TestCase):

    def test_nao_prescrito_no_aniversario(self):
        protocolo = datetime.date(2020, 1, 10)
        sessao = datetime.date(2023, 1, 10)
        prescrito, msg = JariMath.check_prescription_intercorrente(protocolo, sessao)
        self.assertFalse(prescrito)
        self.assertEqual(msg, "Prescrição intercorrente não configurada.")

    def test_prescrito_um_dia_apos_aniversario(self):
        protocolo = datetime.date(2020, 1, 10)
        sessao = datetime.date(2023, 1, 11)
        prescrito, msg = JariMath.check_prescription_intercorrente(protocolo, sessao)
        self.assertTrue(prescrito)
        self.assertEqual(msg, "Prescrição intercorrente configurada.")

    def test_exato_aniversario_nao_prescrito(self):
        protocolo = datetime.date(2017, 1, 1)
        sessao = datetime.date(2020, 1, 1)
        prescrito, _ = JariMath.check_prescription_intercorrente(protocolo, sessao)
        self.assertFalse(prescrito)

    def test_um_dia_apos_aniversario_prescrito(self):
        protocolo = datetime.date(2017, 1, 1)
        sessao = datetime.date(2020, 1, 2)
        prescrito, _ = JariMath.check_prescription_intercorrente(protocolo, sessao)
        self.assertTrue(prescrito)

    def test_29fev_bissexto_aniversario_28fev(self):
        protocolo = datetime.date(2020, 2, 29)
        sessao_ok = datetime.date(2023, 2, 28)
        prescrito, _ = JariMath.check_prescription_intercorrente(protocolo, sessao_ok)
        self.assertFalse(prescrito)

        sessao_tarde = datetime.date(2023, 3, 1)
        prescrito, _ = JariMath.check_prescription_intercorrente(protocolo, sessao_tarde)
        self.assertTrue(prescrito)

    def test_dados_insuficientes(self):
        prescrito, msg = JariMath.check_prescription_intercorrente(None, datetime.date(2024, 1, 1))
        self.assertFalse(prescrito)
        self.assertIn("Dados insuficientes", msg)

    def test_string_input(self):
        prescrito, _ = JariMath.check_prescription_intercorrente("2017-01-01", "2019-12-31")
        self.assertFalse(prescrito)
        prescrito, _ = JariMath.check_prescription_intercorrente("2017-01-01", "2020-01-02")
        self.assertTrue(prescrito)


# ---------------------------------------------------------------------------
# Prescrição Intercorrente Bienal (2 anos)
# ---------------------------------------------------------------------------


class TestPrescricaoIntercorrenteBienal(TestCase):

    def test_protocolo_anterior_2024_nao_se_aplica(self):
        """Trava de segurança: protocolo < 01/01/2024 → NÃO SE APLICA."""
        protocolo = datetime.date(2023, 12, 31)
        sessao = datetime.date(2026, 1, 1)
        prescrito, msg = JariMath.check_prescription_intercorrente_bienal(protocolo, sessao)
        self.assertFalse(prescrito)
        self.assertIn("NÃO SE APLICA", msg)

    def test_protocolo_2020_nao_se_aplica(self):
        protocolo = datetime.date(2020, 1, 10)
        sessao = datetime.date(2022, 1, 11)
        prescrito, msg = JariMath.check_prescription_intercorrente_bienal(protocolo, sessao)
        self.assertFalse(prescrito)
        self.assertIn("NÃO SE APLICA", msg)

    def test_nao_prescrito_no_aniversario(self):
        protocolo = datetime.date(2024, 1, 10)
        sessao = datetime.date(2026, 1, 10)
        prescrito, msg = JariMath.check_prescription_intercorrente_bienal(protocolo, sessao)
        self.assertFalse(prescrito)
        self.assertEqual(msg, "Prescrição intercorrente bienal não configurada.")

    def test_prescrito_um_dia_apos_aniversario(self):
        protocolo = datetime.date(2024, 1, 10)
        sessao = datetime.date(2026, 1, 11)
        prescrito, msg = JariMath.check_prescription_intercorrente_bienal(protocolo, sessao)
        self.assertTrue(prescrito)
        self.assertEqual(msg, "Prescrição intercorrente bienal configurada.")

    def test_exato_aniversario_nao_prescrito(self):
        protocolo = datetime.date(2024, 6, 15)
        sessao = datetime.date(2026, 6, 15)
        prescrito, _ = JariMath.check_prescription_intercorrente_bienal(protocolo, sessao)
        self.assertFalse(prescrito)

    def test_um_dia_apos_aniversario_prescrito(self):
        protocolo = datetime.date(2024, 6, 15)
        sessao = datetime.date(2026, 6, 16)
        prescrito, _ = JariMath.check_prescription_intercorrente_bienal(protocolo, sessao)
        self.assertTrue(prescrito)

    def test_29fev_bissexto_aniversario_28fev(self):
        protocolo = datetime.date(2024, 2, 29)
        sessao_ok = datetime.date(2026, 2, 28)
        prescrito, _ = JariMath.check_prescription_intercorrente_bienal(protocolo, sessao_ok)
        self.assertFalse(prescrito)

        sessao_tarde = datetime.date(2026, 3, 1)
        prescrito, _ = JariMath.check_prescription_intercorrente_bienal(protocolo, sessao_tarde)
        self.assertTrue(prescrito)

    def test_dados_insuficientes(self):
        prescrito, msg = JariMath.check_prescription_intercorrente_bienal(None, datetime.date(2024, 1, 1))
        self.assertFalse(prescrito)
        self.assertIn("Dados insuficientes", msg)

    def test_string_input(self):
        prescrito, _ = JariMath.check_prescription_intercorrente_bienal("2024-01-01", "2025-12-31")
        self.assertFalse(prescrito)
        prescrito, _ = JariMath.check_prescription_intercorrente_bienal("2024-01-01", "2026-01-02")
        self.assertTrue(prescrito)

    def test_protocolo_exato_01_01_2024_aplica(self):
        """Protocolo em 01/01/2024 deve aplicar a regra (não é anterior)."""
        protocolo = datetime.date(2024, 1, 1)
        sessao = datetime.date(2026, 1, 2)
        prescrito, msg = JariMath.check_prescription_intercorrente_bienal(protocolo, sessao)
        self.assertTrue(prescrito)
        self.assertEqual(msg, "Prescrição intercorrente bienal configurada.")


# ---------------------------------------------------------------------------
# Prescrição Punitiva (5 anos)
# ---------------------------------------------------------------------------


class TestPrescricaoPunitiva(TestCase):

    def test_nao_prescrito_no_aniversario(self):
        infracao = datetime.date(2016, 6, 15)
        sessao = datetime.date(2021, 6, 15)
        result, _ = JariMath.check_prescription_punitiva(infracao, sessao)
        self.assertFalse(result)

    def test_prescrito_um_dia_apos_aniversario(self):
        infracao = datetime.date(2016, 6, 15)
        sessao = datetime.date(2021, 6, 16)
        result, _ = JariMath.check_prescription_punitiva(infracao, sessao)
        self.assertTrue(result)

    def test_marcos_interruptivos_reinicia_contagem(self):
        infracao = datetime.date(2015, 1, 1)
        marco = datetime.date(2017, 1, 1)
        sessao = datetime.date(2021, 1, 1)
        result, _ = JariMath.check_prescription_punitiva(infracao, sessao, [marco])
        self.assertFalse(result)

    def test_prescrito_apos_5_anos_do_ultimo_marco(self):
        infracao = datetime.date(2015, 1, 1)
        marco = datetime.date(2017, 3, 10)
        sessao = datetime.date(2022, 3, 11)
        result, _ = JariMath.check_prescription_punitiva(infracao, sessao, [marco])
        self.assertTrue(result)

    def test_desconto_covid_estende_prazo(self):
        infracao = datetime.date(2015, 6, 1)
        sessao = datetime.date(2020, 6, 2)
        result, _ = JariMath.check_prescription_punitiva(infracao, sessao)
        self.assertTrue(result)
        result, _ = JariMath.check_prescription_punitiva(infracao, sessao, desconto_covid_dias=256)
        self.assertFalse(result)

    def test_29fev_bissexto(self):
        # 29/02/2016 + 5 anos → 01/03/2021 (2021 não é bissexto)
        infracao = datetime.date(2016, 2, 29)
        sessao_no_dia = datetime.date(2021, 3, 1)  # exato aniversário → NÃO prescrito
        result, _ = JariMath.check_prescription_punitiva(infracao, sessao_no_dia)
        self.assertFalse(result)
        sessao_depois = datetime.date(2021, 3, 2)  # dia seguinte → prescrito
        result, _ = JariMath.check_prescription_punitiva(infracao, sessao_depois)
        self.assertTrue(result)

    def test_multiplos_marcos_usa_mais_recente(self):
        infracao = datetime.date(2013, 1, 1)
        marcos = [
            datetime.date(2014, 1, 1),
            datetime.date(2016, 6, 1),
            datetime.date(2015, 3, 1),
        ]
        sessao_ok = datetime.date(2021, 6, 1)
        result, _ = JariMath.check_prescription_punitiva(infracao, sessao_ok, marcos)
        self.assertFalse(result)
        sessao_tarde = datetime.date(2021, 6, 2)
        result, _ = JariMath.check_prescription_punitiva(infracao, sessao_tarde, marcos)
        self.assertTrue(result)

    def test_5_anos_corridos(self):
        # 01/01/2015 + 5 anos = 01/01/2020. Sessão no aniversário → NÃO prescrito.
        infracao = datetime.date(2015, 1, 1)
        sessao_aniversario = datetime.date(2020, 1, 1)
        result, _ = JariMath.check_prescription_punitiva(infracao, sessao_aniversario)
        self.assertFalse(result)
        sessao_apos = datetime.date(2020, 1, 2)  # dia seguinte → prescrito
        result, _ = JariMath.check_prescription_punitiva(infracao, sessao_apos)
        self.assertTrue(result)


# ---------------------------------------------------------------------------
# Decadência — FILTRO 1
# ---------------------------------------------------------------------------


class TestDecadenciaFiltro1(TestCase):
    """FILTRO 1: infrações até 11/04/2021 — decadência NUNCA se aplica."""

    def test_hard_stop_atraso_extremo(self):
        infracao = datetime.date(2019, 1, 1)
        notificacao = datetime.date(2021, 1, 1)
        decad, relat = JariMath.check_decadencia(infracao, notificacao)
        self.assertFalse(decad)
        self.assertIn("NÃO SE APLICA", relat)

    def test_hard_stop_limite_filtro(self):
        infracao = datetime.date(2021, 4, 11)
        notificacao = datetime.date(2022, 1, 1)
        decad, relat = JariMath.check_decadencia(infracao, notificacao)
        self.assertFalse(decad)
        self.assertIn("NÃO SE APLICA", relat)


# ---------------------------------------------------------------------------
# Decadência — FILTRO 2
# ---------------------------------------------------------------------------


class TestDecadenciaFiltro2(TestCase):
    """FILTRO 2: infrações de 12/04/2021 a 21/10/2021."""

    def test_multa_e_advertencia_180_ou_360_da_infracao(self):
        casos = (  # (dias, defesa prévia, decadência)
            (180, False, False), (181, False, True), (360, True, False), (361, True, True),
            (180, None, False), (361, None, True),
        )
        for infracao in (datetime.date(2021, 4, 12), datetime.date(2021, 10, 21)):
            for tipo in ("multa", "advertencia"):
                for dias, defesa, esperado in casos:
                    with self.subTest(infracao=infracao, tipo=tipo, dias=dias, defesa=defesa):
                        decad, relat = JariMath.check_decadencia(
                            infracao, infracao + datetime.timedelta(days=dias),
                            tipo_penalidade=tipo, tem_defesa_previa=defesa)
                        self.assertEqual(decad, esperado)
                        self.assertIn(f"{dias} dias entre a infração", relat)
                        self.assertIn("Lei 14.071/2020", relat)

    def test_sem_defesa_informada_nao_presume(self):
        infracao = datetime.date(2021, 5, 1)
        decad, relat = JariMath.check_decadencia(infracao, infracao + datetime.timedelta(days=200))
        self.assertFalse(decad)
        self.assertIn("falta informar se houve defesa prévia", relat)

    def test_falta_de_flagrante_nao_muda_a_conta(self):
        infracao = datetime.date(2021, 5, 1)
        decad, _ = JariMath.check_decadencia(
            infracao, infracao + datetime.timedelta(days=200), tem_defesa_previa=False,
            tem_flagrante=False, data_conhecimento_infracao=datetime.date(2021, 6, 30))
        self.assertTrue(decad)

    def test_suspensao_nao_se_aplica(self):
        infracao = datetime.date(2021, 6, 1)
        notificacao = datetime.date(2022, 6, 1)
        decad, relat = JariMath.check_decadencia(infracao, notificacao, tipo_penalidade="suspensao")
        self.assertFalse(decad)
        self.assertIn("NÃO SE APLICA", relat)

    def test_cassacao_nao_se_aplica(self):
        infracao = datetime.date(2021, 8, 1)
        notificacao = datetime.date(2022, 8, 1)
        decad, relat = JariMath.check_decadencia(infracao, notificacao, tipo_penalidade="cassacao")
        self.assertFalse(decad)
        self.assertIn("NÃO SE APLICA", relat)


# ---------------------------------------------------------------------------
# Decadência — FILTRO 3
# ---------------------------------------------------------------------------


class TestDecadenciaFiltro3(TestCase):
    """FILTRO 3: infrações a partir de 22/10/2021."""

    def _multa(self, dias, defesa, **kw):
        return JariMath.check_decadencia(
            datetime.date(2022, 1, 1), datetime.date(2022, 1, 1) + datetime.timedelta(days=dias),
            tem_defesa_previa=defesa, **kw,
        )

    def test_multa_e_advertencia_180_ou_360_da_infracao(self):
        casos = (  # (dias, defesa prévia, decadência)
            (180, False, False), (181, False, True), (360, True, False), (361, True, True),
            (180, None, False), (361, None, True),
        )
        for tipo in ("multa", "advertencia"):
            for dias, defesa, esperado in casos:
                with self.subTest(tipo=tipo, dias=dias, defesa=defesa):
                    decad, relat = self._multa(dias, defesa, tipo_penalidade=tipo)
                    self.assertEqual(decad, esperado)
                    self.assertIn(f"{dias} dias entre a infração", relat)
                    self.assertNotIn("não verificado", relat)

    def test_multa_com_dado_faltando_nao_presume(self):
        for descricao, resultado in (
            ("falta informar se houve defesa prévia", self._multa(200, None)),
            ("anterior à infração", self._multa(-1, False)),
            ("falta a data da notificação da penalidade", JariMath.check_decadencia(
                datetime.date(2022, 1, 1), tem_defesa_previa=False)),
        ):
            with self.subTest(descricao):
                self.assertFalse(resultado[0])
                self.assertIn("Prazo não verificado", resultado[1])
                self.assertIn(descricao, resultado[1])

    def test_sem_flagrante_muda_o_inicio_e_nao_o_prazo(self):
        conhecimento = datetime.date(2022, 1, 31)  # 30 dias depois da infração
        for dias, defesa, esperado in (
            (210, False, False), (211, False, True), (390, True, False), (391, True, True),
        ):
            with self.subTest(dias=dias, defesa=defesa):
                decad, relat = self._multa(
                    dias, defesa, tem_flagrante=False, data_conhecimento_infracao=conhecimento)
                self.assertEqual(decad, esperado)
                self.assertIn("conhecimento da infração", relat)

    def _suspensao(self, dias, defesa, tipo="suspensao", conclusao=datetime.date(2022, 6, 1)):
        return JariMath.check_decadencia(
            datetime.date(2022, 1, 1), datetime.date(2022, 6, 1) + datetime.timedelta(days=dias),
            tipo_penalidade=tipo, data_conclusao_multa=conclusao,
            tem_defesa_previa=defesa,
        )

    def test_suspensao_e_cassacao_180_ou_360_da_conclusao_da_multa(self):
        casos = (  # (dias, defesa prévia, decadência)
            (180, False, False), (181, False, True), (360, True, False), (361, True, True),
            (180, None, False), (361, None, True),
        )
        for tipo in ("suspensao", "cassacao"):
            for dias, defesa, esperado in casos:
                with self.subTest(tipo=tipo, dias=dias, defesa=defesa):
                    decad, relat = self._suspensao(dias, defesa, tipo)
                    self.assertEqual(decad, esperado)
                    self.assertIn(f"{dias} dias", relat)
                    self.assertNotIn("não verificado", relat)

    def test_suspensao_com_dado_faltando_nao_presume(self):
        for descricao, resultado in (
            ("falta informar se houve defesa prévia", self._suspensao(200, None)),
            ("falta a data de conclusão", self._suspensao(900, False, conclusao=None)),
            ("anterior à conclusão", self._suspensao(-1, False)),
            ("falta a data da notificação", JariMath.check_decadencia(
                datetime.date(2022, 1, 1), tipo_penalidade="suspensao",
                data_conclusao_multa=datetime.date(2022, 6, 1), tem_defesa_previa=False)),
        ):
            with self.subTest(descricao):
                self.assertFalse(resultado[0])
                self.assertIn("Prazo não verificado", resultado[1])
                self.assertIn(descricao, resultado[1])

    def test_primeiro_dia_filtro3(self):
        infracao = datetime.date(2021, 10, 22)
        notificacao = datetime.date(2022, 6, 1)
        decad, relat = JariMath.check_decadencia(
            infracao, notificacao, tem_defesa_previa=False)
        self.assertTrue(decad)
        self.assertIn("Após 22/10/2021", relat)
