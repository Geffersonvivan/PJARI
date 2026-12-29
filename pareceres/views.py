import json
import logging
import os
import urllib.parse

from django.contrib.auth.decorators import login_required
from django.core.files.storage import default_storage
from django.http import Http404, JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from core.services.jari import JariInvalida, jari_do_usuario, salvar_jari

from .estado import FaseProcesso
from .services import leitura_pdf
from .services.falhas import limpar_falha
from .services.liberacao import (
    MSG_SEM_CREDITO, SemCredito, liberar_parecer, pode_liberar,
)
from .services.texto_exibicao import limpar_texto_admissibilidade, sem_cabecalho
from .models import (
    Admissibilidade, BancoTese, ChatMessage, ComentarioForum, Documento,
    Parecer, Pasta, PostForum, Processo, log_audit, log_ia_request,
)
from .validacao import (
    ErroValidacao,
    erros_to_response,
    validar_admissibilidade,
    validar_dados_extraidos,
    validar_numero_processo,
    validar_parecer,
    validar_teses,
)

_log = logging.getLogger(__name__)


# ── Páginas HTML ──────────────────────────────────────────────────────────────


MESES = [
    (1, "Janeiro"), (2, "Fevereiro"), (3, "Março"), (4, "Abril"),
    (5, "Maio"), (6, "Junho"), (7, "Julho"), (8, "Agosto"),
    (9, "Setembro"), (10, "Outubro"), (11, "Novembro"), (12, "Dezembro"),
]


def _garantir_pastas_mensais(user):
    """Cria as 12 pastas mensais se não existirem."""
    existentes = set(user.pastas.values_list("nome", flat=True))
    for pos, (num, nome) in enumerate(MESES):
        label = f"{num:02d} - {nome}"
        if label not in existentes:
            Pasta.objects.create(user=user, nome=label, posicao=pos)


def _pastas_para_barra(user):
    """Pastas mensais com processos agrupados por sessão — barra de pastas (home
    e, ao salvar, no topo do passo 6 do wizard)."""
    pastas = list(user.pastas.prefetch_related("processos").order_by("posicao"))
    mes_atual = timezone.localdate().month
    for pasta in pastas:
        procs = list(pasta.processos.all())
        pasta.grupos_sessao = _agrupar_por_sessao(procs)
        pasta.total_processos = len(procs)
        pasta.n_deferidos = sum(1 for p in procs if p.resultado_final == "DEFERIDO")
        pasta.n_indeferidos = sum(1 for p in procs if p.resultado_final == "INDEFERIDO")
        pasta.is_current = pasta.posicao == mes_atual - 1
    return pastas


@login_required
def home(request):
    """Página inicial — 12 pastas mensais com processos finalizados."""
    _garantir_pastas_mensais(request.user)

    # Guia rápido (onboarding): abre sozinho no 1º acesso de quem ainda não tem processo.
    try:
        perfil = request.user.profile
    except Exception:
        perfil = None
    tem_processo = request.user.processos.exists()
    if perfil is not None and not perfil.guia_visto and not tem_processo:
        perfil.guia_visto = True
        perfil.save(update_fields=["guia_visto"])
        return redirect("pareceres:simulacao")
    ctx = {"pastas": _pastas_para_barra(request.user)}
    ctx.update(_painel_advogado(request.user))
    ctx.update(_onboarding(request))
    # Banner de boas-vindas do convidado recém-indicado (mostrado uma vez).
    ctx["boas_vindas_indicacao"] = request.session.pop("indicacao_boas_vindas", False)
    # Aviso ao indicador de que ganhou créditos por novos cadastros (uma vez por conversão).
    from core.services.indicacao import avisos_indicador_pendentes
    ctx["aviso_indicador"] = avisos_indicador_pendentes(request.user)
    # Aviso do guia rápido: fica até o usuário concluir o guia ou marcar "ocultar aviso".
    ctx["tem_processo"] = tem_processo
    ctx["guia_visto"] = bool(perfil and perfil.guia_visto)
    ctx["mostrar_aviso_guia"] = (
        perfil is not None and not perfil.guia_aviso_oculto and not perfil.guia_concluido
    )
    return render(request, "pareceres/home.html", ctx)


@login_required
def simulacao(request):
    """Simulação guiada do fluxo (6 passos) com um caso de exemplo fake.

    Nada é salvo e não gasta crédito: é só uma demonstração. A data da sessão de
    julgamento é sempre a próxima sexta-feira do calendário do usuário, e as datas
    do caso de exemplo derivam dela, para ficar sempre atual.
    """
    import datetime as _dt
    hoje = timezone.localdate()
    delta = (4 - hoje.weekday()) % 7 or 7  # 4 = sexta-feira; sempre uma sexta futura
    data_sessao = hoje + _dt.timedelta(days=delta)
    data_infracao = data_sessao - _dt.timedelta(days=150)
    data_notificacao = data_infracao + _dt.timedelta(days=55)
    prazo_final = data_notificacao + _dt.timedelta(days=30)
    data_recurso = data_notificacao + _dt.timedelta(days=12)

    # Marca que o usuário já viu o guia (controla o auto-abrir no 1º acesso).
    try:
        perfil = request.user.profile
    except Exception:
        perfil = None
    if perfil is not None and not perfil.guia_visto:
        perfil.guia_visto = True
        perfil.save(update_fields=["guia_visto"])

    ctx = {
        "data_sessao": data_sessao,
        "data_infracao": data_infracao,
        "data_notificacao": data_notificacao,
        "prazo_final": prazo_final,
        "data_recurso": data_recurso,
        "tem_processo": request.user.processos.exists(),
    }
    return render(request, "pareceres/simulacao.html", ctx)


@login_required
@require_POST
def guia_concluir(request):
    """Marca o guia rápido como concluído (chamado quando o usuário chega ao fim)."""
    try:
        perfil = request.user.profile
    except Exception:
        perfil = None
    if perfil is not None and not perfil.guia_concluido:
        perfil.guia_concluido = True
        perfil.save(update_fields=["guia_concluido"])
    return JsonResponse({"ok": True})


@login_required
@require_POST
def guia_aviso_ocultar(request):
    """Oculta de vez o aviso do guia rápido na home."""
    try:
        perfil = request.user.profile
    except Exception:
        perfil = None
    if perfil is not None and not perfil.guia_aviso_oculto:
        perfil.guia_aviso_oculto = True
        perfil.save(update_fields=["guia_aviso_oculto"])
    return redirect("pareceres:home")


def _onboarding(request):
    """Checklist de missões (durante o trial) e flag do tour do 1º acesso."""
    from core.services.missoes import calcular_missoes
    from core.views import dados_indicacao

    user = request.user
    try:
        profile = user.profile
    except Exception:
        return {"mostrar_tour": False, "missoes_visivel": False}
    ctx = {"mostrar_tour": not profile.has_seen_tour, "missoes_visivel": False}
    # Trial = ainda sem plano pago. Some quando todas as missões foram feitas.
    if not profile.is_pro:
        m = calcular_missoes(user)
        if not m["completo"]:
            ctx["missoes_visivel"] = True
            ctx["missoes"] = m
            ctx["indicacao"] = dados_indicacao(user, request)
    return ctx


RESULTADOS_FINAIS = ("DEFERIDO", "INDEFERIDO")
# Todos os desfechos finais (inclui "Não Conhecido") — para contar concluídos.
RESULTADOS_CONCLUIDOS = ("DEFERIDO", "INDEFERIDO", "NAO_CONHECIDO")


def _painel_advogado(user):
    """Números do painel da home: do próprio usuário (A) e um dado agregado anônimo (B).

    Só usa dados que existem de verdade. Sem créditos exibíveis (perfil ausente)
    o card some, em vez de mostrar um número inventado.
    """
    meus = user.processos.filter(resultado_final__in=RESULTADOS_FINAIS)
    n_deferidos = meus.filter(resultado_final="DEFERIDO").count()
    n_indeferidos = meus.filter(resultado_final="INDEFERIDO").count()

    creditos_ilimitado = False
    creditos = None
    try:
        profile = user.profile
    except Exception:
        profile = None
    if profile is not None:
        if profile.creditos_infinitos:
            creditos_ilimitado = True
        else:
            creditos = profile.credits

    comunidade_fato = _fato_comunidade()

    return {
        "painel_resolvidos": n_deferidos + n_indeferidos,
        "painel_deferidos": n_deferidos,
        "painel_indeferidos": n_indeferidos,
        "painel_creditos": creditos,
        "painel_creditos_ilimitado": creditos_ilimitado,
        "comunidade_fato": comunidade_fato,
    }


# Amostra mínima para exibir proporção/média da plataforma (com 1 ou 2 casos o
# número seria enganoso).
MIN_AMOSTRA_COMUNIDADE = 5


