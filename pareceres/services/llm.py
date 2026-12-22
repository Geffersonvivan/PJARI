"""Chamada a LLM com fallback entre provedores.

Unifica o padrão "tenta o provedor A; se falhar, tenta o provedor B" usado tanto
na extração de teses (Gemini → Anthropic) quanto na geração do parecer
(Anthropic → Gemini), em vez de reimplementar o try/except em cada serviço (#6).
"""

import logging

_log = logging.getLogger(__name__)


def chamar_com_fallback(primario, secundario, *, label="", etapa="",
                        provedor_primario="", provedor_secundario="", processo=None):
    """Tenta ``primario()``; se levantar exceção OU retornar None, tenta ``secundario()``.

    Convenção dos callables: retornam o texto (``str``, possivelmente ``""``) em
    sucesso, ou ``None`` em erro — o mesmo padrão de
    ``AnthropicClient.generate_text``. Um ``""`` é um resultado VÁLIDO (ex.: o LLM
    não achou teses) e é retornado como está; só ``None``/exceção contam como
    falha do provedor.

    Quando o provedor primário cai e o reserva assume, dispara um alerta ao admin
    (``provedor_primario``/``etapa`` nomeiam o que caiu); se os dois caírem, um
    alerta crítico. Assim a degradação deixa de ser silenciosa — hoje ela só
    aparecia no rastro da IA. O alerta nunca derruba a chamada.

    Retorna o texto do primeiro provedor que responder, ou ``None`` se ambos
    falharem (o chamador então degrada graciosamente).
    """
    nomes = {"primário": provedor_primario, "fallback": provedor_secundario}
    tem_fallback = secundario is not None
    ultimo_erro = ""
    for papel, fn in (("primário", primario), ("fallback", secundario)):
        if fn is None:
            continue
        try:
            resultado = fn()
        except Exception as e:
            ultimo_erro = str(e)
            _log.error("[LLM-FALLBACK] %s: provedor %s levantou: %s", label, papel, e)
            if papel == "primário" and tem_fallback:
                _alertar(nomes["primário"], etapa, ultimo_erro, processo)
            continue
        if resultado is not None:
            if papel == "fallback":
                _log.info("[LLM-FALLBACK] %s: provedor fallback usado", label)
            return resultado
        ultimo_erro = ultimo_erro or "provedor retornou None (sem resposta)"
        _log.error("[LLM-FALLBACK] %s: provedor %s retornou None (erro)", label, papel)
        if papel == "primário" and tem_fallback:
            _alertar(nomes["primário"], etapa, "sem resposta", processo)
    _alertar(
        f"{provedor_primario or 'primário'} + {provedor_secundario or 'fallback'}",
        etapa, ultimo_erro, processo, critico=True,
    )
    return None


def _alertar(provedor, etapa, detalhe, processo, *, critico=False):
    """Encaminha ao alerta de admin, sem nunca propagar erro para a chamada de IA."""
    try:
        from core.alerts import alert_provedor_caiu
        alert_provedor_caiu(provedor, etapa=etapa, detalhe=detalhe,
                            processo=processo, critico=critico)
    except Exception as e:  # pragma: no cover
        _log.warning("[LLM-FALLBACK] falha ao alertar provedor caído: %s", e)
