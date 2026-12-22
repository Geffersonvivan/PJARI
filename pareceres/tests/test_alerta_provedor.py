"""Quando um provedor de IA cai, o admin é avisado — a degradação deixa de ser
silenciosa (antes só aparecia no rastro da IA).

Cobrem o disparo pelo ``chamar_com_fallback`` (teses e parecer) e o próprio
``alert_provedor_caiu`` (envio de e-mail e throttle para não virar tempestade).
"""

from unittest.mock import patch

from django.core import mail
from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from pareceres.services.llm import chamar_com_fallback


class ChamarComFallbackAlertaTest(SimpleTestCase):
    def test_primario_cai_fallback_assume_avisa_sem_critico(self):
        with patch("core.alerts.alert_provedor_caiu") as alerta:
            r = chamar_com_fallback(
                lambda: (_ for _ in ()).throw(RuntimeError("402 RESOURCE_EXHAUSTED")),
                lambda: "parecer pelo reserva",
                etapa="Parecer F5", provedor_primario="Gemini",
                provedor_secundario="Anthropic",
            )
        self.assertEqual(r, "parecer pelo reserva")
        alerta.assert_called_once()
        self.assertEqual(alerta.call_args.args[0], "Gemini")
        self.assertFalse(alerta.call_args.kwargs.get("critico", False))

    def test_primario_retorna_none_tambem_avisa(self):
        with patch("core.alerts.alert_provedor_caiu") as alerta:
            r = chamar_com_fallback(
                lambda: None, lambda: "ok",
                etapa="Extração Tese F4", provedor_primario="Gemini",
                provedor_secundario="Anthropic",
            )
        self.assertEqual(r, "ok")
        alerta.assert_called_once()

    def test_ambos_caem_alerta_critico_e_retorna_none(self):
        with patch("core.alerts.alert_provedor_caiu") as alerta:
            r = chamar_com_fallback(
                lambda: (_ for _ in ()).throw(RuntimeError("gemini down")),
                lambda: (_ for _ in ()).throw(RuntimeError("anthropic down")),
                etapa="Parecer F5", provedor_primario="Anthropic",
                provedor_secundario="Gemini",
            )
        self.assertIsNone(r)
        criticos = [c for c in alerta.call_args_list if c.kwargs.get("critico")]
        self.assertEqual(len(criticos), 1)

    def test_primario_ok_nao_avisa(self):
        with patch("core.alerts.alert_provedor_caiu") as alerta:
            r = chamar_com_fallback(
                lambda: "primeiro provedor ok", lambda: "reserva",
                etapa="Parecer F5", provedor_primario="Anthropic",
                provedor_secundario="Gemini",
            )
        self.assertEqual(r, "primeiro provedor ok")
        alerta.assert_not_called()

    def test_resposta_vazia_e_valida_nao_avisa(self):
        # "" é resultado válido (ex.: nenhuma tese) — não é falha de provedor.
        with patch("core.alerts.alert_provedor_caiu") as alerta:
            r = chamar_com_fallback(
                lambda: "", lambda: "reserva",
                provedor_primario="Gemini", provedor_secundario="Anthropic",
            )
        self.assertEqual(r, "")
        alerta.assert_not_called()


@override_settings(
    ADMIN_EMAIL="chefe@pjarisc.com.br",
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
)
class AlertProvedorCaiuTest(SimpleTestCase):
    def setUp(self):
        cache.clear()
        mail.outbox = []

    def test_envia_email_com_assunto_do_provedor(self):
        from core.alerts import alert_provedor_caiu
        alert_provedor_caiu("Gemini", etapa="Parecer F5", detalhe="402")
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Gemini", mail.outbox[0].subject)
        self.assertEqual(mail.outbox[0].to, ["chefe@pjarisc.com.br"])

    def test_critico_muda_o_assunto(self):
        from core.alerts import alert_provedor_caiu
        alert_provedor_caiu("Gemini + Anthropic", etapa="Parecer F5", critico=True)
        self.assertIn("IA fora", mail.outbox[0].subject)

    def test_throttle_nao_repete_na_mesma_janela(self):
        from core.alerts import alert_provedor_caiu
        alert_provedor_caiu("Gemini", etapa="Parecer F5")
        alert_provedor_caiu("Gemini", etapa="Parecer F5")
        self.assertEqual(len(mail.outbox), 1)

    def test_etapa_diferente_avisa_de_novo(self):
        from core.alerts import alert_provedor_caiu
        alert_provedor_caiu("Gemini", etapa="Parecer F5")
        alert_provedor_caiu("Gemini", etapa="Extração F2")
        self.assertEqual(len(mail.outbox), 2)

    @override_settings(ADMIN_EMAIL="")
    def test_sem_admin_email_nao_envia(self):
        from core.alerts import alert_provedor_caiu
        alert_provedor_caiu("Gemini", etapa="Parecer F5")
        self.assertEqual(len(mail.outbox), 0)