def _formatar_duracao(segundos):
    segundos = int(round(segundos))
    if segundos < 60:
        return f"{segundos} segundos"
    minutos, resto = divmod(segundos, 60)
    return f"{minutos} min {resto:02d} s" if resto else f"{minutos} min"


def _fatos_comunidade():
    """Dados agregados de TODOS os usuários. Itens sem dado suficiente ficam de fora.

    Nunca inclui contagem de pessoas (isso fica só no painel de admin).
    Cada item: {"antes", "destaque", "depois"} (o destaque sai em negrito).
    """
    from django.db.models import Count, Q

    from pareceres.models import AuditLog

    fatos = []
    # Concluídos = todos os desfechos finais, inclusive "Não Conhecido".
    concluidos = Processo.objects.filter(
        resultado_final__in=RESULTADOS_CONCLUIDOS
    ).count()
    if concluidos:
        fatos.append({
            "antes": "", "destaque": str(concluidos),
            "depois": f" recurso{'s' if concluidos != 1 else ''} já concluído{'s' if concluidos != 1 else ''} no P-JARI",
        })

    # Desfecho só entre os recursos julgados no mérito (deferido/indeferido);
    # os "Não Conhecido" ficam fora do percentual de propósito.
    merito = Processo.objects.filter(resultado_final__in=RESULTADOS_FINAIS).aggregate(
        total=Count("id"),
        deferidos=Count("id", filter=Q(resultado_final="DEFERIDO")),
    )
    total_merito, deferidos = merito["total"], merito["deferidos"]
    if total_merito >= MIN_AMOSTRA_COMUNIDADE:
        pct_def = round(100 * deferidos / total_merito)
        fatos.append({"antes": "Dos recursos julgados no mérito, ",
                      "destaque": f"{pct_def}%",
                      "depois": " resultaram em deferimento"})
        fatos.append({"antes": "Dos recursos julgados no mérito, ",
                      "destaque": f"{100 - pct_def}%",
                      "depois": " resultaram em indeferimento"})

    # Tempo do parecer: duração total da geração, gravada no log "parecer_gerado".
    tempos = []
    for dados in (
        AuditLog.objects.filter(categoria="fase", fase="parecer_gerado")
        .order_by("-timestamp").values_list("dados", flat=True)[:500]
    ):
        v = (dados or {}).get("latency_s")
        if isinstance(v, (int, float)) and v > 0:
            tempos.append(v)
    if len(tempos) >= MIN_AMOSTRA_COMUNIDADE:
        fatos.append({"antes": "Um parecer fica pronto em ",
                      "destaque": _formatar_duracao(sum(tempos) / len(tempos)),
                      "depois": ", em média"})
    return fatos


def _fato_comunidade():
    """Um dado agregado sorteado a cada carregamento (ou None se não houver dado)."""
    import random

    fatos = _fatos_comunidade()
    return random.choice(fatos) if fatos else None



def _agrupar_por_sessao(processos):
    """Agrupa processos (já em memória, via prefetch) por data_sessao.

    Mais recente primeiro; "Sem data de sessão" por último. Cada grupo traz
    `valor` (YYYY-MM-DD ou "sem-data") e `tem_finalizado` para o link do relatório.
    """
    por_data = {}
    for proc in processos:
        por_data.setdefault(proc.data_sessao, []).append(proc)
    grupos = []
    for data in sorted((d for d in por_data if d), reverse=True):
        grupos.append((data, data.isoformat(), por_data[data]))
    if None in por_data:
        grupos.append((None, "sem-data", por_data[None]))
    return [
        {
            "data": data,
            "valor": valor,
            "processos": procs,
            "tem_finalizado": any(p.resultado_final for p in procs),
        }
        for data, valor, procs in grupos
    ]


MAX_PROCESSOS_ANONIMOS = 2


def _get_processo_or_404(request, pk):
    """Busca processo por user autenticado OU session_key anônima."""
    if request.user.is_authenticated:
        return get_object_or_404(Processo, pk=pk, user=request.user)
    session_key = request.session.session_key
    if session_key:
        return get_object_or_404(Processo, pk=pk, session_key=session_key, user__isnull=True)
    raise Http404


def processo_novo(request):
    """Cria novo processo — autenticado ou anônimo (até MAX_PROCESSOS_ANONIMOS).

    GET  → cria e redireciona pro wizard (fluxo do botão "Iniciar").
    POST → cria e devolve {"ok": True, "pk": …} em JSON (upload direto da home).
    """
    is_ajax = request.method == "POST"

    if request.user.is_authenticated:
        processo = Processo.objects.create(user=request.user)
    else:
        # Anônimo — garantir session
        if not request.session.session_key:
            request.session.create()
        sk = request.session.session_key

        count = Processo.objects.filter(session_key=sk, user__isnull=True).count()
        if count >= MAX_PROCESSOS_ANONIMOS:
            if is_ajax:
                return JsonResponse({"error": "login_required"}, status=403)
            return redirect("/?login_required=1")

        processo = Processo.objects.create(session_key=sk)

    if is_ajax:
        return JsonResponse({"ok": True, "pk": processo.pk})
    return redirect("pareceres:processo_wizard", pk=processo.pk)


def processo_wizard(request, pk):
    """View principal do wizard — renderiza o stepper."""
    processo = _get_processo_or_404(request, pk)

    # ── Auto-recovery do PARECER ────────────────────────────────────────────
    # A geração roda na fila heavy; se o worker morre (ex.: restart de deploy),
    # a task não-ackada só é reentregue após o visibility_timeout do Redis (~1h)
    # e o front fica preso em "Gerando parecer...". Enquanto os workers rodam no
    # mesmo container do web (ver separação futura), um reload aqui recupera:
    #   - Se o Parecer já foi criado (task morreu no fim) → avança p/ AUDITORIA.
    #   - Senão, se está parado há > limiar → re-dispara a task (get_or_create no
    #     service torna o re-disparo idempotente).
    if processo.fase in (FaseProcesso.PARECER, FaseProcesso.PARECER_GERANDO):
        import datetime as _dt
        from django.utils import timezone
        tem_parecer = Parecer.objects.filter(
            processo=processo, texto_ia__isnull=False
        ).exclude(texto_ia="").exists()
        if tem_parecer:
            processo.fase = FaseProcesso.AUDITORIA
            processo.save(update_fields=["fase"])
            _log.info("[RECOVERY] Processo %s tinha Parecer mas fase presa — avançado p/ AUDITORIA", pk)
        elif processo.updated_at < timezone.now() - _dt.timedelta(seconds=180):
            _log.info("[RECOVERY] Processo %s preso em %s há >180s — re-disparando parecer",
                      pk, processo.fase)
            try:
                from .tasks import gerar_parecer_task
                limpar_falha(processo.id)
                gerar_parecer_task.delay(processo.id)
            except Exception as e:
                _log.error("[RECOVERY] Falha ao re-disparar parecer processo=%s: %s", pk, e)

    passo_atual = FaseProcesso.passo_wizard(processo.fase)

    docs = {
        d.tipo: True
        for d in processo.documentos.only("tipo").all()
    }

    # Ao salvar o parecer numa pasta, o wizard recarrega com ?salvo=<mês>: mostramos
    # a barra de pastas no topo (já com o processo no lugar) e o estado de conclusão.
    salvo_mes = request.GET.get("salvo") or ""

    return render(
        request,
        "pareceres/wizard.html",
        {
            "processo": processo,
            "passo_atual": passo_atual,
            "fase": processo.fase,
            "fase_label": FaseProcesso.label(processo.fase),
            "has_consolidado": docs.get("consolidado", False),
            "has_autuacao": docs.get("autuacao", False),
            "has_ata": docs.get("ata", False),
            "pedir_jari": passo_atual == 2 and not jari_do_usuario(request.user),
            "meses": MESES,
            "salvo_mes": salvo_mes,
            "pastas": _pastas_para_barra(request.user) if salvo_mes else None,
        },
    )


@login_required
def pdf_proxy(request, pk, tipo):
    """Serve PDFs do processo via proxy para exibir no iframe sem cross-origin."""
    processo = get_object_or_404(Processo, pk=pk, user=request.user)

    doc = processo.documentos.filter(tipo=tipo).first()
    if not doc or not doc.arquivo:
        raise Http404

    path = doc.arquivo.name
    if not default_storage.exists(path):
        raise Http404

    filename = urllib.parse.quote(os.path.basename(path))

    def file_iterator(storage_path, chunk_size=65536):
        with default_storage.open(storage_path, "rb") as f:
            while True:
                chunk = f.read(chunk_size)
                if not chunk:
                    break
                yield chunk

    response = StreamingHttpResponse(file_iterator(path), content_type="application/pdf")
    response["Content-Disposition"] = f'inline; filename="{filename}"'
    response["X-Frame-Options"] = "SAMEORIGIN"
    return response


