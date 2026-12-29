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


# Cabeçalho do parecer: linhas de identificação antes da primeira seção.
_RE_SECAO = re.compile(
    r"^[\s*#_>-]*(?:EMENTA|RELAT[ÓO]RIO|FUNDAMENTA[ÇC][ÃA]O|ADMISSIBILIDADE)\b", re.IGNORECASE)
_RE_LINHA_CABECALHO = re.compile(
    r"^[\s*#_>-]*(?:"
    r"PARECER JARI[\s*_]*$"
    r"|(?:PROCESSO|PA|SGPE|RECORRENTE|RELATOR|DATA DA SESS[ÃA]O|RESULTADO)[\s*_]*:"
    r"|(?:DEFERIDO|INDEFERIDO|N[ÃA]O CONHECIDO)[\s*_.]*$"
    r")", re.IGNORECASE)


def sem_cabecalho(texto):
    """Parecer a partir da ementa, como é exibido e copiado no passo 6.

    O sistema do DETRAN já tem cabeçalho próprio. O que o julgador tiver escrito
    entre o cabeçalho e a ementa continua no texto; sem uma seção reconhecível,
    o texto volta como veio.
    """
    linhas = (texto or "").split("\n")
    fim = next((i for i, li in enumerate(linhas) if _RE_SECAO.match(li)), None)
    if fim is None:
        return texto or ""
    ultima = max((i for i in range(fim) if _RE_LINHA_CABECALHO.match(linhas[i])), default=None)
    if ultima is None:
        return texto
    resto = "\n".join(linhas[ultima + 1:])
    return re.sub(r"^(?:\s*(?:-{3,}|\*{3,}|_{3,})[ \t]*(?=\n))*\s*", "", resto).rstrip()
