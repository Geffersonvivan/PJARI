"""
Alertas por email para eventos administrativos.
Usa console backend em dev, SMTP em prod.
"""

import logging

from django.conf import settings
from django.core.mail import send_mail

_log = logging.getLogger(__name__)


def _get_admin_emails():
    """Retorna lista de emails admin configurados."""
    email = getattr(settings, "ADMIN_EMAIL", "")
    if not email:
        return []
    return [e.strip() for e in email.split(",") if e.strip()]


def alert_novo_usuario(user):
    """Alerta admin sobre novo cadastro."""
    recipients = _get_admin_emails()
    if not recipients:
        return
    try:
        send_mail(
            subject=f"[P-JARI] Novo usuário: {user.username}",
            message=f"Novo usuário cadastrado:\n\nUsername: {user.username}\nEmail: {user.email}\n",
            from_email=None,
            recipient_list=recipients,
            fail_silently=True,
        )
    except Exception as e:
        _log.warning("[ALERT] Falha ao enviar email novo usuario: %s", e)


def alert_rag_miss(processo, query):
    """Alerta admin quando RAG retorna vazio (possível gap no acervo normativo)."""
    recipients = _get_admin_emails()
    if not recipients:
        return
    try:
        send_mail(
            subject=f"[P-JARI] RAG Miss — PA {processo.pa}",
            message=(
                f"RAG retornou resultado vazio.\n\n"
                f"PA: {processo.pa}\n"
                f"Query: {query}\n"
                f"Processo ID: {processo.id}\n"
            ),
            from_email=None,
            recipient_list=recipients,
            fail_silently=True,
        )
    except Exception as e:
        _log.warning("[ALERT] Falha ao enviar email RAG miss: %s", e)


def alert_provedor_caiu(provedor, etapa="", detalhe="", processo=None, *,
                        critico=False, janela_min=60):
    """Avisa que um provedor de IA caiu (e o sistema usou o reserva, ou travou).

    No máximo um e-mail por (provedor, etapa) a cada ``janela_min`` minutos, para
    não virar tempestade quando um provedor fica fora e cada processo tenta de novo.
    O controle usa o cache do Django; sem cache disponível, avisa assim mesmo.
    """
    recipients = _get_admin_emails()
    if not recipients:
        return
    try:
        import hashlib

        from django.core.cache import cache
        # Hash para a chave ficar sempre ASCII e sem espaços (provedor/etapa têm
        # acento e espaço — ex.: "Extração F2" — que quebram no memcached).
        bruto = f"{'crit' if critico else 'warn'}:{provedor}:{etapa}"
        chave = "alerta_provedor:" + hashlib.md5(bruto.encode("utf-8")).hexdigest()
        if not cache.add(chave, 1, janela_min * 60):
            return
    except Exception:
        pass
    pa = getattr(processo, "pa", None) or getattr(processo, "id", "")
    if critico:
        assunto = f"IA fora: {provedor}"
        fim = ("TODOS os provedores desta etapa falharam — o parecer pode estar "
               "travando ou saindo incompleto. Verifique as contas/credenciais.")
    else:
        assunto = f"Provedor de IA caiu: {provedor}"
        fim = ("O sistema seguiu pelo provedor reserva (fallback): os pareceres "
               "continuam saindo, porém mais caros e sem o cruzamento normal. "
               "Verifique a conta/credencial do provedor.")
    try:
        send_mail(
            subject=f"[P-JARI] {assunto}",
            message=(
                f"Etapa: {etapa or '—'}\n"
                f"Processo: {pa or '—'}\n"
                f"Detalhe: {detalhe or '—'}\n\n{fim}\n"
            ),
            from_email=None,
            recipient_list=recipients,
            fail_silently=True,
        )
    except Exception as e:
        _log.warning("[ALERT] Falha ao enviar email provedor caiu: %s", e)


def alert_erro_critico(subject, message):
    """Alerta genérico para erros críticos."""
    recipients = _get_admin_emails()
    if not recipients:
        return
    try:
        send_mail(
            subject=f"[P-JARI] {subject}",
            message=message,
            from_email=None,
            recipient_list=recipients,
            fail_silently=True,
        )
    except Exception as e:
        _log.warning("[ALERT] Falha ao enviar email erro critico: %s", e)