# ── API: Estado ───────────────────────────────────────────────────────────────


@login_required
def api_fase_atual(request, pk):
    """Retorna estado atual do processo (para polling do frontend)."""
    processo = get_object_or_404(Processo, pk=pk, user=request.user)

    # Auto-recovery: só avança se a task REALMENTE morreu (worker caiu ou estourou
    # o time_limit de 480s). Um limiar curto (ex. 30s) disparava no meio de extrações
    # saudáveis — que levam minutos — marcando como "concluído" com dados vazios.
    if processo.fase == FaseProcesso.DOCUMENTOS_EXTRAINDO:
        import datetime as _dt
        from django.utils import timezone
        if processo.updated_at < timezone.now() - _dt.timedelta(seconds=540):
            _log.info("[RECOVERY] Processo %s travado em DOCUMENTOS_EXTRAINDO há >540s — avançando", pk)
            processo.fase = FaseProcesso.DOCUMENTOS_EXTRAIDOS
            processo.save(update_fields=["fase"])
            from .services.falhas import registrar_falha
            registrar_falha(
                processo, "extrair_documentos_task",
                "A leitura automática do PDF não terminou. Confira os campos e "
                "preencha à mão o que estiver vazio.",
            )

    from .services.falhas import falha_atual
    falha = falha_atual(processo.id)

    return JsonResponse({
        "fase": processo.fase,
        "passo": FaseProcesso.passo_wizard(processo.fase),
        "label": FaseProcesso.label(processo.fase),
        "erro": falha["mensagem"] if falha else "",
        "erro_etapa": falha["etapa"] if falha else "",
    })


@login_required
@require_POST
def api_avancar_fase(request, pk):
    """Avança a fase do processo (chamado via POST pelo frontend)."""
    processo = get_object_or_404(Processo, pk=pk, user=request.user)
    body = json.loads(request.body) if request.body else {}
    proxima = body.get("proxima_fase")

    if not proxima:
        return JsonResponse({"error": "proxima_fase required"}, status=400)

    try:
        processo.avancar_fase(proxima)
        return JsonResponse({
            "fase": processo.fase,
            "passo": FaseProcesso.passo_wizard(processo.fase),
        })
    except ValueError as e:
        return JsonResponse({"error": str(e)}, status=400)


# O resultado da task de geração carrega o texto integral do parecer. O
# polling só precisa saber se terminou e se houve erro: o texto sai apenas por
# api_parecer_dados / PDF, que conferem o crédito do processo.
_CAMPOS_TEXTO_TASK = ("texto", "dossie")


def _resultado_task_seguro(resultado):
    if isinstance(resultado, dict):
        return {k: v for k, v in resultado.items() if k not in _CAMPOS_TEXTO_TASK}
    return resultado


def _resposta_sem_credito():
    """402 padrão: a tela usa `sem_credito`/`planos_url` para levar aos planos."""
    from django.urls import reverse
    return JsonResponse(
        {"error": MSG_SEM_CREDITO, "sem_credito": True, "planos_url": reverse("planos")},
        status=402,
    )


@login_required
def api_task_status(request, task_id):
    """Consulta status de uma Celery task (polling)."""
    try:
        from celery.result import AsyncResult
        result = AsyncResult(task_id)
        data = {
            "task_id": task_id,
            "status": result.status,
            "result": None,
        }
        if result.ready():
            try:
                data["result"] = _resultado_task_seguro(result.result)
            except Exception:
                data["result"] = str(result.result)
        return JsonResponse(data)
    except Exception as e:
        return JsonResponse({"task_id": task_id, "status": "UNKNOWN", "error": str(e)})


@login_required
def api_task_stream(request, task_id):
    """SSE stream do progresso de uma Celery task."""
    import time

    def event_stream():
        from celery.result import AsyncResult
        max_iterations = 120  # 2 minutos max
        for _ in range(max_iterations):
            try:
                result = AsyncResult(task_id)
                status = result.status
                data = json.dumps({"task_id": task_id, "status": status})

                yield f"data: {data}\n\n"

                if result.ready():
                    try:
                        final = _resultado_task_seguro(result.result)
                    except Exception:
                        final = str(result.result)
                    done_data = json.dumps({
                        "task_id": task_id,
                        "status": status,
                        "result": final,
                        "done": True,
                    })
                    yield f"data: {done_data}\n\n"
                    return
            except Exception:
                yield f"data: {json.dumps({'task_id': task_id, 'status': 'UNKNOWN'})}\n\n"

            time.sleep(1)

        yield f"data: {json.dumps({'task_id': task_id, 'status': 'TIMEOUT', 'done': True})}\n\n"

    response = StreamingHttpResponse(event_stream(), content_type="text/event-stream")
    response["Cache-Control"] = "no-cache"
    response["X-Accel-Buffering"] = "no"
    return response


# ── API: Confirmar dados extraídos ───────────────────────────────────────────


@login_required
@require_POST
def api_confirmar_dados(request, pk):
    """Salva data_sessao (+ edições opcionais) e avança para admissibilidade."""
    processo = get_object_or_404(Processo, pk=pk, user=request.user)

    if processo.fase != FaseProcesso.DOCUMENTOS_EXTRAIDOS:
        return JsonResponse({"error": "Processo não está na fase de dados extraídos."}, status=400)

    body = json.loads(request.body) if request.body else {}

    import datetime
    def _parse(s):
        try:
            return datetime.date.fromisoformat(s)
        except (ValueError, TypeError):
            return None

    # JARI da assinatura: conta nova informa antes do primeiro parecer.
    if not jari_do_usuario(request.user):
        try:
            salvar_jari(request.user, body.get("jari"))
        except JariInvalida as e:
            return JsonResponse(erros_to_response([ErroValidacao(
                campo="jari", mensagem=str(e),
                solucao="Preencha o campo Sua JARI com o nome que deve sair na assinatura do parecer.",
                bloqueante=True,
            )]), status=422)

    # Número do processo: fica como o julgador digitou e pode ser apagado ou corrigido.
    if "pa" in body:
        numero = str(body["pa"] or "").strip()
        erros_numero = validar_numero_processo(numero)
        if erros_numero:
            return JsonResponse(erros_to_response(erros_numero), status=422)
        processo.pa = numero

    # Data da sessão
    data_sessao = body.get("data_sessao", "").strip()
    if data_sessao:
        processo.data_sessao = _parse(data_sessao)

    # Campos do Processo (preenchimento manual pelo MJ)
    if body.get("recorrente", "").strip():
        processo.recorrente = body["recorrente"].strip().upper()
    if body.get("prazo_final", "").strip():
        processo.prazo_final = _parse(body["prazo_final"])
    if body.get("data_protocolo", "").strip():
        processo.data_protocolo = _parse(body["data_protocolo"])
    if body.get("paginas_defesa", "").strip():
        processo.paginas_defesa = body["paginas_defesa"].strip()

    processo.save()

    # Datas da Admissibilidade (preenchidas pelo MJ)
    adm, _ = Admissibilidade.objects.get_or_create(processo=processo)

    data_infracao_str = body.get("data_infracao", "").strip()
    if data_infracao_str:
        adm.data_infracao = _parse(data_infracao_str)
    if body.get("data_na", "").strip():
        adm.data_na = _parse(body["data_na"])
    if body.get("data_np", "").strip():
        adm.data_np = _parse(body["data_np"])
    if body.get("data_instauracao", "").strip():
        adm.data_instauracao = _parse(body["data_instauracao"])
    if body.get("tipo_penalidade", "").strip():
        adm.tipo_penalidade = body["tipo_penalidade"].strip()
    # Diferente das outras datas, esta pode ser apagada: vazio significa suspensão
    # por infração específica, em que a contagem parte da data da infração.
    if "data_totalizacao_pontos" in body:
        adm.data_totalizacao_pontos = _parse((body["data_totalizacao_pontos"] or "").strip())
    if "data_conclusao_multa" in body:
        adm.data_conclusao_multa = _parse((body["data_conclusao_multa"] or "").strip())
    if "tem_defesa_previa" in body:
        adm.tem_defesa_previa = {"sim": True, "nao": False}.get(body["tem_defesa_previa"])

    adm.save()

    # ── Gate de validação (spec compliance) ─────────────────────────────
    # force_validacao dispensa só esta etapa: quem passa por um aviso ainda precisa
    # ver as divergências com o PDF. force dispensa as duas.
    erros = validar_dados_extraidos(processo)
    if erros and not (body.get("force") or body.get("force_validacao")):
        return JsonResponse(erros_to_response(erros), status=422)

    # ── Confronto de dados (Fase 2 da spec) ─────────────────────────────
    # Compara dados informados pelo julgador com dados extraídos pelo Gemini.
    # Divergência relevante (datas diferentes) → retornar alerta.
    # O julgador pode forçar o avanço com force=true.
    if not body.get("force"):
        doc = processo.documentos.filter(tipo="consolidado").first()
        gemini_raw = doc.extracao_json if doc and doc.extracao_json else {}
        if gemini_raw:
            from pareceres.services.service_documentos import _parse_date_br
            divergencias = []

            def _confrontar(label, valor_julgador, valor_gemini_str):
                if not valor_julgador or not valor_gemini_str:
                    return
                nulos = {"nao_encontrado", "nulo", "null", "none", "n/a", ""}
                if valor_gemini_str.lower().strip() in nulos:
                    return
                val_gemini = _parse_date_br(valor_gemini_str)
                if val_gemini and val_gemini != valor_julgador:
                    divergencias.append({
                        "campo": label,
                        "gemini": valor_gemini_str,
                        "informado": valor_julgador.strftime("%d/%m/%Y"),
                    })

            _confrontar("Data da Infração", adm.data_infracao, gemini_raw.get("data_infracao", ""))
            _confrontar("Data da Notif. Autuação", adm.data_na, gemini_raw.get("data_na", ""))
            _confrontar("Data da Notif. Penalidade", adm.data_np, gemini_raw.get("data_np", ""))
            _confrontar("Data Instauração", adm.data_instauracao, gemini_raw.get("data_instauracao", ""))

            # Confrontar recorrente (nome)
            gemini_recorrente = gemini_raw.get("recorrente", "").strip().upper()
            julgador_recorrente = (processo.recorrente or "").strip().upper()
            if gemini_recorrente and julgador_recorrente and gemini_recorrente not in {"NAO_ENCONTRADO", ""} and gemini_recorrente != julgador_recorrente:
                divergencias.append({
                    "campo": "Recorrente",
                    "gemini": gemini_recorrente,
                    "informado": julgador_recorrente,
                })

            if divergencias:
                return JsonResponse({
                    "divergencias": divergencias,
                    "msg": "Foram encontradas divergências entre os dados informados e os extraídos do PDF. Confirme os dados ou corrija antes de avançar.",
                }, status=409)

    if erros:
        log_audit("decisao", processo=processo, fase="force_advance_dados", dados={
            "erros_ignorados": [e.campo for e in erros],
        })

    processo.avancar_fase(FaseProcesso.ADMISSIBILIDADE)

    # Disparar cálculo de admissibilidade
    from .tasks import calcular_admissibilidade_task
    try:
        limpar_falha(processo.id)
        task = calcular_admissibilidade_task.delay(processo.id)
        return JsonResponse({"ok": True, "task_id": task.id, "fase": processo.fase,
                             "passo": FaseProcesso.passo_wizard(processo.fase)})
    except Exception:
        _log.info("[ADMISSIBILIDADE] Sem broker — executando síncrono processo=%s", processo.id)

    try:
        from .services.service_admissibilidade import execute
        result = execute(processo)
        if not result.ok:
            _log.error("[ADMISSIBILIDADE] Falha síncrona: %s — processo=%s", result.erro, processo.id)
            return JsonResponse({"error": result.erro}, status=400)
    except Exception as e:
        _log.error("[ADMISSIBILIDADE] Erro síncrono: %s", e)
        return JsonResponse({"error": "Erro interno ao calcular admissibilidade."}, status=500)

    return JsonResponse({"ok": True, "task_id": "sync", "fase": processo.fase,
                         "passo": FaseProcesso.passo_wizard(processo.fase)})


