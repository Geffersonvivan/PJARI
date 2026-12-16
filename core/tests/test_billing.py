"""Testes da lógica de cobrança recorrente (assinatura Stripe).

Exercitam as funções internas de billing com payloads simulados — sem chamar a
Stripe — para garantir concessão inicial, renovação recorrente e cancelamento.
"""

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from core.billing import (
    PLANS,
    _process_cancellation,
    _process_payment,
    _process_renewal,
)
from core.models import MovimentoCredito, Subscription


class BillingAssinaturaTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="julgador", password="x")
        # profile é criado por signal post_save
        self.user.profile.credits = 5
        self.user.profile.save()

    def _session(self, plan_key, sub_id="sub_test"):
        plan = PLANS[plan_key]
        return {
            "client_reference_id": str(self.user.id),
            "metadata": {"plan_key": plan_key},
            "subscription": sub_id,
            "payment_intent": "pi_test",
            "id": "cs_test",
            "amount_total": int(plan["price"] * 100),
            "payment_status": "paid",
        }

    # ── Concessão inicial ──────────────────────────────────────────────────

    def test_concessao_inicial_pro_mensal(self):
        _process_payment(self._session("pro", "sub_pro"))

        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.profile.credits, 80)
        self.assertTrue(self.user.profile.is_pro)
        self.assertEqual(self.user.profile.subscription_status, "active")

        sub = Subscription.objects.get(user=self.user, is_active=True)
        self.assertEqual(sub.plano, "pro")
        self.assertEqual(sub.stripe_subscription_id, "sub_pro")

    def test_concessao_inicial_basico_semestral_credita_240(self):
        _process_payment(self._session("basic_sem", "sub_bsem"))

        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.profile.credits, 240)
        sub = Subscription.objects.get(user=self.user, is_active=True)
        self.assertEqual(sub.plano, "basic_sem")
        # ciclo semestral ~ 180 dias
        dias = (sub.data_expiracao - sub.data_inicio).days
        self.assertGreaterEqual(dias, 179)

    # ── Renovação recorrente ───────────────────────────────────────────────

    def test_renovacao_reconcede_creditos(self):
        _process_payment(self._session("pro", "sub_pro"))
        # usuário gastou créditos ao longo do ciclo
        self.user.profile.credits = 3
        self.user.profile.save()
        exp_antes = Subscription.objects.get(stripe_subscription_id="sub_pro").data_expiracao

        _process_renewal({
            "subscription": "sub_pro",
            "id": "in_test",
            "billing_reason": "subscription_cycle",
        })

        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.profile.credits, 80)
        self.assertTrue(self.user.profile.is_pro)
        exp_depois = Subscription.objects.get(stripe_subscription_id="sub_pro").data_expiracao
        self.assertGreater(exp_depois, exp_antes)

    def test_renovacao_sem_assinatura_local_nao_quebra(self):
        # Não deve lançar nem conceder nada
        _process_renewal({
            "subscription": "sub_inexistente",
            "billing_reason": "subscription_cycle",
        })
        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.profile.credits, 5)

    # ── Cancelamento ───────────────────────────────────────────────────────

    def test_cancelamento_desativa_e_remove_pro(self):
        _process_payment(self._session("pro", "sub_pro"))

        _process_cancellation({"id": "sub_pro"})

        self.user.profile.refresh_from_db()
        self.assertFalse(self.user.profile.is_pro)
        self.assertEqual(self.user.profile.subscription_status, "canceled")
        self.assertFalse(
            Subscription.objects.filter(stripe_subscription_id="sub_pro", is_active=True).exists()
        )


class BillingExtratoTest(TestCase):
    """Pagamento e renovação gravam lançamento de assinatura no extrato."""

    def setUp(self):
        self.user = User.objects.create_user(username="assinante", password="x")
        self.user.profile.credits = 5
        self.user.profile.save()

    def _session(self, plan_key, sub_id="sub_test"):
        plan = PLANS[plan_key]
        return {
            "client_reference_id": str(self.user.id),
            "metadata": {"plan_key": plan_key},
            "subscription": sub_id,
            "payment_intent": "pi_test",
            "id": "cs_test",
            "amount_total": int(plan["price"] * 100),
            "payment_status": "paid",
        }

    def test_pagamento_gera_lancamento_assinatura(self):
        _process_payment(self._session("pro", "sub_pro"))
        mov = MovimentoCredito.objects.get(
            user=self.user, motivo=MovimentoCredito.MOTIVO_ASSINATURA
        )
        self.assertEqual(mov.delta, 75)  # 80 - 5
        self.assertEqual(mov.saldo_depois, 80)

    def test_renovacao_gera_lancamento(self):
        _process_payment(self._session("pro", "sub_pro"))
        self.user.profile.credits = 3
        self.user.profile.save()
        _process_renewal({
            "subscription": "sub_pro",
            "id": "in_test",
            "billing_reason": "subscription_cycle",
        })
        movs = MovimentoCredito.objects.filter(
            user=self.user, motivo=MovimentoCredito.MOTIVO_ASSINATURA
        ).order_by("created_at")
        self.assertEqual(movs.count(), 2)  # concessão inicial + renovação
        self.assertEqual(movs.last().delta, 77)  # 80 - 3
        self.assertEqual(movs.last().saldo_depois, 80)
