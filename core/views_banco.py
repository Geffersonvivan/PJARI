"""
Tela "Banco de dados" — só para superusuário.

Três ações: ver as tabelas, rodar consulta somente leitura (na tela ou em
CSV) e baixar a exportação completa do banco.
"""

import csv
import io
import logging
import tempfile
import time

from django.contrib.auth.decorators import login_required
from django.db import DatabaseError
from django.http import FileResponse, HttpResponse, HttpResponseForbidden
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST

from core import banco

logger = logging.getLogger(__name__)

CONSULTAS_PRONTAS = [
    {
        "titulo": "Normativos carregados (base do RAG)",
        "sql": (
            "SELECT count(*) AS trechos, count(embedding) AS com_vetor, "
            "count(DISTINCT nome_arquivo) AS normas\n"
            "FROM pareceres_documentonormativo"
        ),
    },
    {
        "titulo": "Normativos por arquivo",
        "sql": (
            "SELECT nome_arquivo, count(*) AS trechos, max(pagina_inicio) AS ultima_pagina\n"
            "FROM pareceres_documentonormativo\nGROUP BY 1 ORDER BY 1"
        ),
    },
    {
        "titulo": "Processos por fase",
        "sql": "SELECT fase, count(*) AS processos\nFROM pareceres_processo\nGROUP BY 1 ORDER BY 2 DESC",
    },
    {
        "titulo": "Usuários e seus processos",
        "sql": (
            "SELECT u.id, u.email, u.is_superuser, u.date_joined::date AS desde, "
            "count(p.id) AS processos\n"
            "FROM auth_user u LEFT JOIN pareceres_processo p ON p.user_id = u.id\n"
            "GROUP BY u.id ORDER BY processos DESC"
        ),
    },
    {
        "titulo": "Uso de IA por provedor",
        "sql": (
            "SELECT provider, model_name, count(*) AS chamadas, "
            "sum(input_tokens) AS tokens_entrada, sum(output_tokens) AS tokens_saida, "
            "round(avg(latency_ms)) AS latencia_media_ms\n"
            "FROM pareceres_auditlog WHERE categoria = 'ia_request'\n"
            "GROUP BY 1, 2 ORDER BY chamadas DESC"
        ),
    },
]


def _so_superusuario(view):
    @login_required
    def interno(request, *args, **kwargs):
        if not request.user.is_superuser:
            return HttpResponseForbidden("Acesso negado.")
        return view(request, *args, **kwargs)

    interno.__name__ = view.__name__
    interno.__doc__ = view.__doc__
    return interno


def _registrar(request, acao, detalhe=""):
    """Rastro de uso: quem fez o quê. Vai para o log da aplicação."""
    logger.warning(
        "banco_admin acao=%s user_id=%s user=%s detalhe=%s",
        acao, request.user.pk, request.user.get_username(), detalhe[:2000],
    )


@_so_superusuario
@require_http_methods(["GET", "POST"])
def banco_view(request):
    contexto = {
        "consultas_prontas": CONSULTAS_PRONTAS,
        "limite_tela": banco.LIMITE_TELA,
        "limite_csv": banco.LIMITE_CSV,
        "timeout_s": banco.TIMEOUT_MS // 1000,
        "sql": "",
    }
    try:
        banco.exigir_postgres()
    except banco.BancoNaoSuportado as e:
        contexto["indisponivel"] = str(e)
        return render(request, "core/banco.html", contexto)

    if request.method == "POST":
        sql = request.POST.get("sql", "")
        contexto["sql"] = sql
        em_csv = request.POST.get("formato") == "csv"
        _registrar(request, "consulta_csv" if em_csv else "consulta", sql)
        inicio = time.monotonic()
        try:
            resultado = banco.executar_consulta(
                sql, limite=banco.LIMITE_CSV if em_csv else banco.LIMITE_TELA
            )
        except banco.ConsultaInvalida as e:
            contexto["erro"] = str(e)
        except DatabaseError as e:
            contexto["erro"] = str(e).strip() or e.__class__.__name__
        else:
            if em_csv:
                return _resposta_csv(resultado)
            contexto["resultado"] = resultado
            contexto["duracao_ms"] = int((time.monotonic() - inicio) * 1000)

    contexto["tabelas"] = banco.listar_tabelas()
    contexto["total_linhas"] = sum(t["linhas"] for t in contexto["tabelas"])
    contexto["total_bytes"] = sum(t["bytes"] for t in contexto["tabelas"])
    return render(request, "core/banco.html", contexto)


def _resposta_csv(resultado):
    saida = io.StringIO()
    escritor = csv.writer(saida)
    escritor.writerow(resultado["colunas"])
    for linha in resultado["linhas"]:
        escritor.writerow(["" if v is None else v for v in linha])
    nome = f"pjari-consulta-{timezone.localtime():%Y%m%d-%H%M%S}.csv"
    # BOM para o Excel abrir os acentos corretamente.
    resposta = HttpResponse("﻿" + saida.getvalue(), content_type="text/csv; charset=utf-8")
    resposta["Content-Disposition"] = f'attachment; filename="{nome}"'
    return resposta


@_so_superusuario
@require_POST
def banco_exportar_view(request):
    try:
        banco.exigir_postgres()
    except banco.BancoNaoSuportado as e:
        return HttpResponse(str(e), status=400, content_type="text/plain; charset=utf-8")

    # Sem `with`: quem fecha o arquivo é o FileResponse, ao terminar o envio.
    arquivo = tempfile.TemporaryFile()  # noqa: SIM115
    try:
        manifesto = banco.exportar_zip(arquivo)
    except Exception:
        arquivo.close()
        raise
    tamanho = arquivo.tell()
    arquivo.seek(0)
    _registrar(
        request, "exportacao",
        f"tabelas={len(manifesto['tabelas'])} "
        f"linhas={sum(t['linhas'] for t in manifesto['tabelas'])} bytes={tamanho}",
    )
    nome = f"pjari-banco-{timezone.localtime():%Y%m%d-%H%M}.zip"
    return FileResponse(arquivo, as_attachment=True, filename=nome, content_type="application/zip")