# ── API: Dados extraídos (leitura) ───────────────────────────────────────────


@login_required
def api_dados_extraidos(request, pk):
    """Retorna dados extraídos do PDF para renderização no frontend."""
    processo = get_object_or_404(Processo, pk=pk, user=request.user)

    try:
        adm = processo.admissibilidade
    except Admissibilidade.DoesNotExist:
        adm = None

    def _fmt(d):
        return d.strftime("%d/%m/%Y") if d else ""

    # Dados originais da extração (para confronto visual e confiança)
    doc = processo.documentos.filter(tipo="consolidado").first()
    extracao = doc.extracao_json if doc and doc.extracao_json else {}
    confianca = extracao.get("confianca", {})

    return JsonResponse({
        "pa": processo.pa or "",
        "recorrente": processo.recorrente or "",
        "prazo_final": _fmt(processo.prazo_final),
        "data_protocolo": _fmt(processo.data_protocolo),
        "paginas_defesa": processo.paginas_defesa or "",
        "data_sessao": _fmt(processo.data_sessao),
        "data_infracao": _fmt(adm.data_infracao) if adm else "",
        "data_na": _fmt(adm.data_na) if adm else "",
        "data_np": _fmt(adm.data_np) if adm else "",
        "data_instauracao": _fmt(adm.data_instauracao) if adm else "",
        "data_totalizacao_pontos": _fmt(adm.data_totalizacao_pontos) if adm else "",
        "data_conclusao_multa": _fmt(adm.data_conclusao_multa) if adm else "",
        "tem_defesa_previa": {True: "sim", False: "nao"}.get(adm.tem_defesa_previa, "") if adm else "",
        "origem_suspensao": leitura_pdf.origem_suspensao(adm, extracao.get("leitura")),
        # Onde cada dado foi lido no PDF; None quando o texto não passou por essa leitura.
        "leitura": extracao.get("leitura"),
        "tipo_penalidade": adm.tipo_penalidade if adm else extracao.get("tipo_penalidade", ""),
        "gemini_raw": extracao,
        "confianca": {
            "recorrente": confianca.get("recorrente", "MEDIA"),
            "data_infracao": confianca.get("data_infracao", "MEDIA"),
            "data_na": confianca.get("data_na", "MEDIA"),
            "data_np": confianca.get("data_np", "MEDIA"),
            "data_instauracao": confianca.get("data_instauracao", "MEDIA"),
            "data_sessao": confianca.get("data_sessao", ""),
            "data_protocolo": confianca.get("data_protocolo", ""),
            "prazo_final": confianca.get("prazo_protocolo", ""),
            "tipo_penalidade": confianca.get("tipo_penalidade", ""),
        },
        "provider": extracao.get("provider", ""),
    })


# ── API: Upload de Documentos ────────────────────────────────────────────────


MAX_PDF_BYTES = 100 * 1024 * 1024  # limite do PDF consolidado


@login_required
@require_POST
def api_documentos_upload(request, pk):
    """Upload do PDF consolidado e dispara extração via Celery."""
    processo = get_object_or_404(Processo, pk=pk, user=request.user)

    if processo.fase != FaseProcesso.DOCUMENTOS:
        return JsonResponse({"error": "Processo não está na fase de documentos."}, status=400)

    f = request.FILES.get("consolidado")
    if not f:
        return JsonResponse({"error": "O PDF consolidado é obrigatório."}, status=400)

    if not f.name.lower().endswith(".pdf"):
        return JsonResponse({"error": "Apenas arquivos PDF são aceitos."}, status=400)

    if f.size == 0:
        return JsonResponse({"error": "O arquivo está vazio. Escolha o PDF do processo e tente de novo."}, status=400)
    if f.size > MAX_PDF_BYTES:
        mb = f.size / (1024 * 1024)
        return JsonResponse({
            "error": f"O arquivo tem {mb:.0f} MB e o limite é {MAX_PDF_BYTES // (1024 * 1024)} MB. "
                     "Comprima o PDF ou envie apenas o consolidado do processo."
        }, status=400)
    cabecalho = f.read(5)
    f.seek(0)
    if cabecalho != b"%PDF-":
        return JsonResponse({
            "error": "Este arquivo não parece ser um PDF válido (pode estar corrompido ou ser outro tipo de arquivo). "
                     "Gere o PDF novamente e tente de novo."
        }, status=400)

    Documento.objects.update_or_create(
        processo=processo, tipo="consolidado",
        defaults={"arquivo": f},
    )

    # Avançar para extraindo e disparar task
    processo.avancar_fase(FaseProcesso.DOCUMENTOS_EXTRAINDO)

    from .tasks import extrair_documentos_task
    try:
        limpar_falha(processo.id)
        task = extrair_documentos_task.delay(processo.id)
        return JsonResponse({"ok": True, "task_id": task.id, "fase": processo.fase})
    except Exception:
        _log.info("[DOCUMENTOS] Sem broker — executando síncrono processo=%s", processo.id)

    # Sem broker (dev local) — executar extração síncrona
    try:
        from .services.service_documentos import execute
        result = execute(processo)
        if result.erro:
            _log.error("[DOCUMENTOS] Erro síncrono: %s", result.erro)
    except Exception as e:
        _log.error("[DOCUMENTOS] Erro síncrono: %s", e)
        # Fallback: avançar fase mesmo sem extração para não travar
        processo.fase = FaseProcesso.DOCUMENTOS_EXTRAIDOS
        processo.save(update_fields=["fase"])

    return JsonResponse({"ok": True, "task_id": "sync", "fase": processo.fase})


