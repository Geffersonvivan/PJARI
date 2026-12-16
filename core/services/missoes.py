"""Checklist de missões do onboarding, calculado dos dados reais do usuário."""

from core.models import Indicacao
from core.services.indicacao import PROCESSOS_PARA_DESTRAVAR, processos_resolvidos


def calcular_missoes(user):
    from pareceres.models import Documento

    processos = user.processos.all()
    n_resolvidos = processos_resolvidos(user)
    itens = [
        ("pdf", "Suba o PDF de um processo seu",
         Documento.objects.filter(processo__user=user).exists()),
        ("finalizar", "Finalize um processo até o resultado",
         processos.exclude(resultado_final="").exists()),
        ("resolver", f"Resolva {PROCESSOS_PARA_DESTRAVAR} processos ({min(n_resolvidos, PROCESSOS_PARA_DESTRAVAR)}/{PROCESSOS_PARA_DESTRAVAR})",
         n_resolvidos >= PROCESSOS_PARA_DESTRAVAR),
        ("convidar", "Convide um colega (gere seu link de indicação)",
         Indicacao.objects.filter(indicador=user).exists()),
        ("convertida", "Um convidado se cadastrou",
         Indicacao.objects.filter(indicador=user, status=Indicacao.STATUS_CONVERTIDO).exists()),
    ]
    missoes = [{"chave": c, "titulo": t, "feita": f} for c, t, f in itens]
    feitas = sum(1 for m in missoes if m["feita"])
    return {
        "missoes": missoes,
        "feitas": feitas,
        "total": len(missoes),
        "percentual": round(100 * feitas / len(missoes)),
        "completo": feitas == len(missoes),
    }
