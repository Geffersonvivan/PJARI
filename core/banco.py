"""
Ferramentas de banco para administradores: consulta somente leitura,
exportação completa e carga de uma exportação em outro ambiente.

Só funciona em PostgreSQL. A exportação usa COPY em formato texto, que
preserva vetores (pgvector), JSON e datas sem conversão. O esquema não vai
no arquivo: ele vem das migrations, na hora de carregar.
"""

import json
import zipfile
from datetime import UTC, datetime

from django.db import connection, transaction

# Só instruções de leitura passam. A transação READ ONLY é a barreira real;
# esta lista evita comandos que não são consulta (COPY, SET, DO, VACUUM...).
PREFIXOS_PERMITIDOS = ("select", "with", "explain", "show", "table", "values")

LIMITE_TELA = 500
LIMITE_CSV = 100_000
TIMEOUT_MS = 20_000

# Dados que não saem na exportação: sessões abertas dariam acesso às contas.
TABELAS_SEM_DADOS = {"django_session"}
# Na carga, o histórico de migrations do destino é mantido.
TABELAS_NAO_CARREGADAS = {"django_migrations"}

FORMATO = "pjari-banco-v1"


class ConsultaInvalida(Exception):
    """A instrução não é uma consulta de leitura aceita."""


class BancoNaoSuportado(Exception):
    """O banco configurado não é PostgreSQL."""


def exigir_postgres():
    if connection.vendor != "postgresql":
        raise BancoNaoSuportado("Disponível apenas com PostgreSQL.")


def _q(nome: str) -> str:
    """Identificador entre aspas, seguro para compor SQL."""
    return '"' + nome.replace('"', '""') + '"'


def _tabelas(cur) -> list[str]:
    cur.execute(
        "SELECT c.relname FROM pg_class c "
        "JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = 'public' AND c.relkind = 'r' ORDER BY c.relname"
    )
    return [r[0] for r in cur.fetchall()]


def _colunas(cur, tabela: str) -> list[str]:
    """Colunas graváveis da tabela (sem as geradas), na ordem física."""
    cur.execute(
        "SELECT a.attname FROM pg_attribute a "
        "JOIN pg_class c ON c.oid = a.attrelid "
        "JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = 'public' AND c.relname = %s "
        "AND a.attnum > 0 AND NOT a.attisdropped AND a.attgenerated = '' "
        "ORDER BY a.attnum",
        [tabela],
    )
    return [r[0] for r in cur.fetchall()]


def listar_tabelas() -> list[dict]:
    """Tabelas do schema public com contagem exata e tamanho em disco."""
    exigir_postgres()
    saida = []
    with connection.cursor() as cur:
        for nome in _tabelas(cur):
            cur.execute(
                f"SELECT count(*), pg_total_relation_size('public.{_q(nome)}'::regclass) "
                f"FROM public.{_q(nome)}"
            )
            linhas, tamanho = cur.fetchone()
            saida.append({"nome": nome, "linhas": linhas, "bytes": tamanho})
    return saida


# ── Consulta somente leitura ─────────────────────────────────────────────────


def validar_consulta(sql: str) -> str:
    sql = (sql or "").strip()
    while sql.endswith(";"):
        sql = sql[:-1].rstrip()
    if not sql:
        raise ConsultaInvalida("Escreva uma consulta.")
    if ";" in sql:
        raise ConsultaInvalida(
            "Uma instrução por vez: remova o ponto e vírgula do meio da consulta."
        )
    primeira = sql.split(None, 1)[0].lower().lstrip("(")
    if primeira not in PREFIXOS_PERMITIDOS:
        raise ConsultaInvalida(
            "Só consultas de leitura: comece com SELECT, WITH, EXPLAIN, SHOW, TABLE ou VALUES."
        )
    return sql