# ── API: Passo 3 — Admissibilidade ───────────────────────────────────────────


@login_required
def api_admissibilidade_dados(request, pk):
    """Retorna dados da admissibilidade para renderização no frontend."""
    processo = get_object_or_404(Processo, pk=pk, user=request.user)

    try:
        adm = processo.admissibilidade
    except Admissibilidade.DoesNotExist:
        return JsonResponse({"error": "Admissibilidade não disponível."}, status=404)

    return JsonResponse({
        "texto": limpar_texto_admissibilidade(adm.texto_resultado),
        "tabela": adm.tabela_datas_sensiveis,
        "aguardando": processo.fase == FaseProcesso.ADMISSIBILIDADE_AGUARDANDO,
        "flags": {
            "is_tempestivo": adm.is_tempestivo,
            "has_prescricao_punitiva": adm.has_prescricao_punitiva,
            "has_prescricao_intercorrente": adm.has_prescricao_intercorrente,
            "has_prescricao_intercorrente_bienal": adm.has_prescricao_intercorrente_bienal,
            "has_decadencia": adm.has_decadencia,
        },
        "julgador": {
            "tempestivo": adm.julgador_tempestivo,
            "punitiva": adm.julgador_prescricao_punitiva,
            "intercorrente": adm.julgador_prescricao_intercorrente,
            "intercorrente_bienal": adm.julgador_prescricao_intercorrente_bienal,
            "decadencia": adm.julgador_decadencia,
        },
        "fundamentacoes": {
            k: limpar_texto_admissibilidade(v) if isinstance(v, str) else v
            for k, v in (adm.fundamentacoes or {}).items()
        },
    })


@login_required
@require_POST
def api_admissibilidade_recalcular(request, pk):
    """Re-dispara o cálculo de admissibilidade (quando falhou anteriormente)."""
    processo = get_object_or_404(Processo, pk=pk, user=request.user)

    if processo.fase != FaseProcesso.ADMISSIBILIDADE:
        return JsonResponse({"error": "Processo não está pendente de cálculo."}, status=400)

    from .tasks import calcular_admissibilidade_task
    try:
        limpar_falha(processo.id)
        task = calcular_admissibilidade_task.delay(processo.id)
        return JsonResponse({"ok": True, "task_id": task.id})
    except Exception:
        _log.info("[ADMISSIBILIDADE] Sem broker — recalculando síncrono processo=%s", processo.id)

    try:
        from .services.service_admissibilidade import execute
        result = execute(processo)
        if not result.ok:
            _log.error("[ADMISSIBILIDADE] Falha recálculo: %s — processo=%s", result.erro, processo.id)
            return JsonResponse({"error": result.erro}, status=400)
    except Exception as e:
        _log.error("[ADMISSIBILIDADE] Erro recálculo: %s", e)
        return JsonResponse({"error": "Erro interno ao recalcular admissibilidade."}, status=500)

    return JsonResponse({"ok": True, "task_id": "sync"})


@login_required
@require_POST
def api_admissibilidade_confirmar(request, pk):
    """Salva decisões do julgador na admissibilidade e roteia."""
    processo = get_object_or_404(Processo, pk=pk, user=request.user)

    if processo.fase != FaseProcesso.ADMISSIBILIDADE_AGUARDANDO:
        # Fase já avançou (confirmação anterior processou mas resposta não chegou ao frontend)
        fases_adiante = (
            FaseProcesso.TESE, FaseProcesso.TESE_AGUARDANDO,
            FaseProcesso.PARECER, FaseProcesso.PARECER_GERANDO,
            FaseProcesso.AUDITORIA, FaseProcesso.FINALIZADO,
        )
        if processo.fase in fases_adiante:
            skip_teses = processo.fase in (
                FaseProcesso.PARECER, FaseProcesso.PARECER_GERANDO,
                FaseProcesso.AUDITORIA, FaseProcesso.FINALIZADO,
            )
            return JsonResponse({
                "ok": True, "rota": "já_processado", "task_id": "sync",
                "skip_teses": skip_teses,
            })
        return JsonResponse({"error": "Processo não está aguardando confirmação de admissibilidade."}, status=400)

    body = json.loads(request.body) if request.body else {}

    try:
        adm = processo.admissibilidade
    except Admissibilidade.DoesNotExist:
        return JsonResponse({"error": "Admissibilidade não encontrada."}, status=404)

    def _parse_bool(v):
        if v == "" or v is None:
            return None
        return v in (True, "true", "True")

    adm.julgador_tempestivo = _parse_bool(body.get("julgador_tempestivo"))
    adm.julgador_prescricao_punitiva = _parse_bool(body.get("julgador_punitiva"))
    adm.julgador_prescricao_intercorrente = _parse_bool(body.get("julgador_intercorrente"))
    adm.julgador_prescricao_intercorrente_bienal = _parse_bool(body.get("julgador_intercorrente_bienal"))
    adm.julgador_decadencia = _parse_bool(body.get("julgador_decadencia"))

    # ── Gate de validação (spec compliance) ─────────────────────────────
    erros = validar_admissibilidade(processo, body)
    if erros:
        bloqueantes = any(e.bloqueante for e in erros)
        if not body.get("force") or bloqueantes:
            return JsonResponse(erros_to_response(erros), status=422)
        # force=true e sem bloqueantes → audit log + avança
        log_audit("decisao", processo=processo, fase="force_advance_admissibilidade", dados={
            "erros_ignorados": [e.campo for e in erros],
        })

    # ── Recalcular texto determinístico com flags do julgador ─────────────
    from .services.service_admissibilidade import gerar_texto_prescricao_decadencia
    adm.fundamentacoes = adm.fundamentacoes or {}
    adm.fundamentacoes["texto_prescricao_decadencia"] = gerar_texto_prescricao_decadencia(
        processo, adm, usar_flags_julgador=True,
    )
    adm.save()

    # ── Audit log da decisão do julgador ─────────────────────────────────
    log_audit("decisao", processo=processo, fase="admissibilidade_confirmada", dados={
        "julgador_tempestivo": adm.julgador_tempestivo,
        "julgador_prescricao_punitiva": adm.julgador_prescricao_punitiva,
        "julgador_prescricao_intercorrente": adm.julgador_prescricao_intercorrente,
        "julgador_prescricao_intercorrente_bienal": adm.julgador_prescricao_intercorrente_bienal,
        "julgador_decadencia": adm.julgador_decadencia,
    })

    # Determinar rota
    rota = adm.rota

    if rota in ("A", "B", "C"):
        # Mérito prejudicado — pular teses, ir direto para parecer
        if not pode_liberar(processo):
            return _resposta_sem_credito()
        processo.avancar_fase(FaseProcesso.PARECER)
        from .tasks import gerar_parecer_task
        try:
            limpar_falha(processo.id)
            task = gerar_parecer_task.delay(processo.id)
            return JsonResponse({
                "ok": True, "rota": rota, "task_id": task.id, "skip_teses": True,
            })
        except Exception:
            _log.info("[ADM] Sem broker — fallback síncrono processo=%s rota=%s", processo.id, rota)
            try:
                from .services.service_parecer import execute
                result = execute(processo)
                if not result.ok:
                    _log.error("[ADM] Falha síncrona parecer: %s — processo=%s", result.erro, processo.id)
                    return JsonResponse({"error": result.erro}, status=400)
            except Exception as e:
                _log.error("[ADM] Erro síncrono parecer: %s", e)
                return JsonResponse({"error": "Erro interno ao gerar parecer."}, status=500)
            return JsonResponse({
                "ok": True, "rota": rota, "task_id": "sync", "skip_teses": True,
            })
    else:
        # Rota D — extrair teses
        processo.avancar_fase(FaseProcesso.TESE)
        from .tasks import extrair_teses_task
        try:
            limpar_falha(processo.id)
            task = extrair_teses_task.delay(processo.id)
            return JsonResponse({
                "ok": True, "rota": "D", "task_id": task.id, "skip_teses": False,
            })
        except Exception:
            _log.info("[ADM] Sem broker — fallback síncrono teses processo=%s", processo.id)
            try:
                from .services.service_teses import execute_extracao, execute_analise
                result = execute_extracao(processo)
                if result.ok:
                    execute_analise(processo)
            except Exception as e:
                _log.error("[ADM] Erro síncrono teses: %s", e)
            return JsonResponse({
                "ok": True, "rota": "D", "task_id": "sync", "skip_teses": False,
            })


# ── API: Passo 4 — Teses ─────────────────────────────────────────────────────


