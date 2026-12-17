"""
Celery tasks do pipeline de pareceres.

Routing:
- fast queue (default): fases 1-4
- heavy queue: fase 5 (gerar_parecer_task)

Cada task carrega o Processo, chama o service correspondente e
lida com erros/retries de forma padronizada.
"""

import logging

from celery import shared_task


_log = logging.getLogger(__name__)


def _get_processo(processo_id):
    from pareceres.models import Processo
    return Processo.objects.select_related("user").get(id=processo_id)


MSG_ERRO_INESPERADO = (
    "O processamento desta etapa falhou. Tente novamente; se continuar, fale com o suporte."
)


def _handle_result(result, task_self, processo_id, processo=None, registrar=True):
    """Trata o resultado do service: falha fica registrada para a tela e gera alerta.

    ``registrar=False`` para recusas que são regra de negócio e que a própria
    tela já mostra (o bloqueio da auditoria), não defeito do sistema.
    """
    if result.ok:
        return result.dados
    if registrar:
        from pareceres.services.falhas import registrar_falha

        registrar_falha(processo or processo_id, task_self.name.rsplit(".", 1)[-1], result.erro)
    else:
        _log.warning("[TASK] Recusado processo=%s: %s", processo_id, result.erro)
    return {"erro": result.erro}


def _iniciar(task_self, processo_id):
    """Carrega o processo e apaga a falha anterior (esta é uma nova tentativa)."""
    from pareceres.services.falhas import limpar_falha

    limpar_falha(processo_id)
    return _get_processo(processo_id)


def _repetir_ou_registrar(task_self, exc, processo_id, countdown):
    """Nova tentativa se ainda houver; na última, registra a falha e avisa."""
    if task_self.request.retries >= task_self.max_retries:
        from pareceres.services.falhas import registrar_falha

        registrar_falha(
            processo_id, task_self.name.rsplit(".", 1)[-1],
            MSG_ERRO_INESPERADO,
        )
        _log.error("[TASK] %s esgotou as tentativas — processo=%s: %s",
                   task_self.name, processo_id, exc, exc_info=True)
    raise task_self.retry(exc=exc, countdown=countdown)


@shared_task(bind=True, time_limit=480, soft_time_limit=450, max_retries=1,
             default_retry_delay=30, acks_late=False)
def extrair_documentos_task(self, processo_id):
    """Fase 2: Extrai dados dos PDFs via Gemini Files API.

    Pipeline pesado e NÃO idempotente (OCR + 2 LLMs). Por isso:
    - acks_late=False: se a task for morta no time_limit, NÃO é reentregue — evita
      reexecutar o pipeline inteiro do zero (tempestade que travava a UI).
    - max_retries=1: no máximo uma nova tentativa para erro transitório real.
    """
    from pareceres.services.service_documentos import execute

    try:
        processo = _iniciar(self, processo_id)
        result = execute(processo)
        return _handle_result(result, self, processo_id, processo)
    except Exception as exc:
        _log.error("[TASK] extrair_documentos erro: %s — processo=%s", exc, processo_id)
        _repetir_ou_registrar(self, exc, processo_id, 30 * (self.request.retries + 1))


@shared_task(bind=True, time_limit=360, max_retries=3,
             default_retry_delay=20, acks_late=True)
def calcular_admissibilidade_task(self, processo_id):
    """Fase 3: Calcula tempestividade, prescrição e decadência."""
    from pareceres.services.service_admissibilidade import execute

    _log.info("[TASK] calcular_admissibilidade RECEBIDA processo=%s retry=%s",
              processo_id, self.request.retries)
    try:
        processo = _iniciar(self, processo_id)
        _log.info("[TASK] calcular_admissibilidade fase_atual=%s processo=%s",
                  processo.fase, processo_id)
        result = execute(processo)
        _log.info("[TASK] calcular_admissibilidade resultado ok=%s processo=%s",
                  result.ok, processo_id)
        return _handle_result(result, self, processo_id, processo)
    except Exception as exc:
        _log.error("[TASK] calcular_admissibilidade erro: %s — processo=%s", exc, processo_id,
                   exc_info=True)
        _repetir_ou_registrar(self, exc, processo_id, 20 * (self.request.retries + 1))