def _celula(valor):
    if valor is None:
        return None
    if isinstance(valor, (bytes, memoryview)):
        return "\\x" + bytes(valor).hex()
    if isinstance(valor, (dict, list)):
        return json.dumps(valor, ensure_ascii=False, default=str)
    if hasattr(valor, "tolist"):  # vetor do pgvector (numpy)
        return json.dumps(valor.tolist())
    return str(valor)


def executar_consulta(sql: str, limite: int = LIMITE_TELA) -> dict:
    """
    Roda uma consulta em transação READ ONLY com tempo máximo.

    A transação é sempre desfeita no fim, então nada do que a consulta fizer
    persiste. Retorna colunas, linhas (até `limite`) e se houve corte.
    """
    exigir_postgres()
    sql = validar_consulta(sql)
    with transaction.atomic():
        with connection.cursor() as cur:
            cur.execute("SET TRANSACTION READ ONLY")
            cur.execute(f"SET LOCAL statement_timeout = {int(TIMEOUT_MS)}")
            cur.execute(sql)
            colunas = [d[0] for d in cur.description] if cur.description else []
            brutas = cur.fetchmany(limite + 1) if cur.description else []
        transaction.set_rollback(True)
    cortado = len(brutas) > limite
    linhas = [[_celula(v) for v in linha] for linha in brutas[:limite]]
    return {"sql": sql, "colunas": colunas, "linhas": linhas, "cortado": cortado}


# ── Exportação ───────────────────────────────────────────────────────────────


def exportar_zip(arquivo) -> dict:
    """
    Grava em `arquivo` (objeto binário) um zip com os dados de todas as
    tabelas e um manifest.json. Retorna o manifesto.
    """
    exigir_postgres()
    externa = not connection.in_atomic_block
    manifesto = {
        "formato": FORMATO,
        "gerado_em": datetime.now(UTC).isoformat(timespec="seconds"),
        "tabelas": [],
        "migrations": [],
    }
    with transaction.atomic():
        with connection.cursor() as cur:
            if externa:
                # Uma fotografia só para todas as tabelas.
                cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            cur.execute("SHOW server_version")
            manifesto["postgres"] = cur.fetchone()[0]
            cur.execute("SELECT current_database()")
            manifesto["banco"] = cur.fetchone()[0]
            cur.execute("SELECT app, name FROM django_migrations ORDER BY app, name")
            manifesto["migrations"] = [f"{a}.{n}" for a, n in cur.fetchall()]

            with zipfile.ZipFile(arquivo, "w", zipfile.ZIP_DEFLATED) as zf:
                for tabela in _tabelas(cur):
                    colunas = _colunas(cur, tabela)
                    item = {"nome": tabela, "colunas": colunas, "linhas": 0, "dados": True}
                    if tabela in TABELAS_SEM_DADOS or not colunas:
                        item["dados"] = False
                        manifesto["tabelas"].append(item)
                        continue
                    cur.execute(f"SELECT count(*) FROM public.{_q(tabela)}")
                    item["linhas"] = cur.fetchone()[0]
                    lista = ", ".join(_q(c) for c in colunas)
                    with (
                        zf.open(f"tabelas/{tabela}.copy", "w") as destino,
                        cur.copy(f"COPY public.{_q(tabela)} ({lista}) TO STDOUT") as copia,
                    ):
                        for bloco in copia:
                            destino.write(bloco)
                    manifesto["tabelas"].append(item)
                zf.writestr(
                    "manifest.json",
                    json.dumps(manifesto, ensure_ascii=False, indent=2),
                )
        transaction.set_rollback(True)
    return manifesto


# ── Carga (uso local) ────────────────────────────────────────────────────────


class CargaInvalida(Exception):
    """O arquivo não serve para este banco."""


def ler_manifesto(caminho) -> dict:
    with zipfile.ZipFile(caminho) as zf:
        try:
            manifesto = json.loads(zf.read("manifest.json"))
        except KeyError:
            raise CargaInvalida("Arquivo sem manifest.json: não é uma exportação do P-JARI.")
    if manifesto.get("formato") != FORMATO:
        raise CargaInvalida(f"Formato desconhecido: {manifesto.get('formato')!r}.")
    return manifesto