@login_required
def api_teses_dados(request, pk):
    """Retorna as teses e análise para renderização no frontend."""
    processo = get_object_or_404(Processo, pk=pk, user=request.user)
    teses = list(processo.teses.order_by("ordem").values(
        "id", "ordem", "titulo", "fundamentacao", "acolhida"
    ))
    # Placeholder de "sem teses" (extração vazia OU indisponível) → estado manual,
    # não renderizar como tese real. Detecção canônica no service (#1).
    from pareceres.services.service_teses import is_placeholder_tese
    sem_teses = (
        len(teses) == 1
        and is_placeholder_tese(teses[0].get("titulo", ""))
        and not teses[0].get("fundamentacao")
    )
    return JsonResponse({"teses": teses, "sem_teses": sem_teses})


@login_required
@require_POST
def api_teses_reextrair(request, pk):
    """Re-dispara extração + análise de teses (quando a primeira tentativa falhou)."""
    processo = get_object_or_404(Processo, pk=pk, user=request.user)

    if processo.fase not in (FaseProcesso.TESE_AGUARDANDO, FaseProcesso.TESE):
        return JsonResponse({"error": "Processo não está na fase de teses."}, status=400)

    # Resetar fase para TESE e re-disparar
    processo.fase = FaseProcesso.TESE
    processo.save(update_fields=["fase"])

    from .tasks import extrair_teses_task
    try:
        limpar_falha(processo.id)
        task = extrair_teses_task.delay(processo.id)
        return JsonResponse({"ok": True, "task_id": task.id})
    except Exception:
        _log.info("[TESES] Sem broker — fallback síncrono reextração processo=%s", processo.id)
        try:
            from .services.service_teses import execute_extracao, execute_analise
            result = execute_extracao(processo)
            if result.ok:
                execute_analise(processo)
        except Exception as e:
            _log.error("[TESES] Erro síncrono reextração: %s", e)
        return JsonResponse({"ok": True, "task_id": "sync"})


@login_required
@require_POST
def api_teses_confirmar(request, pk):
    """Salva decisões das teses e dispara geração do parecer."""
    processo = get_object_or_404(Processo, pk=pk, user=request.user)

    if processo.fase not in (FaseProcesso.TESE_AGUARDANDO, FaseProcesso.TESE):
        return JsonResponse({"error": "Processo não está aguardando confirmação de teses."}, status=400)

    body = json.loads(request.body) if request.body else {}
    decisoes = body.get("decisoes", {})

    # ── Gate de validação ───────────────────────────────────────────────
    erros = validar_teses(processo, decisoes)
    if erros and not body.get("force"):
        return JsonResponse(erros_to_response(erros), status=422)
    if erros and body.get("force"):
        log_audit("decisao", processo=processo, fase="force_advance_teses", dados={
            "erros_ignorados": [e.campo for e in erros],
        })

    # Sem saldo não adianta gerar: o parecer não poderia ser liberado.
    if not pode_liberar(processo):
        return _resposta_sem_credito()

    # Salvar decisões (tese_id -> true/false)
    for tese in processo.teses.all():
        key = str(tese.id)
        if key in decisoes:
            tese.acolhida = decisoes[key] in (True, "true", "True")
            tese.save(update_fields=["acolhida"])

    # Avançar para parecer
    processo.avancar_fase(FaseProcesso.PARECER)

    from .tasks import gerar_parecer_task
    try:
        limpar_falha(processo.id)
        task = gerar_parecer_task.delay(processo.id)
        return JsonResponse({"ok": True, "task_id": task.id})
    except Exception:
        _log.info("[TESES] Sem broker — fallback síncrono processo=%s", processo.id)
        try:
            from .services.service_parecer import execute
            result = execute(processo)
            if not result.ok:
                _log.error("[TESES] Falha síncrona parecer: %s — processo=%s", result.erro, processo.id)
                return JsonResponse({"error": result.erro}, status=400)
        except Exception as e:
            _log.error("[TESES] Erro síncrono parecer: %s", e)
            return JsonResponse({"error": "Erro interno ao gerar parecer."}, status=500)
        return JsonResponse({"ok": True, "task_id": "sync"})


# ── API: Passo 5 — Parecer ───────────────────────────────────────────────────


@login_required
def api_parecer_dados(request, pk):
    """Retorna o parecer gerado para renderização no frontend."""
    processo = get_object_or_404(Processo, pk=pk, user=request.user)

    try:
        parecer = processo.parecer
    except Parecer.DoesNotExist:
        return JsonResponse({"error": "Parecer não disponível."}, status=404)

    # O texto só é entregue a processo que pagou o crédito. Primeira entrega
    # cobra (uma vez por processo); sem saldo, nada do parecer sai daqui.
    if parecer.conteudo_final:
        try:
            liberar_parecer(processo)
        except SemCredito:
            return _resposta_sem_credito()

    # Tempo de julgamento
    tempo_str = ""
    try:
        diff = (parecer.created_at - processo.created_at).total_seconds()
        m, s = divmod(int(diff), 60)
        tempo_str = f"{m} min {s:02d} s"
    except Exception:
        pass

    _log.info("[PARECER_DADOS] processo=%s blindagem_score=%s checklist_len=%s",
              processo.id, parecer.blindagem_score,
              len(parecer.checklist_auditoria) if parecer.checklist_auditoria else 0)

    return JsonResponse({
        "texto": parecer.conteudo_final,
        "texto_sem_cabecalho": sem_cabecalho(parecer.conteudo_final),
        "texto_ia": parecer.texto_ia,
        "texto_editado": parecer.texto_editado,
        "provider": parecer.provider,
        "resultado": processo.resultado_final,
        "blindagem_score": parecer.blindagem_score,
        "blindagem_detalhes": parecer.blindagem_detalhes,
        "checklist": parecer.checklist_auditoria,
        "tempo_julgamento": tempo_str,
        "recorrente": processo.recorrente or "",
        "relator": processo.user.get_full_name() or processo.user.username,
        "pa": processo.pa or "",
    })


@login_required
@require_POST
def api_parecer_editar(request, pk):
    """Salva o texto editado do parecer (HTML do editor rich-text)."""
    processo = get_object_or_404(Processo, pk=pk, user=request.user)

    try:
        parecer = processo.parecer
    except Parecer.DoesNotExist:
        return JsonResponse({"error": "Parecer não existe."}, status=404)

    try:
        liberar_parecer(processo)
    except SemCredito:
        return _resposta_sem_credito()

    body = json.loads(request.body) if request.body else {}
    texto = body.get("texto_editado", "").strip()

    if not texto:
        return JsonResponse({"error": "Texto não pode estar vazio."}, status=400)

    parecer.texto_editado = texto
    parecer.save(update_fields=["texto_editado", "updated_at"])

    _log.info("[PARECER] Texto editado salvo — processo=%s", processo.id)
    return JsonResponse({
        "ok": True,
        "conteudo_final": parecer.conteudo_final,
        "texto_sem_cabecalho": sem_cabecalho(parecer.conteudo_final),
    })


# ── API: Passo 6 — Auditoria / Finalizar ─────────────────────────────────────


@login_required
@require_POST
def api_processo_excluir(request, pk):
    """Exclui um processo e todos os objetos relacionados (cascade)."""
    processo = get_object_or_404(Processo, pk=pk, user=request.user)

    # Remover arquivos físicos dos documentos
    for doc in processo.documentos.all():
        if doc.arquivo:
            try:
                default_storage.delete(doc.arquivo.name)
            except Exception:
                pass

    pa = processo.pa
    processo.delete()
    _log.info("[EXCLUIR] Processo PA=%s excluído por user=%s", pa, request.user.username)
    return JsonResponse({"ok": True})