@shared_task(bind=True, time_limit=480, max_retries=3,
             default_retry_delay=30, acks_late=True)
def extrair_teses_task(self, processo_id):
    """Fase 4a: Extrai teses defensivas do PDF → encadeia análise."""
    from pareceres.services.service_teses import execute_extracao

    try:
        processo = _iniciar(self, processo_id)
        result = execute_extracao(processo)

        if not result.ok:
            return _handle_result(result, self, processo_id, processo)

        # Encadear análise (Vertex RAG + Perplexity + Gemini)
        _log.info("[TASK] Extração OK → disparando análise processo=%s", processo_id)
        analisar_teses_task.delay(processo_id)
        return {"chained": True, "teses_count": result.dados.get("teses_count", 0)}

    except Exception as exc:
        _log.error("[TASK] extrair_teses erro: %s — processo=%s", exc, processo_id)
        _repetir_ou_registrar(self, exc, processo_id, 30 * (self.request.retries + 1))


@shared_task(bind=True, time_limit=480, max_retries=3,
             default_retry_delay=30, acks_late=True)
def analisar_teses_task(self, processo_id):
    """Fase 4b: Analisa teses via Vertex RAG + Perplexity + Gemini."""
    from pareceres.services.service_teses import execute_analise

    try:
        processo = _iniciar(self, processo_id)
        result = execute_analise(processo)
        return _handle_result(result, self, processo_id, processo)
    except Exception as exc:
        _log.error("[TASK] analisar_teses erro: %s — processo=%s", exc, processo_id)
        _repetir_ou_registrar(self, exc, processo_id, 30 * (self.request.retries + 1))


@shared_task(bind=True, time_limit=600, max_retries=2, queue="heavy",
             default_retry_delay=60, acks_late=True)
def gerar_parecer_task(self, processo_id):
    """Fase 5: Gera parecer final (queue heavy — modelo pesado)."""
    from pareceres.services.service_parecer import execute

    try:
        processo = _iniciar(self, processo_id)
        result = execute(processo)
        return _handle_result(result, self, processo_id, processo)
    except Exception as exc:
        _log.error("[TASK] gerar_parecer erro: %s — processo=%s", exc, processo_id)
        _repetir_ou_registrar(self, exc, processo_id, 60 * (self.request.retries + 1))


@shared_task(bind=True, time_limit=300, max_retries=2,
             default_retry_delay=20, acks_late=True)
def auditar_parecer_task(self, processo_id):
    """Fase 6: Auditoria/blindagem."""
    from pareceres.services.service_auditoria import execute

    _log.info("[TASK] auditar_parecer RECEBIDA processo=%s retry=%s",
              processo_id, self.request.retries)
    try:
        processo = _iniciar(self, processo_id)
        _log.info("[TASK] auditar_parecer fase_atual=%s processo=%s",
                  processo.fase, processo_id)
        result = execute(processo)
        _log.info("[TASK] auditar_parecer resultado ok=%s processo=%s erro=%s",
                  result.ok, processo_id, getattr(result, 'erro', None))
        return _handle_result(result, self, processo_id, processo, registrar=False)
    except Exception as exc:
        _log.error("[TASK] auditar_parecer erro: %s — processo=%s", exc, processo_id,
                   exc_info=True)
        _repetir_ou_registrar(self, exc, processo_id, 20 * (self.request.retries + 1))


@shared_task(queue="fast", ignore_result=True)
def gravar_audit_task(payload):
    """Grava um AuditLog de forma assíncrona (fire-and-forget, fila fast).

    Mantém a escrita de auditoria fora do caminho quente (chamadas de LLM,
    views, threads de RAG). Reaproveita gravar_audit_sync para logar falhas.
    """
    from pareceres.models import gravar_audit_sync
    gravar_audit_sync(payload)
