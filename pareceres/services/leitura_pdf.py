"""Dados do passo 2 lidos do texto do PDF por regra fixa, sem IA.

Só entra o que o documento oficial diz com clareza. Ausência ou contradição deixa o
campo de fora: o julgador preenche à mão. Defesa prévia e encerramento da multa
decidem a decadência, por isso nada aqui é presumido.
"""

import datetime
import re
from collections import Counter

from .service_documentos import _parse_date_br

_I = re.IGNORECASE | re.DOTALL  # nas frases, sempre \s+: o PDF quebra linha em qualquer ponto

_RE_PAGINA = re.compile(r"^## Página (\d+)[ \t]*$", re.MULTILINE)

_RE_NUMERO = re.compile(
    r"process[oa]\s*(?:administrativo\s*)?(?:n\s*\.?\s*[°ºo]?\.?|n[úu]mero)\s*:?\s*"
    r"(\d[\d.]{2,9})\s*/\s*(\d{4})(?!\d)", _I)

# Aviso de instauração: art. 261, I (soma de pontos) ou II (infração específica).
_RE_ORIGEM = re.compile(
    r"foi\s+instaurado\s+o\s+processo\s+administrativo.{0,90}?art\.?\s*261\s*,?\s*(?:inciso\s*)?(II?)\b", _I)

# Relato da decisão do órgão. "Apresentada defesa prévia" ficou de fora: aparece também em
# "não foi apresentada" e em "caso seja apresentada".
_RE_COM_DEFESA = re.compile(
    r"foi\s+notificad\w[^.]{0,60}\sapresentou\s+defesa", _I)
_RE_SEM_DEFESA = re.compile(
    r"n[ãa]o\s+interp[ôo]s\s+defesa|n[ãa]o\s+apresentou\s+defesa|deixou\s+de\s+apresentar\s+defesa"
    r"|sem\s+apresenta[çc][ãa]o\s+de\s+defesa", _I)

# Redação do órgão de trânsito. A data citada pela defesa é alegação e não entra.
_RE_ENCERRAMENTO = re.compile(
    r"conclus[ãa]o\s+esta\s+do\s+processo\s+de\s+multa\s+que\s+ocorreu\s+em\s+(\d{2}/\d{2}/\d{4})", _I)

# Nome da peça no processo do DETRAN/SC. É a notificação que aplica a suspensão ou a cassação;
# a "Not. Penalidade" que também aparece no PDF é a da multa original.
_RE_NOTIF_DECISAO = re.compile(
    r"notifica[çc][ãa]o\s+de\s+decis[ãa]o\s*-\s*ciretran\s*-\s*protocolado\s+em:\s*(\d{2}/\d{2}/\d{4})", _I)


def _campo(texto, posicao, valor):
    """Valor com a página do PDF em que foi lido (None se o texto não tem páginas)."""
    pagina = None
    for m in _RE_PAGINA.finditer(texto, 0, posicao):
        pagina = int(m.group(1))
    return {"valor": valor, "pagina": pagina}


def _numero(texto):
    """Número mais citado. Editais listam processos de outras pessoas, então disputa não serve."""
    achados = [(f"{m.group(1).replace('.', '')}/{m.group(2)}", m.start())
               for m in _RE_NUMERO.finditer(texto)]
    votos = Counter((n.split("/")[0].lstrip("0"), n.split("/")[1]) for n, _ in achados).most_common(2)
    if not votos or (len(votos) > 1 and votos[0][1] < 2 * votos[1][1]):
        return None
    vencedor = votos[0][0]
    return next(_campo(texto, pos, n) for n, pos in achados
                if (n.split("/")[0].lstrip("0"), n.split("/")[1]) == vencedor)


def _unico(texto, regex, converter):
    """Só devolve quando todas as menções dizem a mesma coisa."""
    achados = [(converter(m.group(1)), m.start()) for m in regex.finditer(texto)]
    if len({valor for valor, _ in achados}) != 1 or achados[0][0] is None:
        return None
    return _campo(texto, achados[0][1], achados[0][0])


def _defesa_previa(texto):
    com = _RE_COM_DEFESA.search(texto)
    if not com or _RE_SEM_DEFESA.search(texto):
        return None
    return _campo(texto, com.start(), "sim")


def _data_iso(valor):
    data = _parse_date_br(valor)
    return data.isoformat() if data else None


def ler(texto: str) -> dict:
    """Campos encontrados: {campo: {"valor": ..., "pagina": ...}}. O que falta não aparece."""
    texto = texto or ""
    campos = {
        "pa": _numero(texto),
        "origem_suspensao": _unico(
            texto, _RE_ORIGEM, lambda inciso: "pontos" if inciso.upper() == "I" else "infracao"),
        "tem_defesa_previa": _defesa_previa(texto),
        "data_conclusao_multa": _unico(texto, _RE_ENCERRAMENTO, _data_iso),
        "data_np": _unico(texto, _RE_NOTIF_DECISAO, _data_iso),
    }
    return {nome: campo for nome, campo in campos.items() if campo}


def origem_suspensao(adm, leitura) -> str:
    """Origem a mostrar no passo 2: a que foi gravada ou, sem ela, a lida no PDF."""
    leitura = leitura or {}
    lida = leitura.get("origem_suspensao", {}).get("valor", "")
    if adm and adm.data_totalizacao_pontos:
        return "pontos"
    if adm and adm.data_conclusao_multa:
        # Data lida do PDF sem a origem: ninguém disse que foi por infração específica.
        so_a_data = leitura.get("data_conclusao_multa", {}).get("valor") == adm.data_conclusao_multa.isoformat()
        return lida if so_a_data and not lida else "infracao"
    return lida


def aplicar(processo, adm, leitura) -> None:
    """Preenche o que estiver vazio. O que o julgador já informou não muda."""
    valor = {nome: campo["valor"] for nome, campo in leitura.items()}
    if valor.get("pa") and not processo.pa.strip():
        processo.pa = valor["pa"]
        processo.save(update_fields=["pa"])

    if "tem_defesa_previa" in valor and adm.tem_defesa_previa is None:
        adm.tem_defesa_previa = True
    if "data_conclusao_multa" in valor and not adm.data_conclusao_multa:
        adm.data_conclusao_multa = datetime.date.fromisoformat(valor["data_conclusao_multa"])
        if valor.get("origem_suspensao") == "pontos":
            adm.data_totalizacao_pontos = adm.data_conclusao_multa
    # A data_np que chega aqui é a que a IA acabou de ler, não a do julgador.
    if adm.tipo_penalidade in ("suspensao", "cassacao"):
        if "data_np" in valor:
            adm.data_np = datetime.date.fromisoformat(valor["data_np"])
        elif adm.data_np and adm.data_instauracao and adm.data_np < adm.data_instauracao:
            adm.data_np = None  # anterior à instauração: é a notificação da multa original
    adm.save()