def conferir_carga(manifesto: dict) -> dict:
    """Compara o manifesto com o banco atual. Retorna problemas e avisos."""
    exigir_postgres()
    problemas, avisos = [], []
    with connection.cursor() as cur:
        locais = set(_tabelas(cur))
        for item in manifesto["tabelas"]:
            nome = item["nome"]
            if not item.get("dados") or nome in TABELAS_NAO_CARREGADAS:
                continue
            if nome not in locais:
                problemas.append(f"tabela {nome} não existe neste banco")
                continue
            faltam = set(item["colunas"]) - set(_colunas(cur, nome))
            if faltam:
                problemas.append(f"tabela {nome}: faltam as colunas {sorted(faltam)}")
        cur.execute("SELECT app, name FROM django_migrations")
        aplicadas = {f"{a}.{n}" for a, n in cur.fetchall()}
    origem = set(manifesto.get("migrations", []))
    if origem - aplicadas:
        avisos.append(
            f"{len(origem - aplicadas)} migration(s) da origem não aplicadas aqui: "
            + ", ".join(sorted(origem - aplicadas)[:5])
        )
    if aplicadas - origem:
        avisos.append(
            f"{len(aplicadas - origem)} migration(s) daqui não existiam na origem: "
            + ", ".join(sorted(aplicadas - origem)[:5])
        )
    return {"problemas": problemas, "avisos": avisos}


def carregar_zip(caminho) -> list[dict]:
    """
    Substitui os dados do banco atual pelos do arquivo exportado.

    APAGA o conteúdo das tabelas presentes no arquivo. Tudo em uma transação:
    se qualquer tabela falhar, nada muda.
    """
    exigir_postgres()
    manifesto = ler_manifesto(caminho)
    conferencia = conferir_carga(manifesto)
    if conferencia["problemas"]:
        raise CargaInvalida("; ".join(conferencia["problemas"]))

    itens = [
        t for t in manifesto["tabelas"]
        if t.get("dados") and t["nome"] not in TABELAS_NAO_CARREGADAS
    ]
    resultado = []
    with zipfile.ZipFile(caminho) as zf, transaction.atomic(), connection.cursor() as cur:
        # Resolve checagens adiadas que já estejam pendentes na transação;
        # sem isso o TRUNCATE é recusado.
        cur.execute("SET CONSTRAINTS ALL IMMEDIATE")
        # Desliga a checagem de chave estrangeira durante a carga, para
        # não depender da ordem das tabelas. Exige superusuário do banco.
        cur.execute("SET LOCAL session_replication_role = replica")
        nomes = ", ".join(f"public.{_q(t['nome'])}" for t in itens)
        if nomes:
            cur.execute(f"TRUNCATE {nomes} CASCADE")
        for item in itens:
            tabela = item["nome"]
            lista = ", ".join(_q(c) for c in item["colunas"])
            with zf.open(f"tabelas/{tabela}.copy") as origem, cur.copy(
                f"COPY public.{_q(tabela)} ({lista}) FROM STDIN"
            ) as copia:
                while bloco := origem.read(1 << 16):
                    copia.write(bloco)
            cur.execute(f"SELECT count(*) FROM public.{_q(tabela)}")
            carregadas = cur.fetchone()[0]
            resultado.append(
                {"nome": tabela, "esperadas": item["linhas"], "carregadas": carregadas}
            )
            # Reposiciona as sequências (id automático) depois do maior valor.
            for coluna in item["colunas"]:
                cur.execute(
                    "SELECT pg_get_serial_sequence(%s, %s)",
                    [f"public.{_q(tabela)}", coluna],
                )
                seq = cur.fetchone()[0]
                if seq:
                    cur.execute(
                        f"SELECT setval(%s, COALESCE(MAX({_q(coluna)}), 1), "
                        f"MAX({_q(coluna)}) IS NOT NULL) FROM public.{_q(tabela)}",
                        [seq],
                    )
    return resultado
