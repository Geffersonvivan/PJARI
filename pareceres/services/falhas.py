"""Falhas do pipeline: nada falha em silêncio.

Duas coisas acontecem quando uma etapa não termina:

1. A falha fica registrada por processo (cache compartilhado entre web e
   workers), e a tela do wizard a mostra ao julgador com a opção de tentar de
   novo, em vez de girar o spinner até o tempo limite.
2. O administrador recebe um e-mail (``core.alerts``), no máximo um por
   processo e etapa a cada 10 minutos.

Também centraliza o que conta como "a busca não trouxe nada": os clientes de
RAG devolvem frases de indisponibilidade em vez de levantar exceção, e essas
frases não podem ser tratadas como fundamentação.
"""

import logging

from django.core.cache import cache

_log = logging.getLogger(__name__)

_TTL_FALHA = 24 * 3600
_TTL_ALERTA = 10 * 60

# Frases que os clientes de busca devolvem quando NÃO há resultado.
# pareceres/integrations/vertex.py, perplexity.py e service_parecer.py.
_MARCADORES_SEM_RESULTADO = (
    "erro na busca de fundamentação normativa",
    "nenhum normativo indexado",
    "pesquisa jurisprudencial indisponível",
    "vertex ai indisponível",
    "perplexity indisponível",
)

MSG_BASE_NORMATIVA_FORA = (
    "A base normativa não respondeu, então a análise não foi feita para não "
    "sair sem fundamentação. Tente novamente em instantes."
)


def resultado_util(texto) -> bool:
    """True se ``texto`` é resultado de busca, e não um aviso de indisponibilidade."""
    limpo = (texto or "").strip()
    if not limpo:
        return False
    return not limpo.lower().startswith(_MARCADORES_SEM_RESULTADO)


def _chave(processo_id) -> str:
    return f"processo_falha:{processo_id}"


def registrar_falha(processo, etapa: str, mensagem: str, *, alertar: bool = True) -> None:
    """Guarda a falha para a tela mostrar e avisa o administrador."""
    processo_id = getattr(processo, "id", processo)
    try:
        cache.set(_chave(processo_id), {"etapa": etapa, "mensagem": mensagem}, _TTL_FALHA)
    except Exception as e:  # cache fora do ar não pode derrubar a etapa
        _log.error("[FALHA] Não foi possível registrar a falha do processo %s: %s", processo_id, e)

    _log.error("[FALHA] processo=%s etapa=%s: %s", processo_id, etapa, mensagem)

    if alertar:
        _alertar(processo_id, etapa, mensagem, getattr(processo, "user_id", None))


def falha_atual(processo_id) -> dict | None:
    """Falha registrada para o processo, ou None."""
    try:
        return cache.get(_chave(processo_id))
    except Exception:
        return None


def limpar_falha(processo_id) -> None:
    try:
        cache.delete(_chave(processo_id))
    except Exception:
        pass


def _alertar(processo_id, etapa, mensagem, user_id) -> None:
    """E-mail ao administrador, sem dados do recorrente."""
    chave = f"alerta_falha:{processo_id}:{etapa}"
    try:
        if not cache.add(chave, 1, _TTL_ALERTA):
            return
    except Exception:
        pass
    try:
        from core.alerts import alert_erro_critico

        alert_erro_critico(
            f"Falha na etapa {etapa} (processo {processo_id})",
            f"Processo ID: {processo_id}\n"
            f"Usuário ID: {user_id or '-'}\n"
            f"Etapa: {etapa}\n"
            f"Erro: {mensagem}\n",
        )
    except Exception as e:
        _log.error("[FALHA] Não foi possível enviar o alerta: %s", e)
