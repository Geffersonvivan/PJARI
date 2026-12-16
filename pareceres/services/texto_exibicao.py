"""Limpeza de texto técnico para exibição ao advogado (só na tela; o texto salvo não muda)."""
import re

# Linha inteira só com placeholder: [DECISAO_ADMISSIBILIDADE_X:VALOR]
_RE_LINHA_PLACEHOLDER = re.compile(r"^[ \t]*\[DECISAO_[A-Z_]+(?::[A-Z_]+)?\][ \t]*\n?", re.MULTILINE)
_RE_PLACEHOLDER_INLINE = re.compile(r"\s*\[DECISAO_[A-Z_]+(?::[A-Z_]+)?\]")
_RE_COLCHETE_VALOR = re.compile(
    r"\[(NÃO CONFIGURADA|CONFIGURADA|NÃO SE APLICA|SIM|NÃO)\]", re.IGNORECASE
)
_RE_PYTHON = re.compile(r"\bPython\b")
_RE_DATA_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")


def limpar_texto_admissibilidade(texto):
    if not texto:
        return texto
    texto = _RE_LINHA_PLACEHOLDER.sub("", texto)
    texto = _RE_PLACEHOLDER_INLINE.sub("", texto)
    texto = _RE_COLCHETE_VALOR.sub(lambda m: m.group(1), texto)
    texto = _RE_PYTHON.sub("sistema", texto)
    texto = _RE_DATA_ISO.sub(lambda m: f"{m.group(3)}/{m.group(2)}/{m.group(1)}", texto)
    return re.sub(r"\n{3,}", "\n\n", texto).strip()