@login_required
@require_POST
def api_auditoria_finalizar(request, pk):
    """Dispara auditoria e finaliza o processo."""
    processo = get_object_or_404(Processo, pk=pk, user=request.user)

    if processo.fase not in (FaseProcesso.AUDITORIA, FaseProcesso.PARECER, FaseProcesso.PARECER_GERANDO):
        return JsonResponse({"error": "Processo não está na fase de auditoria."}, status=400)

    # ── Gate de créditos ──────────────────────────────────────────────
    # Cobra aqui se o parecer ainda não foi liberado; se já foi, não cobra de
    # novo (repetir a auditoria, reabrir a tela e clique duplo são inofensivos).
    try:
        liberar_parecer(processo)
    except SemCredito:
        return _resposta_sem_credito()

    # ── Gate de validação (parecer completo?) ───────────────────────────
    body = json.loads(request.body) if request.body else {}
    erros = validar_parecer(processo)
    if erros:
        bloqueantes = any(e.bloqueante for e in erros)
        if not body.get("force") or bloqueantes:
            return JsonResponse(erros_to_response(erros), status=422)
        log_audit("decisao", processo=processo, fase="force_advance_auditoria", dados={
            "erros_ignorados": [e.campo for e in erros],
        })

    # Se não está em AUDITORIA ainda, avançar
    if processo.fase in (FaseProcesso.PARECER, FaseProcesso.PARECER_GERANDO):
        processo.fase = FaseProcesso.AUDITORIA
        processo.save(update_fields=["fase"])

    from .tasks import auditar_parecer_task
    _log.info("[AUDITORIA] Disparando task processo=%s fase=%s", processo.id, processo.fase)
    try:
        limpar_falha(processo.id)
        task = auditar_parecer_task.delay(processo.id)
        _log.info("[AUDITORIA] Task enviada task_id=%s processo=%s", task.id, processo.id)
        return JsonResponse({"ok": True, "task_id": task.id})
    except Exception as exc:
        _log.warning("[AUDITORIA] Sem broker — fallback síncrono processo=%s erro=%s",
                     processo.id, exc)
        try:
            from .services.service_auditoria import execute
            result = execute(processo)
            _log.info("[AUDITORIA] Fallback resultado ok=%s processo=%s", result.ok, processo.id)
            if not result.ok:
                _log.error("[AUDITORIA] Falha síncrona: %s — processo=%s", result.erro, processo.id)
                return JsonResponse({"error": result.erro}, status=400)
        except Exception as e:
            _log.error("[AUDITORIA] Erro síncrono: %s — processo=%s", e, processo.id,
                       exc_info=True)
            return JsonResponse({"error": "Erro interno na auditoria."}, status=500)
        return JsonResponse({"ok": True, "task_id": "sync"})


@login_required
@require_POST
def api_auditoria_refazer(request, pk):
    """Refaz a auditoria de um processo finalizado (não muda fase, texto nem crédito)."""
    processo = get_object_or_404(Processo, pk=pk, user=request.user)

    from .services.service_auditoria import reauditar
    result = reauditar(processo)
    if not result.ok:
        return JsonResponse({"error": result.erro}, status=400)
    return JsonResponse({
        "ok": True,
        "score": result.dados["score"],
        "itens_ok": result.dados["itens_ok"],
        "total_itens": result.dados["total_itens"],
        "inconsistencias": result.dados["inconsistencias"],
    })


# ── API: Pastas ──────────────────────────────────────────────────────────────


@login_required
@require_GET
def api_pastas_listar(request):
    """Lista pastas do usuário com contagem de processos."""
    _garantir_pastas_mensais(request.user)
    from django.db.models import Count
    pastas = request.user.pastas.annotate(
        qtd_processos=Count("processos")
    ).values("id", "nome", "posicao", "qtd_processos")
    return JsonResponse({"pastas": list(pastas)})


@login_required
@require_GET
def api_pasta_processos(request, pasta_id):
    """Lista processos dentro de uma pasta."""
    pasta = get_object_or_404(Pasta, pk=pasta_id, user=request.user)
    processos = pasta.processos.order_by("-updated_at").values(
        "id", "pa", "recorrente", "resultado_final", "fase"
    )
    return JsonResponse({
        "pasta_nome": pasta.nome,
        "processos": list(processos),
    })


@login_required
@require_POST
def api_pasta_criar(request):
    """Cria uma nova pasta."""
    from django.db.models import Max
    body = json.loads(request.body) if request.body else {}
    nome = body.get("nome", "").strip()
    if not nome:
        return JsonResponse({"error": "Nome é obrigatório."}, status=400)

    ultima_posicao = request.user.pastas.aggregate(
        max_pos=Max("posicao")
    )["max_pos"] or 0

    pasta = Pasta.objects.create(
        user=request.user, nome=nome, posicao=ultima_posicao + 1
    )
    return JsonResponse({"id": pasta.id, "nome": pasta.nome, "posicao": pasta.posicao})


@login_required
@require_POST
def api_pasta_renomear(request, pasta_id):
    """Renomeia uma pasta existente."""
    pasta = get_object_or_404(Pasta, pk=pasta_id, user=request.user)
    body = json.loads(request.body) if request.body else {}
    nome = body.get("nome", "").strip()
    if not nome:
        return JsonResponse({"error": "Nome é obrigatório."}, status=400)

    pasta.nome = nome
    pasta.save(update_fields=["nome"])
    return JsonResponse({"ok": True, "nome": pasta.nome})


@login_required
@require_POST
def api_pasta_excluir(request, pasta_id):
    """Exclui pasta (processos ficam sem pasta, não são excluídos)."""
    pasta = get_object_or_404(Pasta, pk=pasta_id, user=request.user)
    pasta.processos.update(pasta=None)
    pasta.delete()
    return JsonResponse({"ok": True})


@login_required
@require_POST
def api_pasta_reordenar(request):
    """Reordena pastas. Body: {"ordem": [id1, id2, id3]}."""
    body = json.loads(request.body) if request.body else {}
    ordem = body.get("ordem", [])

    for posicao, pasta_id in enumerate(ordem):
        request.user.pastas.filter(pk=pasta_id).update(posicao=posicao)

    return JsonResponse({"ok": True})


@login_required
@require_POST
def api_processo_mover(request, pk):
    """Move processo para uma pasta (ou None para remover da pasta)."""
    processo = get_object_or_404(Processo, pk=pk, user=request.user)
    body = json.loads(request.body) if request.body else {}
    pasta_id = body.get("pasta_id")

    if pasta_id:
        pasta = get_object_or_404(Pasta, pk=pasta_id, user=request.user)
        processo.pasta = pasta
    else:
        processo.pasta = None

    processo.save(update_fields=["pasta"])
    return JsonResponse({"ok": True})


# ── API: Feedback ────────────────────────────────────────────────────────────


@login_required
@require_POST
def api_feedback(request, pk):
    """Salva feedback do julgador sobre o parecer gerado."""
    processo = get_object_or_404(Processo, pk=pk, user=request.user)

    try:
        parecer = processo.parecer
    except Parecer.DoesNotExist:
        return JsonResponse({"error": "Parecer não existe."}, status=404)

    body = json.loads(request.body) if request.body else {}

    score = body.get("score")
    if score is not None:
        try:
            score = int(score)
            if not (0 <= score <= 100):
                return JsonResponse({"error": "Score deve ser entre 0 e 100."}, status=400)
        except (ValueError, TypeError):
            return JsonResponse({"error": "Score inválido."}, status=400)
        parecer.feedback_score = score

    if "tags" in body:
        parecer.feedback_tags = body["tags"][:500]

    if "notas" in body:
        parecer.feedback_notas = body["notas"]

    parecer.save(update_fields=["feedback_score", "feedback_tags", "feedback_notas", "updated_at"])
    return JsonResponse({"ok": True})


# ── API: Agente Lateral (chat RAG) ──────────────────────────────────────────


@login_required
def api_agente_historico(request, pk):
    """Retorna histórico de mensagens do agente lateral."""
    processo = get_object_or_404(Processo, pk=pk, user=request.user)
    mensagens = list(processo.chat_messages.values("role", "content", "created_at"))
    return JsonResponse({"mensagens": mensagens})


@login_required
@require_POST
def api_agente_mensagem(request, pk):
    """Envia mensagem ao agente lateral e retorna resposta RAG."""
    processo = get_object_or_404(Processo, pk=pk, user=request.user)
    body = json.loads(request.body) if request.body else {}
    pergunta = body.get("mensagem", "").strip()

    if not pergunta:
        return JsonResponse({"error": "Mensagem é obrigatória."}, status=400)

    # Salvar mensagem do usuário
    ChatMessage.objects.create(processo=processo, role="user", content=pergunta)

    # Montar contexto do processo
    contexto_parts = [f"PA: {processo.pa}", f"Recorrente: {processo.recorrente}"]
    try:
        adm = processo.admissibilidade
        datas_ctx = []
        if adm.data_infracao:
            datas_ctx.append(f"Infração: {adm.data_infracao}")
        if adm.data_na:
            datas_ctx.append(f"NA: {adm.data_na}")
        if adm.data_np:
            datas_ctx.append(f"NP: {adm.data_np}")
        if datas_ctx:
            contexto_parts.append("Datas: " + ", ".join(datas_ctx))
    except Admissibilidade.DoesNotExist:
        pass

    contexto = "\n".join(contexto_parts)

    # Buscar RAG (Vertex)
    rag_context = ""
    try:
        from .integrations.vertex import search
        rag_result = search(processo, pergunta)
        if rag_result:
            rag_context = rag_result
    except Exception as e:
        _log.warning("[AGENTE] Vertex RAG falhou: %s", e)

    # Chamar Anthropic (Haiku — rápido e barato)
    try:
        import anthropic
        client = anthropic.Anthropic()
        system_prompt = (
            "Você é um assistente jurídico especializado em trânsito (CTB, CONTRAN, CETRAN/SC). "
            "Responda de forma objetiva e cite artigos/resoluções quando aplicável. "
            "Use apenas informações do contexto fornecido e da base normativa.\n\n"
            f"Contexto do processo:\n{contexto}\n\n"
        )
        if rag_context:
            system_prompt += f"Base normativa relevante:\n{rag_context}\n"

        # Histórico recente (últimas 10 mensagens)
        historico = list(
            processo.chat_messages.order_by("-created_at")[:10]
        )
        historico.reverse()
        messages = [
            {"role": m.role, "content": m.content}
            for m in historico
        ]

        resp = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=1024,
            system=system_prompt,
            messages=messages,
        )
        resposta = resp.content[0].text

        log_ia_request(
            processo, fase="agente_lateral",
            provider="anthropic", model_name="claude-haiku-4-5-20251001",
            input_tokens=resp.usage.input_tokens,
            output_tokens=resp.usage.output_tokens,
        )
    except Exception as e:
        _log.error("[AGENTE] Anthropic falhou: %s", e)
        resposta = "Desculpe, não consegui processar sua consulta no momento. Tente novamente."

    # Salvar resposta
    ChatMessage.objects.create(processo=processo, role="assistant", content=resposta)

    return JsonResponse({"resposta": resposta})


