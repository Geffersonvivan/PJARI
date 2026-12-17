"""Rastro de depuração da IA.

Guarda, por chamada, o prompt enviado, a resposta crua e (quando pedido) o resumo
do raciocínio do modelo. Desligado por padrão: só grava para processos cujo dono
tem ``profile.rastro_ia`` ligado. Nada aqui pode derrubar a chamada de IA: todo
erro é engolido e vai para o log.
"""

import logging
from datetime import timedelta

from django.utils import timezone

_log = logging.getLogger(__name__)

DIAS_RETENCAO = 30
MAX_CHARS = 400_000


def _perfil(processo):
    user = getattr(processo, "user", None)
    return getattr(user, "profile", None) if user else None


def ativo(processo) -> bool:
    try:
        return getattr(_perfil(processo), "rastro_ia", False) is True
    except Exception:
        return False


def raciocinio_ativo(processo) -> bool:
    try:
        p = _perfil(processo)
        return p is not None and p.rastro_ia is True and p.rastro_ia_raciocinio is True
    except Exception:
        return False


def _texto(valor) -> str:
    if valor is None:
        return ""
    s = valor if isinstance(valor, str) else str(valor)
    if len(s) > MAX_CHARS:
        s = s[:MAX_CHARS] + f"\n... [cortado: {len(s) - MAX_CHARS} caracteres]"
    return s.replace("\x00", "")


def descrever_conteudo(conteudo) -> str:
    """Transforma o conteúdo enviado ao modelo em texto legível.

    Texto vai inteiro; imagem, PDF e arquivo enviado viram uma marcação curta
    (não se guarda o binário).
    """
    if isinstance(conteudo, str):
        return conteudo
    if isinstance(conteudo, dict):
        if "parts" in conteudo:
            return descrever_conteudo(conteudo["parts"])
        if isinstance(conteudo.get("text"), str):
            return conteudo["text"]
        if conteudo.get("type") in ("image", "document"):
            return f"[{conteudo['type']} anexado]"
        if "content" in conteudo:
            return descrever_conteudo(conteudo["content"])
        return str({k: v for k, v in conteudo.items() if k != "source"})
    if isinstance(conteudo, (list, tuple)):
        return "\n\n".join(descrever_conteudo(c) for c in conteudo)
    nome = getattr(conteudo, "name", None) or type(conteudo).__name__
    return f"[arquivo anexado: {nome}]"


def gravar(processo, etapa, *, provider, model_name="", sistema="", usuario="",
           resposta="", raciocinio="", erro="", extras=None, latency_ms=0):
    """Grava um registro do rastro, se o rastro estiver ligado para o processo."""
    if not processo or not ativo(processo):
        return
    try:
        from pareceres.models import RastroIA

        agora = timezone.now()
        RastroIA.objects.filter(expira_em__lt=agora).delete()
        RastroIA.objects.create(
            processo=processo,
            etapa=str(etapa)[:80],
            provider=str(provider)[:40],
            model_name=str(model_name or "")[:80],
            prompt_sistema=_texto(sistema),
            prompt_usuario=_texto(descrever_conteudo(usuario)),
            resposta=_texto(resposta),
            raciocinio=_texto(raciocinio),
            erro=_texto(erro),
            extras=extras or {},
            latency_ms=int(latency_ms or 0),
            expira_em=agora + timedelta(days=DIAS_RETENCAO),
        )
    except Exception as e:
        _log.error("[RASTRO] falha ao gravar etapa=%s: %s", etapa, e)


def limpar_expirados() -> int:
    from pareceres.models import RastroIA

    apagados, _ = RastroIA.objects.filter(expira_em__lt=timezone.now()).delete()
    return apagados


# ── Leitura das respostas dos provedores ─────────────────────────────────────

def anthropic_partes(response):
    """(texto, raciocínio, extras) de uma resposta da Anthropic."""
    texto, pensamento = [], []
    for bloco in getattr(response, "content", None) or []:
        tipo = getattr(bloco, "type", "")
        if tipo == "text":
            texto.append(getattr(bloco, "text", "") or "")
        elif tipo == "thinking":
            pensamento.append(getattr(bloco, "thinking", "") or "")
    return "\n".join(texto), "\n\n".join(p for p in pensamento if p), {
        "stop_reason": getattr(response, "stop_reason", None),
    }


def gemini_partes(response):
    """(texto, raciocínio, extras) de uma resposta do Gemini."""
    texto, pensamento, motivo = [], [], None
    try:
        for cand in getattr(response, "candidates", None) or []:
            motivo = str(getattr(cand, "finish_reason", "") or "") or motivo
            partes = getattr(getattr(cand, "content", None), "parts", None) or []
            for parte in partes:
                t = getattr(parte, "text", None)
                if not t:
                    continue
                (pensamento if getattr(parte, "thought", False) else texto).append(t)
    except Exception:
        pass
    if not texto:
        try:
            texto = [response.text or ""]
        except Exception:
            texto = []
    return "".join(texto), "\n\n".join(pensamento), {"finish_reason": motivo}
