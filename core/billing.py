"""
Billing views — Stripe checkout, webhook, planos page.
"""

import datetime
import logging

import stripe
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET

from .models import Subscription, UserProfile

_log = logging.getLogger(__name__)

# ── Planos ───────────────────────────────────────────────────────────────────

# Preços e volumes espelham a landing page (LP). Cada processo = 1 crédito.
# Cada plano é assinatura recorrente: mensal (month/1) ou semestral (month/6).
# O semestral concede 6x o volume mensal a cada cobrança.
PLANS = {
    "basic": {
        "title": "Básico",
        "description": "40 processos por mês",
        "price": 360.00,
        "credits": 40,
        "credits_base": 40,
        "credits_bonus": 0,
        "is_subscription": True,
        "cycle_days": 30,
        "interval": "month",
        "interval_count": 1,
    },
    "basic_sem": {
        "title": "Básico (semestral)",
        "description": "40 processos por mês · cobrado a cada 6 meses",
        "price": 1782.00,
        "credits": 240,
        "credits_base": 240,
        "credits_bonus": 0,
        "is_subscription": True,
        "cycle_days": 180,
        "interval": "month",
        "interval_count": 6,
    },
    "pro": {
        "title": "Profissional",
        "description": "80 processos por mês",
        "price": 540.00,
        "credits": 80,
        "credits_base": 80,
        "credits_bonus": 0,
        "is_subscription": True,
        "cycle_days": 30,
        "interval": "month",
        "interval_count": 1,
    },
    "pro_sem": {
        "title": "Profissional (semestral)",
        "description": "80 processos por mês · cobrado a cada 6 meses",
        "price": 2922.00,
        "credits": 480,
        "credits_base": 480,
        "credits_bonus": 0,
        "is_subscription": True,
        "cycle_days": 180,
        "interval": "month",
        "interval_count": 6,
    },
}


# ── Checkout ─────────────────────────────────────────────────────────────────


@login_required
@require_GET
def checkout_view(request):
    """Cria sessão Stripe Checkout e redireciona."""
    stripe.api_key = settings.STRIPE_SECRET_KEY

    plan_key = request.GET.get("plan", "pro")
    plan = PLANS.get(plan_key, PLANS["pro"])

    payer_email = request.user.email or f"user_{request.user.id}@pjari.com.br"

    try:
        session = stripe.checkout.Session.create(
            payment_method_types=["card"],
            customer_email=payer_email,
            client_reference_id=str(request.user.id),
            metadata={"plan_key": plan_key},
            subscription_data={
                "metadata": {"plan_key": plan_key, "user_id": str(request.user.id)},
            },
            line_items=[
                {
                    "price_data": {
                        "currency": "brl",
                        "product_data": {
                            "name": plan["title"],
                            "description": plan["description"],
                        },
                        "unit_amount": int(plan["price"] * 100),
                        "recurring": {
                            "interval": plan["interval"],
                            "interval_count": plan["interval_count"],
                        },
                    },
                    "quantity": 1,
                }
            ],
            mode="subscription",
            success_url=request.build_absolute_uri("/planos/?success=1"),
            cancel_url=request.build_absolute_uri("/planos/?cancel=1"),
        )
        return redirect(session.url)
    except Exception:
        _log.exception("Erro ao criar sessão Stripe Checkout")
        return HttpResponse("Erro ao gerar checkout. Tente novamente.", status=500)


# ── Webhook ──────────────────────────────────────────────────────────────────


@csrf_exempt
def stripe_webhook(request):
    """Recebe eventos da Stripe (checkout.session.completed)."""
    if request.method != "POST":
        return HttpResponse(status=405)

    stripe.api_key = settings.STRIPE_SECRET_KEY
    endpoint_secret = settings.STRIPE_WEBHOOK_SECRET

    if not endpoint_secret:
        _log.error("STRIPE_WEBHOOK_SECRET não configurado")
        return HttpResponse(status=400)

    sig = request.headers.get("Stripe-Signature")
    try:
        event = stripe.Webhook.construct_event(request.body, sig, endpoint_secret)
    except (ValueError, stripe.error.SignatureVerificationError):
        return HttpResponse(status=400)

    event_type = event.type if hasattr(event, "type") else event.get("type")
    obj = event.data.object if hasattr(event.data, "object") else event["data"]["object"]

    if event_type in ("checkout.session.completed", "checkout.session.async_payment_succeeded"):
        # Primeira cobrança da assinatura
        if obj.get("payment_status") == "paid":
            _process_payment(obj)
    elif event_type == "invoice.payment_succeeded":
        # Renovação recorrente — ignora a 1ª fatura (tratada no checkout)
        if obj.get("billing_reason") == "subscription_cycle":
            _process_renewal(obj)
    elif event_type == "customer.subscription.deleted":
        _process_cancellation(obj)

    return HttpResponse(status=200)