# ── API: Banco de Teses ─────────────────────────────────────────────────────


@login_required
@require_GET
def api_banco_teses_listar(request):
    """Lista teses do usuário + teses públicas da comunidade."""
    filtro = request.GET.get("filtro", "minhas")  # minhas | comunidade | todas
    qs = BancoTese.objects.all()

    if filtro == "minhas":
        qs = qs.filter(user=request.user)
    elif filtro == "comunidade":
        qs = qs.filter(is_public=True).exclude(user=request.user)
    else:
        from django.db.models import Q
        qs = qs.filter(Q(user=request.user) | Q(is_public=True))

    busca = request.GET.get("q", "").strip()
    if busca:
        qs = qs.filter(titulo__icontains=busca)

    teses = list(qs.values(
        "id", "titulo", "conteudo", "tipo_infracao", "is_public",
        "usage_count", "user__username", "created_at",
    )[:100])
    return JsonResponse({"teses": teses})


@login_required
@require_POST
def api_banco_tese_criar(request):
    """Cria uma nova tese no banco."""
    body = json.loads(request.body) if request.body else {}
    titulo = body.get("titulo", "").strip()
    conteudo = body.get("conteudo", "").strip()

    if not titulo or not conteudo:
        return JsonResponse({"error": "Titulo e conteudo sao obrigatorios."}, status=400)

    tese = BancoTese.objects.create(
        user=request.user,
        titulo=titulo,
        conteudo=conteudo,
        tipo_infracao=body.get("tipo_infracao", ""),
        is_public=body.get("is_public", False),
    )
    return JsonResponse({"id": tese.id, "titulo": tese.titulo})


@login_required
@require_POST
def api_banco_tese_editar(request, tese_id):
    """Edita uma tese do banco (apenas do próprio usuário)."""
    tese = get_object_or_404(BancoTese, pk=tese_id, user=request.user)
    body = json.loads(request.body) if request.body else {}

    if "titulo" in body:
        tese.titulo = body["titulo"].strip()
    if "conteudo" in body:
        tese.conteudo = body["conteudo"].strip()
    if "tipo_infracao" in body:
        tese.tipo_infracao = body["tipo_infracao"]
    if "is_public" in body:
        tese.is_public = body["is_public"]

    tese.save()
    return JsonResponse({"ok": True})


@login_required
@require_POST
def api_banco_tese_excluir(request, tese_id):
    """Exclui uma tese do banco (apenas do próprio usuário)."""
    tese = get_object_or_404(BancoTese, pk=tese_id, user=request.user)
    tese.delete()
    return JsonResponse({"ok": True})


@login_required
@require_POST
def api_banco_tese_importar(request, tese_id):
    """Importa uma tese pública da comunidade para o banco pessoal."""
    tese_orig = get_object_or_404(BancoTese, pk=tese_id, is_public=True)

    copia = BancoTese.objects.create(
        user=request.user,
        titulo=tese_orig.titulo,
        conteudo=tese_orig.conteudo,
        tipo_infracao=tese_orig.tipo_infracao,
        is_public=False,
    )
    tese_orig.usage_count += 1
    tese_orig.save(update_fields=["usage_count"])

    return JsonResponse({"id": copia.id, "titulo": copia.titulo})


@login_required
@require_POST
def api_banco_tese_usar(request, tese_id):
    """Incrementa contador de uso de uma tese."""
    tese = get_object_or_404(BancoTese, pk=tese_id)
    if tese.user != request.user and not tese.is_public:
        return JsonResponse({"error": "Tese nao acessivel."}, status=403)
    tese.usage_count += 1
    tese.save(update_fields=["usage_count"])
    return JsonResponse({"ok": True, "usage_count": tese.usage_count})


# ── API: Fórum ───────────────────────────────────────────────────────────────


@login_required
@require_GET
def api_forum_listar(request):
    """Lista posts do fórum com contagem de comentários e curtidas."""
    from django.db.models import Count
    posts = PostForum.objects.order_by("-is_pinned", "-created_at").annotate(
        qtd_comentarios=Count("comentarios", distinct=True),
        qtd_curtidas=Count("curtidas", distinct=True),
    ).select_related("user")[:50]

    result = []
    for p in posts:
        name = (p.user.first_name.strip() + " " + p.user.last_name.strip()).strip()
        result.append({
            "id": p.id,
            "titulo": p.titulo,
            "conteudo": p.conteudo,
            "is_pinned": p.is_pinned,
            "display_name": name or p.user.username,
            "created_at": p.created_at.isoformat(),
            "qtd_comentarios": p.qtd_comentarios,
            "qtd_curtidas": p.qtd_curtidas,
        })

    # Marcar fórum como visto
    from django.utils import timezone as _tz
    try:
        profile = request.user.profile
        profile.forum_last_seen_at = _tz.now()
        profile.save(update_fields=["forum_last_seen_at"])
    except Exception:
        pass

    return JsonResponse({"posts": result})


@login_required
@require_GET
def api_forum_unread_count(request):
    """Retorna quantidade de posts novos desde o último acesso ao fórum."""
    try:
        last_seen = request.user.profile.forum_last_seen_at
    except Exception:
        last_seen = None

    qs = PostForum.objects.all()
    if last_seen:
        qs = qs.filter(created_at__gt=last_seen)
    count = qs.count()
    return JsonResponse({"unread": count})


@login_required
@require_POST
def api_forum_criar_post(request):
    """Cria um novo post no fórum."""
    body = json.loads(request.body) if request.body else {}
    titulo = body.get("titulo", "").strip()
    conteudo = body.get("conteudo", "").strip()

    if not titulo or not conteudo:
        return JsonResponse({"error": "Titulo e conteudo sao obrigatorios."}, status=400)

    post = PostForum.objects.create(
        user=request.user, titulo=titulo, conteudo=conteudo,
    )
    return JsonResponse({"id": post.id, "titulo": post.titulo})


@login_required
@require_GET
def api_forum_comentarios(request, post_id):
    """Lista comentários de um post."""
    post = get_object_or_404(PostForum, pk=post_id)
    comentarios = []
    for c in post.comentarios.select_related("user").all():
        name = (c.user.first_name.strip() + " " + c.user.last_name.strip()).strip()
        comentarios.append({
            "id": c.id,
            "conteudo": c.conteudo,
            "display_name": name or c.user.username,
            "created_at": c.created_at.isoformat(),
        })
    return JsonResponse({"comentarios": comentarios})


@login_required
@require_POST
def api_forum_comentar(request, post_id):
    """Adiciona comentário a um post."""
    post = get_object_or_404(PostForum, pk=post_id)
    body = json.loads(request.body) if request.body else {}
    conteudo = body.get("conteudo", "").strip()

    if not conteudo:
        return JsonResponse({"error": "Conteudo e obrigatorio."}, status=400)

    comentario = ComentarioForum.objects.create(
        post=post, user=request.user, conteudo=conteudo,
    )
    return JsonResponse({"id": comentario.id})


@login_required
@require_POST
def api_forum_curtir(request, post_id):
    """Toggle curtida em um post."""
    post = get_object_or_404(PostForum, pk=post_id)

    if post.curtidas.filter(pk=request.user.pk).exists():
        post.curtidas.remove(request.user)
        curtiu = False
    else:
        post.curtidas.add(request.user)
        curtiu = True

    return JsonResponse({"ok": True, "curtiu": curtiu, "total": post.curtidas.count()})