def _process_payment(session):
    """Processa pagamento confirmado."""
    user_id = session.get("client_reference_id")
    if not user_id:
        _log.warning("Webhook sem client_reference_id: %s", session.get("id"))
        return

    # Identificar plano via metadata ou amount
    plan_key = (session.get("metadata") or {}).get("plan_key")
    plan = PLANS.get(plan_key) if plan_key else None

    if not plan:
        amount_cents = int(session.get("amount_total", 0))
        plan_key, plan = next(
            ((k, v) for k, v in PLANS.items() if int(v["price"] * 100) == amount_cents),
            (None, None),
        )

    if not plan:
        _log.error("Plano não identificado para sessão %s", session.get("id"))
        return

    try:
        with transaction.atomic():
            user = User.objects.select_for_update().get(id=user_id)
            payment_id = session.get("payment_intent") or session.get("id")
            saldo_antes = user.profile.credits

            if plan["is_subscription"]:
                agora = timezone.now()
                expiracao = agora + datetime.timedelta(days=plan.get("cycle_days", 30))

                user.subscriptions.filter(is_active=True).update(is_active=False)

                Subscription.objects.create(
                    user=user,
                    plano=plan_key,
                    creditos_base=plan["credits_base"],
                    creditos_bonus=plan["credits_bonus"],
                    data_inicio=agora,
                    data_expiracao=expiracao,
                    stripe_session_id=payment_id,
                    stripe_subscription_id=session.get("subscription"),
                    is_active=True,
                )

                user.profile.credits = plan["credits"]
                user.profile.is_pro = True
                user.profile.subscription_status = "active"
                user.profile.subscription_start_at = agora
                user.profile.subscription_expires_at = expiracao
                user.profile.save(update_fields=[
                    "credits", "is_pro", "subscription_status",
                    "subscription_start_at", "subscription_expires_at",
                ])
            else:
                user.profile.credits += plan["credits"]
                user.profile.save(update_fields=["credits"])

            from core.models import MovimentoCredito
            from core.services.creditos import registrar_movimento

            registrar_movimento(
                user.id,
                user.profile.credits - saldo_antes,
                MovimentoCredito.MOTIVO_ASSINATURA,
                f"Assinatura ({plan_key})",
            )

            _log.info(
                "Pagamento processado: user=%s plano=%s valor=R$%.2f",
                user.username, plan_key, plan["price"],
            )
    except User.DoesNotExist:
        _log.error("Usuário %s não encontrado no webhook", user_id)
    except Exception:
        _log.exception("Erro ao processar pagamento webhook")


def _process_renewal(invoice):
    """Renovação recorrente da assinatura: re-concede créditos e estende validade."""
    sub_id = invoice.get("subscription")
    if not sub_id:
        _log.warning("invoice.payment_succeeded sem subscription: %s", invoice.get("id"))
        return

    sub = (
        Subscription.objects.filter(stripe_subscription_id=sub_id, is_active=True)
        .select_related("user")
        .first()
    )
    if not sub:
        _log.warning("Renovação sem assinatura local para sub %s", sub_id)
        return

    plan = PLANS.get(sub.plano)
    if not plan:
        _log.error("Plano '%s' não encontrado na renovação de %s", sub.plano, sub_id)
        return

    try:
        with transaction.atomic():
            user = User.objects.select_for_update().get(id=sub.user_id)
            agora = timezone.now()
            expiracao = agora + datetime.timedelta(days=plan.get("cycle_days", 30))

            sub.data_expiracao = expiracao
            sub.save(update_fields=["data_expiracao"])

            saldo_antes = user.profile.credits
            user.profile.credits = plan["credits"]
            user.profile.is_pro = True
            user.profile.subscription_status = "active"
            user.profile.subscription_expires_at = expiracao
            user.profile.save(update_fields=[
                "credits", "is_pro", "subscription_status", "subscription_expires_at",
            ])
            from core.models import MovimentoCredito
            from core.services.creditos import registrar_movimento

            registrar_movimento(
                user.id,
                user.profile.credits - saldo_antes,
                MovimentoCredito.MOTIVO_ASSINATURA,
                f"Renovação ({sub.plano})",
            )
            _log.info("Renovação processada: user=%s plano=%s", user.username, sub.plano)
    except User.DoesNotExist:
        _log.error("Usuário da assinatura %s não encontrado na renovação", sub_id)
    except Exception:
        _log.exception("Erro ao processar renovação")


def _process_cancellation(sub_obj):
    """Cancelamento da assinatura: desativa e remove o status PRO (mantém créditos restantes)."""
    sub_id = sub_obj.get("id")
    if not sub_id:
        return

    try:
        with transaction.atomic():
            subs = (
                Subscription.objects.filter(stripe_subscription_id=sub_id, is_active=True)
                .select_related("user")
            )
            for sub in subs:
                sub.is_active = False
                sub.save(update_fields=["is_active"])

                profile = sub.user.profile
                profile.is_pro = False
                profile.subscription_status = "canceled"
                profile.save(update_fields=["is_pro", "subscription_status"])
            _log.info("Cancelamento processado: sub=%s", sub_id)
    except Exception:
        _log.exception("Erro ao processar cancelamento")


# ── Planos page ──────────────────────────────────────────────────────────────


def planos_view(request):
    """Página de planos e preços."""
    user_credits = None
    user_is_pro = False
    plano_atual = None  # "basic" ou "pro" (família do plano ativo), se identificável
    plano_atual_nome = ""
    indicacao = None

    if request.user.is_authenticated:
        try:
            user_credits = request.user.profile.credits
            user_is_pro = request.user.profile.is_pro
        except UserProfile.DoesNotExist:
            pass
        if user_is_pro:
            sub = request.user.subscriptions.filter(is_active=True).first()
            if sub:
                plano_atual = "pro" if sub.plano.startswith("pro") else "basic"
                plano_atual_nome = sub.get_plano_display()
        from core.views import dados_indicacao

        indicacao = dados_indicacao(request.user, request)

    return render(request, "core/planos.html", {
        "plans": PLANS,
        "success": request.GET.get("success") == "1",
        "cancel": request.GET.get("cancel") == "1",
        "user_credits": user_credits,
        "user_is_pro": user_is_pro,
        "plano_atual": plano_atual,
        "plano_atual_nome": plano_atual_nome,
        "indicacao": indicacao,
    })
