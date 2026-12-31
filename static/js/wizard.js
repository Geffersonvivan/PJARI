/**
 * P-JARI Wizard — controla o fluxo de 6 passos do processo.
 *
 * Passo 1: Upload do PDF consolidado (modal com drag-and-drop)
 * Passo 2: Revisão dos dados extraídos + data_sessao manual
 * Passo 3: Admissibilidade
 * Passo 4: Teses
 * Passo 5: Parecer
 * Passo 6: Finalizar
 */

(function () {
  "use strict";

  const root = document.getElementById("wizard-root");
  if (!root) return;

  // ── Config do data-* ──────────────────────────────────────────────────
  const processoId = root.dataset.processoId;
  const csrf = root.dataset.csrf;
  let currentPasso = parseInt(root.dataset.passo, 10);
  let currentFase = root.dataset.fase;

  const urls = {
    fase: root.dataset.urlFase,
    avancar: root.dataset.urlAvancar,
    taskStatus: root.dataset.urlTaskStatus,
    wizard: root.dataset.urlWizard,
    documentosUpload: root.dataset.urlDocumentosUpload,
    dadosExtraidos: root.dataset.urlDadosExtraidos,
    confirmarDados: root.dataset.urlConfirmarDados,
    admissibilidadeConfirmar: root.dataset.urlAdmissibilidadeConfirmar,
    admissibilidadeRecalcular: root.dataset.urlAdmissibilidadeRecalcular,
    tesesConfirmar: root.dataset.urlTesesConfirmar,
    tesesReextrair: root.dataset.urlTesesReextrair,
    parecerDados: root.dataset.urlParecerDados,
    parecerEditar: root.dataset.urlParecerEditar,
    auditoriaFinalizar: root.dataset.urlAuditoriaFinalizar,
    auditoriaRefazer: root.dataset.urlAuditoriaRefazer,
    pastasListar: root.dataset.urlPastasListar,
    processoMover: root.dataset.urlProcessoMover,
  };

  // ── Transição limpa entre fases ────────────────────────────────────────
  var transitionOverlay = document.getElementById("wizard-transition");

  function transitionReload() {
    if (transitionOverlay) {
      transitionOverlay.classList.remove("fade-out");
      transitionOverlay.style.pointerEvents = "all";
    }
    requestAnimationFrame(function() { location.reload(); });
  }

  // Fade-out do overlay após carregamento completo
  if (transitionOverlay) {
    transitionOverlay.classList.add("fade-out");
    transitionOverlay.addEventListener("transitionend", function() {
      transitionOverlay.style.pointerEvents = "none";
    }, { once: true });
  }

  // ── Helpers ────────────────────────────────────────────────────────────

  function api(url, opts = {}) {
    const headers = { "X-CSRFToken": csrf };
    if (!(opts.body instanceof FormData)) {
      headers["Content-Type"] = "application/json";
    }
    return fetch(url, { ...opts, headers: { ...headers, ...opts.headers } })
      .then(function(r) {
        var ct = r.headers.get("content-type") || "";
        var isJson = ct.indexOf("application/json") !== -1;

        // Sessao expirada: o fetch segue sozinho o 302 do login e devolve a
        // pagina de login (HTML, status 200). Antes isso caia no r.json() e
        // virava o erro cru "Unexpected token '<', '<!DOCTYPE'". Agora vira
        // um aviso claro.
        if (r.redirected || (r.ok && !isJson)) {
          var errSessao = new Error("Sua sessão expirou. Recarregue a página (F5) e entre novamente.");
          errSessao.status = 401;
          throw errSessao;
        }

        if (!r.ok) {
          return r.text().then(function(body) {
            var msg, parsed = null;
            try { parsed = JSON.parse(body); msg = parsed.error; } catch(e) {}
            // Respostas de erro estruturadas que o chamador trata no .then:
            // validacao (HTTP 422) e divergencias (HTTP 409). Sem isto, caiam
            // no else abaixo e viravam JSON cru no toast — e o modal de
            // validacao (handleValidationErrors) nunca era aberto.
            if (parsed && (parsed.validation_errors || parsed.divergencias)) {
              return parsed;
            }
            if (!msg) {
              if (r.status === 403) msg = "Sessão expirada. Recarregue a página e tente novamente.";
              else if (r.status === 413) msg = "O arquivo é grande demais para ser enviado. Envie um PDF de até 100 MB.";
              else if (!isJson) msg = "O servidor não conseguiu concluir o envio (erro " + r.status + "). Recarregue a página e tente novamente.";
              else msg = "Erro " + r.status + ": " + (body || "").substring(0, 200);
            }
            var err = new Error(msg);
            err.status = r.status;
            // Sem saldo para liberar o parecer: a API manda para onde ir.
            if (parsed && parsed.sem_credito) {
              err.semCredito = true;
              err.planosUrl = parsed.planos_url || "/planos/";
            }
            throw err;
          });
        }
        return r.json();
      });
  }

  // Sem crédito: troca o conteúdo do container (quando houver) por um aviso
  // com o caminho para os planos; sem container, avisa e redireciona.
  // Retorna true se o erro era de falta de crédito (e já foi tratado).
  function tratarSemCredito(e, containerId) {
    if (!e || !e.semCredito) return false;
    var url = e.planosUrl || "/planos/";
    var el = containerId ? document.getElementById(containerId) : null;
    if (el) {
      el.innerHTML =
        '<div style="text-align:center;padding:32px 16px;">' +
        '<p style="font-weight:600;margin-bottom:8px;">Parecer bloqueado: você está sem créditos</p>' +
        '<p style="margin-bottom:16px;">' + _escVal(e.message) + '</p>' +
        '<a class="pj-btn pj-btn--primary" style="text-decoration:none;" href="' + encodeURI(url) + '">Ver planos</a>' +
        '</div>';
    } else {
      pjToast(e.message);
      setTimeout(function() { window.location.href = url; }, 3000);
    }
    return true;
  }

  // ── Modal de Validação ─────────────────────────────────────────────

  function _escVal(s) {
    var d = document.createElement("div"); d.textContent = s; return d.innerHTML;
  }

  function handleValidationErrors(data, retryWithForce) {
    if (!data.validation_errors) return false;

    var modal = document.getElementById("modal-validacao");
    var body  = document.getElementById("modal-validacao-body");
    var btnForcar = document.getElementById("modal-validacao-forcar");
    var btnFechar = document.getElementById("modal-validacao-fechar");
    // Defensivo: se o modal não estiver no DOM, não deixar o erro silencioso —
    // mostra as mensagens de validação por toast. (Antes retornava false e o
    // chamador ignorava, fazendo o 422 "não acontecer nada".)
    if (!modal || !body) {
      var _msgs = (data.validation_errors || []).map(function(e) {
        return "• " + e.mensagem + (e.solucao ? "\n  " + e.solucao : "");
      }).join("\n");
      if (_msgs) pjToast(_msgs);
      return false;
    }

    // Renderizar erros
    var html = '<ul class="space-y-3">';
    data.validation_errors.forEach(function(e) {
      var icon = e.bloqueante
        ? '<i class="ph ph-prohibit text-red-500"></i>'
        : '<i class="ph ph-warning text-amber-500"></i>';
      html += '<li class="flex gap-3 items-start p-3 rounded-lg ' +
        (e.bloqueante ? 'bg-red-50 border border-red-200' : 'bg-amber-50 border border-amber-200') + '">' +
        '<span class="mt-0.5 text-lg">' + icon + '</span>' +
        '<div>' +
          '<p class="font-medium text-gray-800 text-sm">' + _escVal(e.mensagem) + '</p>' +
          '<p class="text-xs text-gray-500 mt-1">' + _escVal(e.solucao) + '</p>' +
        '</div></li>';
    });
    html += '</ul>';
    body.innerHTML = html;

    // Botão Forçar Avanço
    if (data.pode_forcar && retryWithForce) {
      btnForcar.classList.remove("hidden");
      btnForcar.onclick = function() {
        modal.classList.add("hidden");
        modal.classList.remove("flex");
        retryWithForce();
      };
    } else {
      btnForcar.classList.add("hidden");
      btnForcar.onclick = null;
    }

    // Botão Fechar
    btnFechar.onclick = function() {
      modal.classList.add("hidden");
      modal.classList.remove("flex");
    };

    // Mostrar modal
    modal.classList.remove("hidden");
    modal.classList.add("flex");
    return true;
  }

  function showStep(n) {
    document.querySelectorAll(".wizard-step").forEach((el) => {
      el.classList.toggle("hidden", parseInt(el.dataset.step, 10) !== n);
    });
    currentPasso = n;
    updateStepper(n);
    // Passo 6 (finalizar): parecer longo rola com a página, não por dentro.
    document.documentElement.classList.toggle("wz-scroll", n === 6);
  }

  function updateStepper(n) {
    const CHECK = '<svg class="pj-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7"/></svg>';
    const cells = document.querySelectorAll("#stepper-bars .pj-st-cell");
    cells.forEach((cell, i) => {
      const step = i + 1;
      const seg = cell.querySelector(".pj-st-seg");
      const node = cell.querySelector(".pj-st-node");
      const ttl = cell.querySelector(".pj-st-ttl");
      const dsc = cell.querySelector(".pj-st-dsc");
      cell.classList.toggle("cur", step === n);
      if (seg) seg.classList.toggle("done", step <= n && n > 1);
      if (node) {
        node.classList.remove("done", "cur");
        if (step < n) {
          node.classList.add("done");
          node.innerHTML = CHECK;
        } else {
          if (step === n) node.classList.add("cur");
          node.textContent = String(step);
        }
      }
      if (ttl) {
        ttl.classList.remove("done", "cur");
        if (step < n) ttl.classList.add("done");
        else if (step === n) ttl.classList.add("cur");
      }
      if (dsc) dsc.classList.toggle("cur", step === n);
    });
    const passoEl = document.getElementById("st-passo");
    if (passoEl) passoEl.textContent = "Passo " + n + " de 6";
  }

  function showLoading(id) {
    const el = document.getElementById(id);
    if (el) el.classList.remove("hidden");
    // Nova tentativa em andamento: remove um aviso de falha anterior para não
    // deixar o erro preso na tela depois que a etapa reprocessa e avança.
    var falha = document.getElementById("wizard-falha");
    if (falha) falha.remove();
    if (typeof hidePdfSidebar === "function") hidePdfSidebar();
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function hideLoading(id) {
    const el = document.getElementById(id);
    if (el) {
      el.classList.add("hidden");
      if (el._phaseProg) { el._phaseProg.stop(); el._phaseProg = null; }
    }
  }

  function pollTask(taskId, onDone, loadingId, faseFallback) {
    const url = urls.taskStatus.replace("__TASK__", taskId);
    const startTime = Date.now();
    const TIMEOUT_MS = 9 * 60 * 1000; // 9 min — DEVE ser > time_limit da task Celery (480s), senão mostra "timeout" com task ainda viva
    // Fallback por fase: alguns result backends do Celery não persistem
    // SUCCESS/FAILURE e o AsyncResult fica "PENDING" para sempre — a UI travava
    // no spinner (ex.: extração parada em "FINALIZANDO EXTRAÇÃO..."). Quando
    // habilitado, também observamos a fase do processo: se ela avançou (ou o
    // auto-recovery do servidor destravou), recarregamos. Só use em fluxos cujo
    // término é uma mudança de fase (não nos encadeados que aguardam via pollFase).
    const startPasso = currentPasso;
    let done = false;
    function finish(fn) { if (done) return; done = true; fn(); }

    // Fallback por fase só deve recarregar quando o backend atinge uma fase
    // ESTÁVEL que a página recarregada sabe tratar sozinha (tela de confirmação,
    // polling próprio, ou passo final). A fase transitória "parecer" — setada
    // pela view (avancar_fase(PARECER)) ANTES da task de fundo começar — NÃO
    // conta: recarregar nela cai numa tela de parecer vazia e sem polling, que
    // era a origem do loop de reconfirmação (bug #1). Esperamos "parecer_gerando"
    // (a task assumiu → a página recarregada faz pollFaseChange(5)) ou a auditoria.
    function _faseEstavelParaReload(d) {
      if (!d || !d.fase) return false;
      var f = d.fase;
      if (f.indexOf("aguardando") !== -1) return true;          // *_aguardando → tela de confirmação
      if (f.indexOf("gerando") !== -1) return true;             // parecer_gerando → pollFaseChange(5)
      if (f === "documentos_extraidos") return true;            // revisão passo 2
      if (f === "auditoria" || f === "finalizado") return true; // passo 6
      return false;
    }

    const checkFase = () => {
      if (done || !faseFallback || !urls.fase) return;
      api(urls.fase)
        .then((d) => {
          if (done || !d) return;
          if (d.erro && !_faseEstavelParaReload(d)) {
            finish(() => mostrarFalha(d.erro));
            return;
          }
          if (_faseEstavelParaReload(d)) {
            finish(() => { if (loadingId) hideLoading(loadingId); transitionReload(); });
          }
        })
        .catch(() => {});
    };

    const poll = () => {
      if (done) return;
      if (Date.now() - startTime > TIMEOUT_MS) {
        if (loadingId) hideLoading(loadingId);
        pjToast("Tempo limite excedido. Recarregue a página e tente novamente.");
        return;
      }
      api(url)
        .then((data) => {
          if (done) return;
          if (data.status === "SUCCESS") {
            finish(() => { if (loadingId) hideLoading(loadingId); onDone(data.result); });
          } else if (data.status === "FAILURE") {
            finish(() => {
              if (loadingId) hideLoading(loadingId);
              var msg = (data.result && data.result.erro) ? data.result.erro : "Erro no processamento. Tente novamente.";
              pjToast(msg);
            });
          } else {
            checkFase();
            setTimeout(poll, 3000);
          }
        })
        .catch(() => setTimeout(poll, 5000));
    };
    poll();
  }

  // ── Falha de etapa: aviso fixo com "Tentar novamente" ────────────────────
  // O servidor devolve `erro` em urls.fase quando uma etapa de fundo falhou.
  // Sem isto a tela girava até o tempo limite, ou recarregava sem explicar.
  function mostrarFalha(msg, semBotao) {
    document.querySelectorAll('[id$="-loading"]').forEach(function(el) { el.classList.add("hidden"); });
    var antigo = document.getElementById("wizard-falha");
    if (antigo) antigo.remove();
    var alvo = document.querySelector('.wizard-step[data-step="' + currentPasso + '"]') || root;
    var box = document.createElement("div");
    box.id = "wizard-falha";
    box.className = "pj-alert pj-alert--danger";
    box.setAttribute("role", "alert");
    box.style.cssText = "max-width:48rem;margin:0 auto 16px";
    var corpo = document.createElement("div");
    corpo.className = "flex-1";
    var titulo = document.createElement("span");
    titulo.className = "pj-alert__title";
    titulo.textContent = "Esta etapa não foi concluída";
    var texto = document.createElement("p");
    texto.style.margin = "2px 0 12px";
    texto.textContent = msg;
    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "pj-btn pj-btn--sm pj-btn--secondary";
    btn.textContent = "Tentar novamente";
    btn.addEventListener("click", function() {
      box.remove();
      var reextrair = document.getElementById("btn-reextrair-teses");
      if (currentPasso === 4 && reextrair) { reextrair.click(); return; }
      transitionReload();
    });
    corpo.appendChild(titulo); corpo.appendChild(texto);
    if (semBotao) texto.style.margin = "2px 0 0"; else corpo.appendChild(btn);
    box.appendChild(corpo);
    alvo.insertBefore(box, alvo.firstChild);
  }

  function pollFase(faseEsperada, onDone, loadingId) {
    var startTime = Date.now();
    var TIMEOUT_MS = 9 * 60 * 1000; // 9 min — alinhado com o time_limit das tasks Celery
    function check() {
      if (Date.now() - startTime > TIMEOUT_MS) {
        if (loadingId) hideLoading(loadingId);
        transitionReload();
        return;
      }
      api(urls.fase)
        .then(function(data) {
          if (data.fase === faseEsperada) {
            if (loadingId) hideLoading(loadingId);
            onDone();
          } else if (data.erro) {
            mostrarFalha(data.erro);
          } else {
            setTimeout(check, 3000);
          }
        })
        .catch(function(e) { setTimeout(check, 5000); });
    }
    check();
  }

  function renderMarkdown(container, md) {
    if (typeof marked !== "undefined" && md) {
      container.innerHTML = marked.parse(md);
    } else {
      container.textContent = md || "";
    }
  }

  function formatSize(bytes) {
    if (bytes < 1024) return bytes + " B";
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + " KB";
    return (bytes / (1024 * 1024)).toFixed(1) + " MB";
  }

  // ── Passo 1: Upload do Consolidado (modal drag-and-drop) ──────────────

  // ── Passo 1: Upload — lógica do drop-zone está inline no template.
  //    O template chama window._wizDoUpload() quando o botão é clicado.
  //    O arquivo selecionado fica em window._wizSelectedFile.

  // Animação da barra de extração: a barra sobe de 5→95% e as mensagens vão
  // girando, passando a sensação de que a IA está trabalhando no caso. Usada
  // tanto no upload pelo modal quanto no carregamento vindo da home (onde antes
  // a barra ficava congelada em 1% até a tela trocar). Retorna { stop }.
  function startDocProgress() {
    var pct = 5;
    var bar   = document.getElementById("doc-progress-bar");
    var pctEl = document.getElementById("doc-progress-pct");
    var msgEl = document.getElementById("doc-progress-msg");
    var messages = [
      [5,  "LENDO O PDF DO PROCESSO..."],
      [22, "EXTRAINDO O TEXTO DAS PEÇAS..."],
      [40, "IDENTIFICANDO O RECORRENTE E O AUTO..."],
      [58, "RECONHECENDO AS DATAS DO PROCESSO..."],
      [75, "CALCULANDO OS PRAZOS..."],
      [90, "ORGANIZANDO OS DADOS DO RECURSO..."],
    ];
    var msgIdx = 1;
    if (bar)   bar.style.width = "5%";
    if (pctEl) pctEl.textContent = "5%";
    if (msgEl) msgEl.textContent = messages[0][1];

    var interval = setInterval(function() {
      if (pct >= 95) return;
      // Incremento maior no início, desacelera ao final.
      var step = pct < 30 ? (Math.random() * 5 + 3) :
                 pct < 70 ? (Math.random() * 3 + 1.5) :
                            (Math.random() * 1.5 + 0.3);
      pct += step;
      if (pct > 95) pct = 95;
      if (bar)   bar.style.width = Math.floor(pct) + "%";
      if (pctEl) pctEl.textContent = Math.floor(pct) + "%";
      if (msgEl && msgIdx < messages.length && pct >= messages[msgIdx][0]) {
        msgEl.textContent = messages[msgIdx][1];
        msgIdx++;
      }
    }, 600);

    return { stop: function() { clearInterval(interval); } };
  }

  // Frases rotativas para telas de espera longas (admissibilidade, parecer):
  // mostram que a IA esta trabalhando em vez de um texto parado. Avanca pelas
  // mensagens e segura na ultima; a de indice 0 deve ser o texto que ja aparece.
  function startPhaseMessages(el, messages, intervalMs) {
    if (!el || !messages || !messages.length) return { stop: function() {} };
    el.textContent = messages[0];
    var idx = 0;
    var interval = setInterval(function() {
      if (idx >= messages.length - 1) return;
      idx++;
      el.textContent = messages[idx];
    }, intervalMs || 2500);
    return { stop: function() { clearInterval(interval); } };
  }

  // Liga as frases a um overlay de loading pelo id; hideLoading(id) para sozinho.
  function startLoadingMessages(id, msgSelector, messages, intervalMs) {
    var el = document.getElementById(id);
    if (!el) return;
    if (el._phaseProg) el._phaseProg.stop();
    el._phaseProg = startPhaseMessages(el.querySelector(msgSelector), messages, intervalMs);
  }

  function doUpload() {
    var selectedFile = window._wizSelectedFile;
    console.log("[WIZARD] doUpload chamado, file=", selectedFile);
    if (!selectedFile) { console.error("[WIZARD] Sem arquivo!"); return; }

    const fd = new FormData();
    fd.append("consolidado", selectedFile);

    console.log("[WIZARD] Enviando POST para:", urls.documentosUpload);
    api(urls.documentosUpload, { method: "POST", body: fd, headers: { "X-CSRFToken": csrf } })
        .then((data) => {
          if (data.ok) {
            // Fechar modal e mostrar barra de progresso
            const modal = document.getElementById("modal-documentos");
            if (modal) modal.classList.add("hidden");
            showLoading("doc-loading");

            // Execução síncrona (sem Celery) — reload direto
            if (!data.task_id || data.task_id === "sync") {
              setTimeout(() => transitionReload(), 500);
              return;
            }

            // Barra de extração animada (barra sobe + mensagens girando)
            const prog = startDocProgress();

            pollTask(data.task_id, () => {
              prog.stop();
              transitionReload();
            }, null, true);
          } else {
            pjToast(data.error || "Erro no upload.");
            setTimeout(transitionReload, 3500);
          }
        })
        .catch((e) => {
          pjToast(e && e.message ? e.message : "Erro de conexão.");
          setTimeout(transitionReload, 3500);
        });
  }
  window._wizDoUpload = doUpload;

  // ── Passo 2: Dados Extraídos ──────────────────────────────────────────

  // ── Botão colar data (lê clipboard e seta no input type=date) ──────
  function initDatePaste() {
    document.querySelectorAll("#form-dados-extraidos .btn-colar-data").forEach(function(btn) {
      btn.addEventListener("click", function() {
        var inp = btn.closest(".relative").querySelector("input.date-paste");
        if (!inp) return;
        navigator.clipboard.readText().then(function(text) {
          text = text.trim();
          var iso = brDateToIso(text);
          if (/^\d{4}-\d{2}-\d{2}$/.test(iso)) {
            inp.value = iso;
            btn.classList.add("ok");
            btn.querySelector("i").className = "ph ph-check-circle";
            setTimeout(function() {
              btn.classList.remove("ok");
              btn.querySelector("i").className = "ph ph-clipboard-text";
            }, 1500);
          } else {
            pjToast("Texto copiado não é uma data válida (DD/MM/AAAA):\n" + text);
          }
        }).catch(function(e) {
          pjToast("Não consegui ler a área de transferência.\nCole a data direto no campo com Ctrl+V — ou libere o acesso ao clipboard no ícone da barra de endereço.");
        });
      });
    });

    // Manter paste via Ctrl+V também
    document.querySelectorAll("#form-dados-extraidos input.date-paste").forEach(function(inp) {
      inp.addEventListener("paste", function(e) {
        var pasted = (e.clipboardData || window.clipboardData).getData("text").trim();
        var iso = brDateToIso(pasted);
        if (/^\d{4}-\d{2}-\d{2}$/.test(iso)) {
          e.preventDefault();
          inp.value = iso;
        }
      });
    });
  }

  function brDateToIso(brDate) {
    // "24/06/2024" -> "2024-06-24"
    if (!brDate) return "";
    var parts = brDate.split("/");
    if (parts.length === 3 && parts[2].length === 4) return parts[2] + "-" + parts[1] + "-" + parts[0];
    // Tenta ISO passthrough (já vem como 2024-06-24)
    if (/^\d{4}-\d{2}-\d{2}$/.test(brDate)) return brDate;
    return brDate;
  }

  function loadDadosExtraidos() {
    api(urls.dadosExtraidos)
      .then((data) => {
        setExtractedField("pa", data.pa);
        setExtractedField("recorrente", data.recorrente);
        setExtractedField("paginas-defesa", data.paginas_defesa);

        // Datas extraídas do PDF (prazo_final e data_protocolo são manuais)
        setExtractedDateField("data-infracao", data.data_infracao);
        setExtractedDateField("data-na", data.data_na);
        setExtractedDateField("data-np", data.data_np);
        setExtractedDateField("data-instauracao", data.data_instauracao);

        // Tipo penalidade
        if (data.tipo_penalidade) {
          var sel = document.getElementById("field-tipo-penalidade");
          if (sel) sel.value = data.tipo_penalidade;
        }
        // Por pontos, a data do limite de pontos é a mesma do encerramento da multa.
        setExtractedDateField("data-conclusao-multa", data.data_conclusao_multa || data.data_totalizacao_pontos);
        setExtractedField("origem-suspensao", data.origem_suspensao);
        setExtractedField("defesa-previa", data.tem_defesa_previa);
        mostrarLeitura("pa", data.leitura, "pa");
        mostrarLeitura("origem-suspensao", data.leitura, "origem_suspensao");
        mostrarLeitura("data-conclusao-multa", data.leitura, "data_conclusao_multa");
        if (data.tipo_penalidade === "suspensao" || data.tipo_penalidade === "cassacao") {
          mostrarLeitura("data-np", data.leitura, "data_np");
        }
        mostrarLeitura("defesa-previa", data.leitura, "tem_defesa_previa");
        atualizarMultaOrigem();

        // Data sessão (extraída do PDF ou já existente)
        if (data.data_sessao) {
          var ds = document.querySelector('[name="data_sessao"]');
          if (ds && !ds.value) ds.value = brDateToIso(data.data_sessao);
        }

        // Confidence badges
        if (data.confianca) {
          setConfidenceBadge("recorrente", data.confianca.recorrente);
          setConfidenceBadge("data-infracao", data.confianca.data_infracao);
          setConfidenceBadge("data-na", data.confianca.data_na);
          setConfidenceBadge("data-np", data.confianca.data_np);
          setConfidenceBadge("data-instauracao", data.confianca.data_instauracao);

          if (data.confianca.tipo_penalidade) setConfidenceBadge("tipo-penalidade", data.confianca.tipo_penalidade);
        }


        initDatePaste();
      })
      .catch(() => {});
  }

  // Ajusta os campos ao tipo de penalidade. A multa de origem só importa na suspensão e na
  // cassação; "por pontos", só na suspensão.
  function atualizarMultaOrigem() {
    var sel = document.getElementById("field-tipo-penalidade");
    var bloco = document.getElementById("bloco-multa-origem");
    if (!sel || !bloco) return;
    var grave = sel.value === "suspensao" || sel.value === "cassacao";
    bloco.classList.toggle("hidden", !grave);
    document.getElementById("bloco-origem-suspensao").classList.toggle("hidden", sel.value !== "suspensao");

    // Na suspensão e na cassação, a notificação e a defesa prévia são as desse processo.
    var nome = sel.value === "cassacao" ? "cassação" : "suspensão";
    document.getElementById("bloco-defesa-previa").classList.toggle("hidden", !sel.value);
    document.getElementById("rotulo-defesa-previa").textContent =
      grave ? "Houve defesa prévia no processo de " + nome + "?" : "Houve defesa prévia?";
    document.getElementById("ajuda-defesa-suspensao").classList.toggle("hidden", !grave);
    document.getElementById("rotulo-data-np").textContent =
      grave ? "Data da Notif. da " + nome.charAt(0).toUpperCase() + nome.slice(1) : "Data da Notif. Penalidade";
    document.getElementById("ajuda-data-np").classList.toggle("hidden", !grave);
  }

  var selPenalidade = document.getElementById("field-tipo-penalidade");
  if (selPenalidade) selPenalidade.addEventListener("change", function () {
    var bloco = document.getElementById("bloco-multa-origem");
    var antes = bloco && bloco.classList.contains("hidden");
    atualizarMultaOrigem();
    // Entre multa e suspensão muda a defesa de que se fala: a resposta anterior não vale.
    if (bloco && antes !== bloco.classList.contains("hidden")) {
      var defesa = document.getElementById("field-defesa-previa");
      defesa.value = "";
      defesa.dispatchEvent(new Event("change"));
    }
  });

  // Diz de que página o dado veio ou que não foi encontrado. O campo vazio fica
  // destacado (manual-field) e o aviso acompanha o que o julgador digitar.
  function mostrarLeitura(name, leitura, chave) {
    var field = document.getElementById("field-" + name);
    var aviso = document.getElementById("leitura-" + name);
    if (!field || !aviso) return;
    var lido = leitura && leitura[chave];
    function atualizar() {
      var texto = "";
      if (!field.value) texto = leitura && !lido ? "Não confirmado no PDF. Preencha à mão." : "Preencha à mão.";
      else if (lido && field.value === lido.valor) {
        texto = "Lido " + (lido.pagina ? "na página " + lido.pagina + " do PDF" : "no PDF") + ". Confira.";
      }
      aviso.textContent = texto;
      aviso.style.color = field.value ? "" : "var(--warning)";
      aviso.hidden = !texto;
    }
    field.addEventListener("input", atualizar);
    field.addEventListener("change", atualizar);
    field.dispatchEvent(new Event("change")); // acerta o destaque e o aviso
  }

  function setExtractedField(name, value) {
    var field = document.getElementById("field-" + name);
    if (field) field.value = value || "";
  }

  function setExtractedDateField(name, brDate) {
    var field = document.getElementById("field-" + name);
    if (field) field.value = brDateToIso(brDate);
  }

  function setConfidenceBadge(fieldName, nivel) {
    var badge = document.getElementById("conf-" + fieldName);
    if (!badge) return;
    var n = (nivel || "MEDIA").toUpperCase();
    badge.className = "conf-badge";
    var tip = "";
    if (n === "ALTA") {
      badge.classList.add("conf-alta");
      badge.textContent = "alta";
      tip = "Extraído com alta certeza";
    } else if (n === "MEDIA") {
      badge.classList.add("conf-media");
      badge.textContent = "media";
      tip = "Inferido pelo contexto — confira o valor";
    } else {
      badge.classList.add("conf-baixa");
      badge.textContent = "baixa";
      tip = "Ambíguo — preencha manualmente";
    }
    // Tooltip via click
    var span = document.createElement("span");
    span.className = "conf-tooltip";
    span.textContent = tip;
    badge.appendChild(span);
    badge.addEventListener("click", function(e) {
      e.stopPropagation();
      // Fechar outros
      document.querySelectorAll(".conf-badge.show-tip").forEach(function(b) {
        if (b !== badge) b.classList.remove("show-tip");
      });
      badge.classList.toggle("show-tip");
    });
    badge.classList.remove("hidden");
  }

  // Fechar tooltips ao clicar fora
  document.addEventListener("click", function() {
    document.querySelectorAll(".conf-badge.show-tip").forEach(function(b) {
      b.classList.remove("show-tip");
    });
  });

  // Campos manuais: remover destaque âmbar ao preencher
  document.querySelectorAll(".manual-field").forEach(function(input) {
    function checkAmbar() {
      if (input.value) {
        input.classList.remove("pj-input--manual");
      } else {
        input.classList.add("pj-input--manual");
      }
    }
    input.addEventListener("input", checkAmbar);
    input.addEventListener("change", checkAmbar);
    // Checar estado inicial (pode já vir preenchido)
    setTimeout(checkAmbar, 500);
  });

  var formDados = document.getElementById("form-dados-extraidos");
  if (formDados) {
    formDados.addEventListener("submit", function(e) {
      e.preventDefault();

      // Validar campo obrigatório: data_infracao
      var dataInfracaoField = document.getElementById("field-data-infracao");
      if (!dataInfracaoField.value) {
        dataInfracaoField.classList.add("pj-input--error");
        dataInfracaoField.focus();
        var msg = dataInfracaoField.closest("div").parentElement.querySelector(".field-error-msg");
        if (!msg) {
          msg = document.createElement("p");
          msg.className = "field-error-msg text-xs text-red-500 mt-1 font-medium";
          msg.textContent = "Preencha a data da infração consultando o PDF ao lado.";
          dataInfracaoField.closest("div").parentElement.appendChild(msg);
        }
        return;
      }
      dataInfracaoField.classList.remove("pj-input--error");
      var errMsg = dataInfracaoField.closest("div").parentElement.querySelector(".field-error-msg");
      if (errMsg) errMsg.remove();

      var tipoPenalidade = document.getElementById("field-tipo-penalidade").value;
      // Campo oculto pelo tipo de penalidade não vai: não enviar o que o julgador não vê.
      var temMultaOrigem = tipoPenalidade === "suspensao" || tipoPenalidade === "cassacao";
      var dataMulta = temMultaOrigem ? document.getElementById("field-data-conclusao-multa").value : "";
      var origemSuspensao = tipoPenalidade === "suspensao"
        ? document.getElementById("field-origem-suspensao").value : "";
      if (tipoPenalidade === "suspensao" && dataMulta && !origemSuspensao) {
        pjToast("Escolha a origem da suspensão: por pontos ou por infração específica.");
        document.getElementById("field-origem-suspensao").focus();
        return;
      }
      var body = {
        data_sessao: formDados.querySelector('[name="data_sessao"]').value,
        pa: document.getElementById("field-pa").value,
        recorrente: document.getElementById("field-recorrente").value,
        prazo_final: document.getElementById("field-prazo-final").value,
        data_protocolo: document.getElementById("field-data-protocolo").value,
        paginas_defesa: document.getElementById("field-paginas-defesa").value,
        data_infracao: dataInfracaoField.value,
        data_na: document.getElementById("field-data-na").value,
        data_np: document.getElementById("field-data-np").value,
        data_instauracao: document.getElementById("field-data-instauracao").value,
        tipo_penalidade: tipoPenalidade,
        data_conclusao_multa: dataMulta,
        data_totalizacao_pontos: origemSuspensao === "pontos" ? dataMulta : "",
        tem_defesa_previa: tipoPenalidade ? document.getElementById("field-defesa-previa").value : "",
      };

      var campoJari = document.getElementById("field-jari"); // só para quem ainda não informou
      if (campoJari) body.jari = campoJari.value;

      // dispensa: "force_validacao" (avisos) ou "force" (avisos e divergências com o PDF)
      function enviarConfirmacao(dispensa) {
        var payload = Object.assign({}, body);
        if (dispensa) payload[dispensa] = true;
        showLoading("dados-loading");
        if (typeof hidePdfSidebar === "function") hidePdfSidebar();
        startLoadingMessages("dados-loading", ".text-gray-600", [
          "Calculando admissibilidade...",
          "Conferindo as datas do processo...",
          "Verificando a tempestividade do recurso...",
          "Checando prescrição e decadência...",
          "Montando os requisitos de admissão...",
        ], 2200);

        api(urls.confirmarDados, { method: "POST", body: JSON.stringify(payload) })
          .then(function(data) {
            // Erros de validação (HTTP 422)
            if (data.validation_errors) {
              hideLoading("dados-loading");
              handleValidationErrors(data, function() { enviarConfirmacao("force_validacao"); });
              return;
            }
            // Divergências detectadas (HTTP 409)
            if (data.divergencias) {
              hideLoading("dados-loading");
              var msg = "ATENÇÃO — Divergências entre dados informados e extraídos do PDF:\n\n";
              data.divergencias.forEach(function(d) {
                msg += "• " + d.campo + ": PDF=" + d.gemini + " / Informado=" + d.informado + "\n";
              });
              msg += "\nDeseja avançar mesmo assim? (Os dados INFORMADOS serão utilizados)";
              if (confirm(msg)) {
                enviarConfirmacao("force");
              }
              return;
            }
            if (data.ok && data.task_id && data.task_id !== "sync") {
              pollTask(data.task_id, function() { transitionReload(); }, "dados-loading", true);
            } else if (data.ok) {
              setTimeout(function() { transitionReload(); }, 500);
            } else {
              hideLoading("dados-loading");
              pjToast(data.error || "Erro ao confirmar dados.");
            }
          })
          .catch(function(e) {
            hideLoading("dados-loading");
            pjToast(e && e.message ? e.message : "Erro de conexão.");
          });
      }
      enviarConfirmacao(null);
    });
  }

  // ── Passo 3: Admissibilidade ───────────────────────────────────────────

  var ADM_CFG = [
    { key: "tempestivo",    fundKey: "tempestivo",    apiFlag: "is_tempestivo",                       apiJulgador: "tempestivo",          bodyKey: "julgador_tempestivo",          nome: "Tempestividade",                  icon: "ph-timer",              color: "#2563eb" },
    { key: "punitiva",      fundKey: "punitiva",      apiFlag: "has_prescricao_punitiva",             apiJulgador: "punitiva",            bodyKey: "julgador_punitiva",            nome: "Prescrição Punitiva",             icon: "ph-scales",             color: "#ea580c" },
    { key: "intercorrente", fundKey: "intercorrente",  apiFlag: "has_prescricao_intercorrente",        apiJulgador: "intercorrente",       bodyKey: "julgador_intercorrente",       nome: "Prescrição Intercorrente Trienal", icon: "ph-arrows-clockwise",  color: "#ca8a04" },
    { key: "bienal",        fundKey: "bienal",         apiFlag: "has_prescricao_intercorrente_bienal", apiJulgador: "intercorrente_bienal", bodyKey: "julgador_intercorrente_bienal", nome: "Prescrição Intercorrente Bienal", icon: "ph-calendar-blank",   color: "#7c3aed" },
    { key: "decadencia",    fundKey: "decadencia",     apiFlag: "has_decadencia",                      apiJulgador: "decadencia",          bodyKey: "julgador_decadencia",          nome: "Decadência",                      icon: "ph-prohibit",           color: "#dc2626" },
  ];

  var admDecisions = {};
  var admFundamentacoes = {};

  var _admPollTimer = null;

  function loadAdmissibilidade() {
    var baseUrl = urls.admissibilidadeConfirmar.replace("/confirmar/", "/");
    api(baseUrl)
      .then(function(data) {
        var btnConfirmar = document.getElementById("btn-confirmar-adm");
        var avisoCalc = document.getElementById("adm-calculando");

        // Cálculo ainda não concluiu (fase = ADMISSIBILIDADE, não ADMISSIBILIDADE_AGUARDANDO)
        if (data.aguardando === false) {
          // Se já tem texto, mostra erro de falha; senão, é cálculo em andamento — poll
          if (data.texto || data.tabela) {
            // Cálculo falhou — mostrar erro
            var erroDiv = document.getElementById("adm-erro");
            if (erroDiv) {
              document.getElementById("adm-erro-msg").textContent =
                "O cálculo de admissibilidade não foi concluído. Verifique os dados extraídos ou tente recalcular.";
              erroDiv.classList.remove("hidden");
            }
            if (btnConfirmar) btnConfirmar.classList.add("hidden");
            if (avisoCalc) avisoCalc.classList.add("hidden");
          } else {
            // Cálculo em andamento — manter aviso visível e poll a cada 3s
            if (btnConfirmar) { btnConfirmar.disabled = true; }
            if (avisoCalc) avisoCalc.classList.remove("hidden");
            if (!_admPollTimer) {
              _admPollTimer = setInterval(function() { loadAdmissibilidade(); }, 3000);
            }
          }
          return;
        }

        // Cálculo concluído — parar polling e habilitar botão
        if (_admPollTimer) { clearInterval(_admPollTimer); _admPollTimer = null; }
        if (avisoCalc) avisoCalc.classList.add("hidden");
        if (btnConfirmar) { btnConfirmar.disabled = false; btnConfirmar.classList.remove("hidden"); }

        // Tabela de datas sensíveis: oculta do front (backend/prompt mantidos).
        // Guarda de null caso o #adm-tabela não exista no template.
        var elTabela = document.getElementById("adm-tabela");
        if (elTabela && data.tabela) renderMarkdown(elTabela, data.tabela);
        if (data.texto) renderMarkdown(document.getElementById("adm-resultado"), data.texto);
        admFundamentacoes = data.fundamentacoes || {};
        renderAdmCards(data.flags || {}, data.julgador || {});
      })
      .catch(function(e) {
        // 404 = Admissibilidade ainda não existe — poll
        var avisoCalc = document.getElementById("adm-calculando");
        var btnConfirmar = document.getElementById("btn-confirmar-adm");
        if (btnConfirmar) { btnConfirmar.disabled = true; }
        if (avisoCalc) avisoCalc.classList.remove("hidden");
        if (!_admPollTimer) {
          _admPollTimer = setInterval(function() { loadAdmissibilidade(); }, 3000);
        }
      });
  }

  function _admResultText(cfg, autoVal) {
    if (cfg.key === "tempestivo") {
      if (autoVal === true) return "TEMPESTIVO";
      if (autoVal === false) return "INTEMPESTIVO";
      return "N/A";
    }
    if (autoVal === true) return "SIM";
    if (autoVal === false) return "NÃO";
    return "N/A";
  }

  function _admPill(cfg, autoVal) {
    if (cfg.key === "tempestivo") {
      if (autoVal === true) return { cls: "adm-pill-nao", text: "OK" };
      if (autoVal === false) return { cls: "adm-pill-sim", text: "FORA DO PRAZO" };
    } else {
      if (autoVal === true) return { cls: "adm-pill-sim", text: "SIM" };
      if (autoVal === false) return { cls: "adm-pill-nao", text: "NÃO" };
    }
    return { cls: "adm-pill-nsa", text: "N/A" };
  }

  function renderAdmCards(flags, julgador) {
    var container = document.getElementById("adm-cards");
    if (!container) return;
    var html = "";
    var cardIdx = 0;

    ADM_CFG.forEach(function(cfg) {
      var autoVal = flags[cfg.apiFlag];
      var jVal = julgador[cfg.apiJulgador];
      var pill = _admPill(cfg, autoVal);
      var autoText = _admResultText(cfg, autoVal);
      var fund = admFundamentacoes[cfg.fundKey] || "";

      // Modelo relativo: A = CONFIRMAR resultado auto, B = AFASTAR (inverter)
      // Confirmar = aceitar autoVal, Afastar = inverso do autoVal
      var confirmVal = autoVal === true ? "true" : autoVal === false ? "false" : "";
      var afastarVal = autoVal === true ? "false" : autoVal === false ? "true" : "";

      // Pre-select: se julgador já decidiu
      var selectedA = false, selectedB = false;
      if (jVal !== null && jVal !== undefined) {
        if (jVal === autoVal) selectedA = true;
        else selectedB = true;
      }

      // Mapear a decisão: confirmar = mesmo valor do auto, afastar = inverso
      if (selectedA) admDecisions[cfg.bodyKey] = confirmVal;
      else if (selectedB) admDecisions[cfg.bodyKey] = afastarVal;

      // Guardar o afastarVal para detecção de inversão dinâmica
      admDecisions["_afastar_" + cfg.bodyKey] = afastarVal;

      // Detectar se é inversão (Afastar selecionado)
      var isInvertido = selectedB;

      html += '<div class="adm-card open' + (isInvertido ? ' adm-invertido' : '') + '" style="border-left-color:' + cfg.color + ';animation-delay:' + (cardIdx * 80) + 'ms;" data-key="' + cfg.key + '">';
      cardIdx++;
      html += '  <div class="adm-card-header" onclick="this.parentElement.classList.toggle(\'open\')">';
      html += '    <div class="adm-icon" style="background:' + cfg.color + '15;color:' + cfg.color + ';"><i class="ph ' + cfg.icon + '"></i></div>';
      html += '    <span class="adm-card-title">' + cfg.nome + '</span>';
      html += '    <span class="adm-pill ' + pill.cls + '">' + pill.text + '</span>';
      if (isInvertido) html += '    <span class="adm-pill-invertido">AFASTADO</span>';
      html += '    <i class="ph ph-caret-down adm-caret"></i>';
      html += '  </div>';
      html += '  <div class="adm-card-body">';

      // Fundamentação (cálculo do sistema) — expandível
      if (fund) {
        html += '    <details class="adm-fund-details">';
        html += '      <summary class="adm-fund-summary"><i class="ph ph-calculator"></i> <strong>Fundamentação do cálculo</strong> <i class="ph ph-caret-down" style="font-size:12px;margin-left:4px;"></i></summary>';
        html += '      <div class="adm-fund-content prose-jari text-sm">' + marked.parse(fund) + '</div>';
        html += '    </details>';
      }

      // Auto result badge
      html += '    <div class="adm-auto-result"><i class="ph ph-robot"></i> Resultado técnico automático: <strong>' + autoText + '</strong></div>';

      // Radio cards: A = CONFIRMAR, B = AFASTAR
      html += '    <div class="radio-grid">';
      html += '      <div class="radio-card' + (selectedA ? ' selected' : '') + '" onclick="selectAdmCard(this,\'' + cfg.bodyKey + '\',\'' + confirmVal + '\',\'' + cfg.key + '\')">';
      html += '        <div class="radio-dot"></div>';
      html += '        <span class="radio-card-label"><i class="ph ph-check-circle"></i> Confirmar</span>';
      html += '        <span class="radio-card-sub">Manter resultado técnico</span>';
      html += '      </div>';
      html += '      <div class="radio-card' + (selectedB ? ' selected' : '') + '" onclick="selectAdmCard(this,\'' + cfg.bodyKey + '\',\'' + afastarVal + '\',\'' + cfg.key + '\')">';
      html += '        <div class="radio-dot"></div>';
      html += '        <span class="radio-card-label"><i class="ph ph-arrows-counter-clockwise"></i> Afastar</span>';
      html += '        <span class="radio-card-sub">Inverter decisão do julgador</span>';
      html += '      </div>';
      html += '    </div>';

      // Aviso de inversão
      html += '    <div class="adm-aviso-inversao" id="aviso-' + cfg.key + '" style="display:none;">';
      html += '      <i class="ph ph-warning-circle"></i> Decisão invertida pelo julgador. O resultado escolhido será usado no parecer.';
      html += '    </div>';

      html += '  </div>';
      html += '</div>';
    });

    container.innerHTML = html;

    // Mostrar avisos de inversão para seleções existentes
    ADM_CFG.forEach(function(cfg) {
      _updateInversionWarning(cfg.key);
    });
  }

  window.selectAdmCard = function(el, key, value, cfgKey) {
    var parent = el.closest(".radio-grid");
    parent.querySelectorAll(".radio-card").forEach(function(c) { c.classList.remove("selected"); });
    el.classList.add("selected");
    admDecisions[key] = value;
    if (cfgKey) _updateInversionWarning(cfgKey);
  };

  function _updateInversionWarning(cfgKey) {
    var cfg = ADM_CFG.filter(function(c) { return c.key === cfgKey; })[0];
    if (!cfg) return;
    var card = document.querySelector('.adm-card[data-key="' + cfgKey + '"]');
    if (!card) return;
    var aviso = document.getElementById("aviso-" + cfgKey);
    var pillInv = card.querySelector(".adm-pill-invertido");
    var selected = admDecisions[cfg.bodyKey];
    var afastarVal = admDecisions["_afastar_" + cfg.bodyKey];

    // Afastado = valor selecionado é igual ao valor de "Afastar"
    var isAfastado = (selected !== "" && selected !== undefined && selected === afastarVal);

    if (aviso) aviso.style.display = isAfastado ? "flex" : "none";
    if (isAfastado) {
      card.classList.add("adm-invertido");
      if (!pillInv) {
        var pill = document.createElement("span");
        pill.className = "adm-pill-invertido";
        pill.textContent = "AFASTADO";
        var caret = card.querySelector(".adm-caret");
        if (caret) caret.parentNode.insertBefore(pill, caret);
      }
    } else {
      card.classList.remove("adm-invertido");
      if (pillInv) pillInv.remove();
    }
  }

  var btnVoltarDados = document.getElementById("btn-voltar-dados");
  if (btnVoltarDados) {
    btnVoltarDados.addEventListener("click", function() {
      api(urls.avancar, { method: "POST", body: JSON.stringify({ proxima_fase: "documentos_extraidos" }) })
        .then(function(data) {
          if (data.error) { pjToast(data.error); return; }
          transitionReload();
        })
        .catch(function(e) { pjToast(e && e.message ? e.message : "Erro de conexão."); });
    });
  }

  var btnRecalcAdm = document.getElementById("btn-recalcular-adm");
  if (btnRecalcAdm) {
    btnRecalcAdm.addEventListener("click", function() {
      showLoading("adm-loading");
      api(urls.admissibilidadeRecalcular, { method: "POST" })
        .then(function(data) {
          if (data.ok) {
            if (!data.task_id || data.task_id === "sync") {
              setTimeout(function() { transitionReload(); }, 500);
            } else {
              pollTask(data.task_id, function() { transitionReload(); }, "adm-loading", true);
            }
          } else {
            hideLoading("adm-loading");
            pjToast(data.error || "Erro ao recalcular admissibilidade.");
          }
        })
        .catch(function(e) {
          hideLoading("adm-loading");
          pjToast(e && e.message ? e.message : "Erro de conexão.");
        });
    });
  }

  var btnAdm = document.getElementById("btn-confirmar-adm");
  if (btnAdm) {
    btnAdm.addEventListener("click", function() {
      // Trava anti-duplo-submit: desabilita no clique; só reabilita em erro/validação.
      // Num fluxo de sucesso a página recarrega, então o botão permanece travado
      // (nunca re-renderiza o "confirmar" depois de confirmado).
      if (btnAdm.disabled) return;
      btnAdm.disabled = true;
      function enviarAdm(forceFlag) {
        var body = {};
        ADM_CFG.forEach(function(cfg) {
          body[cfg.bodyKey] = admDecisions[cfg.bodyKey] || "";
        });
        if (forceFlag) body.force = true;

        showLoading("adm-loading");

        api(urls.admissibilidadeConfirmar, { method: "POST", body: JSON.stringify(body) })
          .then(function(data) {
            // Erros de validação (HTTP 422)
            if (data.validation_errors) {
              hideLoading("adm-loading");
              btnAdm.disabled = false;
              handleValidationErrors(data, function() { enviarAdm(true); });
              return;
            }
            if (data.ok) {
            // Sync fallback — reload direto
            if (!data.task_id || data.task_id === "sync") {
              setTimeout(function() { transitionReload(); }, 500);
              return;
            }

            if (data.skip_teses) {
              document.querySelector("#adm-loading .text-gray-600").textContent = "Gerando parecer (merito prejudicado)...";
              pollTask(data.task_id, function() { transitionReload(); }, "adm-loading", true);
            } else {
              document.querySelector("#adm-loading .text-gray-600").textContent = "Extraindo teses...";
              pollTask(data.task_id, function(result) {
                // Extração terminou → esperar análise (que roda em background)
                document.querySelector("#adm-loading .text-gray-600").textContent = "Analisando teses (fundamentação)...";
                pollFase("tese_aguardando", function() { transitionReload(); }, "adm-loading");
              }, "adm-loading");
            }
          } else {
            hideLoading("adm-loading");
            btnAdm.disabled = false;
            pjToast(data.error || "Erro ao confirmar admissibilidade.");
          }
        })
        .catch(function(e) {
          hideLoading("adm-loading");
          btnAdm.disabled = false;
          if (tratarSemCredito(e)) return;
          pjToast(e && e.message ? e.message : "Erro de conexão.");
        });
      }
      enviarAdm(false);
    });
  }

  function pollFaseChange(expectedPasso, onReady) {
    const check = () => {
      api(urls.fase)
        .then((data) => {
          if (data.passo > expectedPasso || data.fase.includes("aguardando")) {
            onReady(data);
          } else if (data.erro) {
            mostrarFalha(data.erro);
          } else {
            setTimeout(check, 3000);
          }
        })
        .catch(() => setTimeout(check, 5000));
    };
    setTimeout(check, 3000);
  }

  // ── Passo 4: Teses ─────────────────────────────────────────────────────

  var teseDecisions = {};

  function loadTeses() {
    var tesesUrl = urls.tesesConfirmar.replace("/confirmar/", "/");
    api(tesesUrl)
      .then(function(data) {
        var container = document.getElementById("teses-cards");
        var prejudicado = document.getElementById("teses-prejudicado");

        if (!data.teses || data.teses.length === 0 || data.sem_teses) {
          if (prejudicado) prejudicado.classList.remove("hidden");
          if (container) container.innerHTML = "";
          return;
        }

        var html = "";
        data.teses.forEach(function(t) {
          var selA = t.acolhida === true;
          var selB = t.acolhida === false;
          if (selA) teseDecisions[t.id] = "true";
          else if (selB) teseDecisions[t.id] = "false";

          html += '<div class="adm-card" style="border-left-color:#3b82f6;">';
          html += '  <div class="adm-card-header" onclick="this.parentElement.classList.toggle(\'open\')">';
          html += '    <div class="adm-icon" style="background:#eff6ff;color:#3b82f6;"><span style="font-weight:700;font-size:14px;">' + t.ordem + '</span></div>';
          html += '    <span class="adm-card-title">' + escapeHtml(t.titulo) + '</span>';
          html += '    <i class="ph ph-caret-down adm-caret"></i>';
          html += '  </div>';
          html += '  <div class="adm-card-body">';

          // Fundamentação (markdown)
          if (t.fundamentacao) {
            html += '    <div class="prose-jari text-sm bg-gray-50 rounded-lg p-3 mb-3" style="max-height:300px;overflow-y:auto;">' + marked.parse(t.fundamentacao) + '</div>';
          }

          // Radio A/B
          html += '    <div class="radio-grid">';
          html += '      <div class="radio-card' + (selA ? ' selected' : '') + '" onclick="selectTeseCard(this,' + t.id + ',\'true\')">';
          html += '        <div class="radio-dot"></div>';
          html += '        <span class="radio-card-label">Acolhida</span>';
          html += '        <span class="radio-card-sub">Opcao A — Deferida</span>';
          html += '      </div>';
          html += '      <div class="radio-card' + (selB ? ' selected' : '') + '" onclick="selectTeseCard(this,' + t.id + ',\'false\')">';
          html += '        <div class="radio-dot"></div>';
          html += '        <span class="radio-card-label">Não acolhida</span>';
          html += '        <span class="radio-card-sub">Opcao B — Indeferida</span>';
          html += '      </div>';
          html += '    </div>';

          html += '  </div>';
          html += '</div>';
        });

        container.innerHTML = html;
      })
      .catch(function(e) {});
  }

  function escapeHtml(str) {
    var div = document.createElement("div");
    div.textContent = str;
    return div.innerHTML;
  }

  window.selectTeseCard = function(el, teseId, value) {
    var parent = el.closest(".radio-grid");
    parent.querySelectorAll(".radio-card").forEach(function(c) { c.classList.remove("selected"); });
    el.classList.add("selected");
    teseDecisions[teseId] = value;
  };

  var btnTeses = document.getElementById("btn-confirmar-teses");
  if (btnTeses) {
    btnTeses.addEventListener("click", function() {
      // Trava anti-duplo-submit (ver btn-confirmar-adm).
      if (btnTeses.disabled) return;
      btnTeses.disabled = true;
      function enviarTeses(forceFlag) {
        var payload = { decisoes: teseDecisions };
        if (forceFlag) payload.force = true;

        showLoading("tese-loading");
        document.getElementById("tese-loading-msg").textContent = "Gerando parecer...";

        api(urls.tesesConfirmar, { method: "POST", body: JSON.stringify(payload) })
          .then(function(data) {
            if (data.validation_errors) {
              hideLoading("tese-loading");
              btnTeses.disabled = false;
              handleValidationErrors(data, function() { enviarTeses(true); });
              return;
            }
            if (data.ok) {
              if (!data.task_id || data.task_id === "sync") {
                setTimeout(function() { transitionReload(); }, 500);
                return;
              }
              pollTask(data.task_id, function() { transitionReload(); }, "tese-loading", true);
            } else {
              hideLoading("tese-loading");
              btnTeses.disabled = false;
              pjToast(data.error || "Erro ao confirmar teses.");
            }
          })
          .catch(function(e) {
            hideLoading("tese-loading");
            btnTeses.disabled = false;
            if (tratarSemCredito(e)) return;
            pjToast(e && e.message ? e.message : "Erro de conexão.");
          });
      }
      enviarTeses(false);
    });
  }

  // Botão "Tentar Novamente" — re-dispara extração de teses
  var btnReextrair = document.getElementById("btn-reextrair-teses");
  if (btnReextrair) {
    btnReextrair.addEventListener("click", function() {
      showLoading("tese-loading");
      document.getElementById("tese-loading-msg").textContent = "Extraindo teses...";

      api(urls.tesesReextrair, { method: "POST", body: JSON.stringify({}) })
        .then(function(data) {
          if (data.ok) {
            if (!data.task_id || data.task_id === "sync") {
              setTimeout(function() { transitionReload(); }, 500);
              return;
            }
            pollTask(data.task_id, function() {
              // Extração OK → esperar análise completar
              document.getElementById("tese-loading-msg").textContent = "Analisando teses (fundamentação)...";
              pollFase("tese_aguardando", function() { transitionReload(); }, "tese-loading");
            }, "tese-loading");
          } else {
            hideLoading("tese-loading");
            pjToast(data.error || "Erro ao reextrair teses.");
          }
        })
        .catch(function(e) {
          hideLoading("tese-loading");
          pjToast(e && e.message ? e.message : "Erro de conexão.");
        });
    });
  }

  // ── Passo 5: Parecer ───────────────────────────────────────────────────

  var parecerTextoOriginal = "";

  // ── Copiar por seção (portado do projeto antigo) ──────────────────────
  var COPY_SECTIONS = [
    { label: "Ementa",          from: "EMENTA",                 to: "RELATÓRIO",               skipTitle: true },
    { label: "Relatório",       from: "RELATÓRIO",              to: ["FUNDAMENTAÇÃO JURÍDICA", "ADMISSIBILIDADE"], skipTitle: true },
    { label: "Fundamentação",   from: "ADMISSIBILIDADE", to: ["PARECER FINAL", "VOTO"], trimClosing: true },
    { label: "Voto",            from: ["PARECER FINAL", "VOTO"], to: null },
  ];

  function _findSectionNode(container, keys) {
    var arr = Array.isArray(keys) ? keys : [keys];
    var strongs = container.querySelectorAll("strong");
    for (var i = 0; i < strongs.length; i++) {
      var norm = strongs[i].textContent.trim().replace(/:$/, "").toUpperCase();
      for (var j = 0; j < arr.length; j++) {
        var k = arr[j].toUpperCase();
        if (norm === k || norm.indexOf(k) === 0 || k.indexOf(norm) === 0) return strongs[i];
      }
    }
    return null;
  }

  // Converte um nó em texto puro preservando quebras de linha (<br> e blocos).
  // Sem isso o voto (que usa <br>) vinha numa linha só ao colar no DETRAN.
  function _nodePlain(node) {
    var html = (node && node.innerHTML != null) ? node.innerHTML : "";
    if (!html) return (node && node.textContent ? node.textContent : "").trim();
    var tmp = document.createElement("div");
    tmp.innerHTML = html.replace(/<br\s*\/?>/gi, "\n");
    return (tmp.textContent || "").trim();
  }

  function _getSectionText(container, fromKeys, toKeys, skipTitle, trimClosing) {
    var startEl = _findSectionNode(container, fromKeys);
    if (!startEl) return null;
    var endEl = toKeys ? _findSectionNode(container, toKeys) : null;
    var block = startEl.closest("p") || startEl.parentElement;
    var endBlock = endEl ? (endEl.closest("p") || endEl.parentElement) : null;
    var parts = [];
    var node = skipTitle ? block.nextElementSibling : block;
    var closingRe = /^(este é o relatório|essa é a fundamentação|esta é a fundamentação)\.?$/i;
    while (node) {
      if (endBlock && node === endBlock) break;
      if (node.textContent) {
        var line = _nodePlain(node);
        if (trimClosing && closingRe.test(line)) { node = node.nextElementSibling; continue; }
        if (line) parts.push(line);
      }
      node = node.nextElementSibling;
    }
    return parts.join("\n").trim();
  }

  // Igual ao _getSectionText, mas devolve o HTML da seção — preserva a
  // centralização e o negrito que o DETRAN exige no voto.
  function _getSectionHtml(container, fromKeys, toKeys, skipTitle, trimClosing) {
    var startEl = _findSectionNode(container, fromKeys);
    if (!startEl) return null;
    var endEl = toKeys ? _findSectionNode(container, toKeys) : null;
    var block = startEl.closest("p") || startEl.parentElement;
    var endBlock = endEl ? (endEl.closest("p") || endEl.parentElement) : null;
    var wrap = document.createElement("div");
    var closingRe = /^(este é o relatório|essa é a fundamentação|esta é a fundamentação)\.?$/i;
    var node = skipTitle ? block.nextElementSibling : block;
    while (node) {
      if (endBlock && node === endBlock) break;
      var line = (node.textContent || "").trim();
      if (trimClosing && closingRe.test(line)) { node = node.nextElementSibling; continue; }
      wrap.appendChild(node.cloneNode(true));
      node = node.nextElementSibling;
    }
    var html = wrap.innerHTML.trim();
    return html || null;
  }

  // Escreve no clipboard com HTML formatado + texto puro. Ao colar num campo
  // rico (o do DETRAN, Word), vai o negrito/centralização; num campo simples,
  // cai no texto puro — que agora preserva as quebras de linha.
  function _writeRich(html, plain) {
    plain = plain || "";
    if (html && window.ClipboardItem && navigator.clipboard && navigator.clipboard.write) {
      try {
        var item = new ClipboardItem({
          "text/html": new Blob([html], { type: "text/html" }),
          "text/plain": new Blob([plain], { type: "text/plain" }),
        });
        return navigator.clipboard.write([item]);
      } catch (e) { /* fallback abaixo */ }
    }
    return navigator.clipboard.writeText(plain);
  }

  function _copyBtnFeedback(btn, label, ok) {
    if (ok) {
      btn.innerHTML = '<i class="ph ph-check" style="font-size:13px;color:#16a34a;"></i> Copiado!';
      btn.className = btn.className.replace("border-gray-200 bg-white text-gray-600", "border-green-300 bg-green-50 text-green-700");
    } else {
      btn.innerHTML = '<i class="ph ph-x" style="font-size:13px;"></i> Não encontrada';
    }
    setTimeout(function() {
      btn.innerHTML = '<i class="ph ph-copy" style="font-size:13px;"></i> ' + label;
      btn.className = btn.className.replace("border-green-300 bg-green-50 text-green-700", "border-gray-200 bg-white text-gray-600");
    }, 1500);
  }

  function injectCopyButtons(containerId) {
    var container = document.getElementById(containerId);
    if (!container) return;

    // Remover barra existente se houver
    var existing = container.parentNode.querySelector(".copy-bar");
    if (existing) existing.remove();

    var bar = document.createElement("div");
    bar.className = "copy-bar";
    bar.style.cssText = "display:flex;gap:6px;margin-bottom:10px;flex-wrap:wrap;";

    // Botões por seção
    COPY_SECTIONS.forEach(function(cfg) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "px-3 py-1.5 text-xs font-medium rounded-lg border border-gray-200 bg-white text-gray-600 hover:bg-blue-50 hover:border-blue-300 hover:text-blue-700 transition flex items-center gap-1";
      btn.innerHTML = '<i class="ph ph-copy" style="font-size:13px;"></i> ' + cfg.label;
      btn.addEventListener("click", function() {
        var text = _getSectionText(container, cfg.from, cfg.to, cfg.skipTitle, cfg.trimClosing);
        if (!text) { _copyBtnFeedback(btn, cfg.label, false); return; }
        var html = _getSectionHtml(container, cfg.from, cfg.to, cfg.skipTitle, cfg.trimClosing);
        _writeRich(html, text)
          .then(function() { _copyBtnFeedback(btn, cfg.label, true); })
          .catch(function() { navigator.clipboard.writeText(text).then(function() { _copyBtnFeedback(btn, cfg.label, true); }); });
      });
      bar.appendChild(btn);
    });

    // Botão "Copiar Tudo"
    var btnAll = document.createElement("button");
    btnAll.type = "button";
    btnAll.className = "px-3 py-1.5 text-xs font-medium rounded-lg border border-blue-200 bg-blue-50 text-blue-700 hover:bg-blue-100 hover:border-blue-400 transition flex items-center gap-1 ml-auto";
    btnAll.innerHTML = '<i class="ph ph-copy-simple" style="font-size:13px;"></i> Copiar Tudo';
    btnAll.addEventListener("click", function() {
      // Texto puro limpo (sem as tags <div>/<b> cruas que vinham no original)
      // e HTML formatado para colar com negrito/centralização preservados.
      var plain = (container.innerText || container.textContent || "").trim();
      var html = container.innerHTML;
      _writeRich(html, plain).then(function() {
        btnAll.innerHTML = '<i class="ph ph-check" style="font-size:13px;color:#16a34a;"></i> Copiado!';
        setTimeout(function() {
          btnAll.innerHTML = '<i class="ph ph-copy-simple" style="font-size:13px;"></i> Copiar Tudo';
        }, 1500);
      });
    });
    bar.appendChild(btnAll);

    container.parentNode.insertBefore(bar, container);
  }

  function loadParecer() {
    api(urls.parecerDados)
      .then(function(data) {
        // Badge
        var badgeEl = document.getElementById("parecer-badge");
        if (badgeEl && data.resultado) {
          if (data.resultado === "DEFERIDO") {
            badgeEl.innerHTML = '<span class="inline-flex items-center gap-2 bg-green-100 text-green-700 px-5 py-2 rounded-full text-base font-bold"><i class="ph ph-check-circle"></i> DEFERIDO</span>';
          } else {
            badgeEl.innerHTML = '<span class="inline-flex items-center gap-2 bg-red-100 text-red-700 px-5 py-2 rounded-full text-base font-bold"><i class="ph ph-x-circle"></i> INDEFERIDO</span>';
          }
        }

        // Texto
        if (data.texto) {
          parecerTextoOriginal = data.texto;
          renderMarkdown(document.getElementById("parecer-content"), data.texto);
          document.getElementById("parecer-editor").value = data.texto;
          injectCopyButtons("parecer-content");
        }

        // Provider
        var providerEl = document.getElementById("parecer-provider");
        if (providerEl && data.provider) {
          providerEl.textContent = "Gerado por: " + data.provider;
        }

        // Dossiê/fontes
        if (data.blindagem_detalhes) {
          var dossieWrap = document.getElementById("parecer-dossie-wrap");
          if (dossieWrap) {
            dossieWrap.style.display = "";
            renderMarkdown(document.getElementById("parecer-dossie"), data.blindagem_detalhes);
          }
        }
      })
      .catch(function(e) { tratarSemCredito(e, "parecer-content"); });
  }

  // Toggle editor
  var btnToggleEditor = document.getElementById("btn-toggle-editor");
  if (btnToggleEditor) {
    btnToggleEditor.addEventListener("click", function() {
      var viewEl = document.getElementById("parecer-view");
      var editorWrap = document.getElementById("parecer-editor-wrap");
      var isEditing = !editorWrap.classList.contains("hidden");

      if (isEditing) {
        // Switch back to view mode — re-render markdown
        editorWrap.classList.add("hidden");
        viewEl.classList.remove("hidden");
        var editedText = document.getElementById("parecer-editor").value;
        renderMarkdown(document.getElementById("parecer-content"), editedText);
        btnToggleEditor.innerHTML = '<i class="ph ph-pencil-simple"></i> Editar parecer';
      } else {
        // Switch to edit mode
        viewEl.classList.add("hidden");
        editorWrap.classList.remove("hidden");
        btnToggleEditor.innerHTML = '<i class="ph ph-eye"></i> Visualizar';
      }
    });
  }

  var btnFinalizar = document.getElementById("btn-finalizar-parecer");
  if (btnFinalizar) {
    btnFinalizar.addEventListener("click", function() {
      showLoading("audit-loading");

      // Se o editor está visível, salvar edições antes de auditar
      var editorWrap = document.getElementById("parecer-editor-wrap");
      var editorText = document.getElementById("parecer-editor").value;
      var hasEdits = !editorWrap.classList.contains("hidden") || (editorText && editorText !== parecerTextoOriginal);

      function dispararAuditoria(forceFlag) {
        var payload = {};
        if (forceFlag) payload.force = true;
        api(urls.auditoriaFinalizar, { method: "POST", body: JSON.stringify(payload) })
          .then(function(data) {
            if (data.validation_errors) {
              hideLoading("audit-loading");
              handleValidationErrors(data, function() { dispararAuditoria(true); });
              return;
            }
            if (data.ok) {
              if (!data.task_id || data.task_id === "sync") {
                setTimeout(function() { transitionReload(); }, 500);
                return;
              }
              pollTask(data.task_id, function(result) {
                if (result && result.erro) {
                  pjToast(result.erro);
                  setTimeout(transitionReload, 3500);
                  return;
                }
                transitionReload();
              }, "audit-loading");
            } else {
              hideLoading("audit-loading");
              pjToast(data.error || "Erro ao iniciar auditoria.");
            }
          })
          .catch(function(e) {
            hideLoading("audit-loading");
            if (tratarSemCredito(e)) return;
            pjToast(e && e.message ? e.message : "Erro de conexão.");
          });
      }

      if (hasEdits && editorText && urls.parecerEditar) {
        api(urls.parecerEditar, { method: "POST", body: JSON.stringify({ texto_editado: editorText }) })
          .then(function(saveData) {
            if (saveData.ok || saveData.conteudo_final) {
              dispararAuditoria();
            } else {
              hideLoading("audit-loading");
              pjToast(saveData.error || "Erro ao salvar edições do parecer.");
            }
          })
          .catch(function(e) {
            hideLoading("audit-loading");
            if (tratarSemCredito(e)) return;
            pjToast("Erro ao salvar edições.");
          });
      } else {
        dispararAuditoria();
      }
    });
  }

  // ── Passo 6: Editor final (editar parecer após auditoria) ──────────────
  var btnToggleFinal = document.getElementById("btn-toggle-editor-final");
  if (btnToggleFinal) {
    btnToggleFinal.addEventListener("click", function() {
      var viewEl = document.getElementById("parecer-final-view");
      var editorWrap = document.getElementById("parecer-editor-final-wrap");
      viewEl.classList.add("hidden");
      editorWrap.classList.remove("hidden");
      btnToggleFinal.classList.add("hidden");
    });
  }
  var btnCancelarFinal = document.getElementById("btn-cancelar-editor-final");
  if (btnCancelarFinal) {
    btnCancelarFinal.addEventListener("click", function() {
      document.getElementById("parecer-final-view").classList.remove("hidden");
      document.getElementById("parecer-editor-final-wrap").classList.add("hidden");
      document.getElementById("btn-toggle-editor-final").classList.remove("hidden");
      document.getElementById("parecer-editor-final").value = parecerTextoOriginal;
    });
  }
  var btnSalvarFinal = document.getElementById("btn-salvar-editor-final");
  if (btnSalvarFinal) {
    btnSalvarFinal.addEventListener("click", function() {
      var texto = document.getElementById("parecer-editor-final").value;
      api(urls.parecerEditar, { method: "POST", body: JSON.stringify({ texto_editado: texto }) })
        .then(function(data) {
          if (data.ok) {
            parecerTextoOriginal = texto;
            // Sem cabeçalho, como ao abrir a tela: o DETRAN já tem o dele.
            renderMarkdown(document.getElementById("parecer-final"), data.texto_sem_cabecalho);
            injectCopyButtons("parecer-final");
            document.getElementById("parecer-final-view").classList.remove("hidden");
            document.getElementById("parecer-editor-final-wrap").classList.add("hidden");
            document.getElementById("btn-toggle-editor-final").classList.remove("hidden");
          } else {
            pjToast(data.error || "Erro ao salvar.");
          }
        })
        .catch(function(e) { pjToast(e && e.message ? e.message : "Erro de conexão."); });
    });
  }

  // ── Passo 6: Finalizado ────────────────────────────────────────────────

  // soAuditoria: atualiza selo e checklist sem tocar no texto nem no editor.
  function loadFinalizado(soAuditoria) {
    return api(urls.parecerDados)
      .then(function(data) {
        console.log("[JARI] loadFinalizado data:", JSON.stringify({blindagem_score: data.blindagem_score, checklist: data.checklist ? data.checklist.length : 0}));
        // Parecer final (sem cabeçalho na exibição)
        if (data.texto && !soAuditoria) {
          parecerTextoOriginal = data.texto;
          renderMarkdown(document.getElementById("parecer-final"), data.texto_sem_cabecalho);
          injectCopyButtons("parecer-final");
          var editorFinal = document.getElementById("parecer-editor-final");
          if (editorFinal) editorFinal.value = data.texto;
        }

        // Tempo de julgamento
        var tempoEl = document.getElementById("tempo-julgamento");
        if (tempoEl && data.tempo_julgamento) {
          tempoEl.textContent = data.tempo_julgamento;
        }

        // Selo de blindagem (sempre visível no passo 6)
        var selo = document.getElementById("blindagem-selo");
        var icon = document.getElementById("blindagem-icon");
        var label = document.getElementById("blindagem-label");

        if (selo) {
          selo.style.display = "";
          var score = data.blindagem_score;
          var colorClass, iconClass, statusText, pulseClass;

          if (score === null || score === undefined) {
            // Auto-disparar auditoria se ainda não foi calculada
            if (currentFase === "auditoria") {
              console.log("[JARI] Score pendente + fase auditoria → disparando automaticamente");
              label.textContent = "Calculando...";
              selo.style.display = "";
              showLoading("audit-loading");
              api(urls.auditoriaFinalizar, { method: "POST", body: JSON.stringify({}) })
                .then(function(r) {
                  if (r.ok && r.task_id && r.task_id !== "sync") {
                    pollTask(r.task_id, function(res) {
                      if (res && res.erro) {
                        pjToast(res.erro);
                        setTimeout(transitionReload, 3500);
                        return;
                      }
                      transitionReload();
                    }, "audit-loading");
                  } else { transitionReload(); }
                })
                .catch(function(e) { hideLoading("audit-loading"); tratarSemCredito(e); });
              return;
            }
            colorClass = "bg-gray-50 border-gray-300";
            iconClass = "ph ph-shield text-gray-400";
            statusText = "Auditoria pendente";
            pulseClass = "";
          } else if (score >= 80) {
            colorClass = "bg-green-50 border-green-200";
            iconClass = "ph ph-shield-check text-green-600";
            statusText = score + "/100 \u00b7 Aprovado";
            pulseClass = "jari-pulse-green";
          } else if (score >= 50) {
            colorClass = "bg-yellow-50 border-yellow-200";
            iconClass = "ph ph-shield-warning text-yellow-600";
            statusText = score + "/100 \u00b7 Aten\u00e7\u00e3o";
            pulseClass = "jari-pulse-yellow";
          } else {
            colorClass = "bg-red-50 border-red-200";
            iconClass = "ph ph-x-circle text-red-600";
            statusText = score + "/100 \u00b7 Reprovado";
            pulseClass = "jari-pulse-red";
          }
          selo.className = "flex-1 flex items-center gap-3 rounded-xl px-5 py-3 border cursor-pointer select-none transition-all " + colorClass + " " + pulseClass;
          icon.className = iconClass;
          icon.style.fontSize = "26px";
          label.textContent = statusText;
        }

        // Info do processo no checklist
        var infoEl = document.getElementById("audit-processo-info");
        if (infoEl) {
          var parts = [];
          if (data.pa) parts.push("<strong>Processo:</strong> " + escapeHtml(data.pa));
          if (data.recorrente) parts.push("<strong>Recorrente:</strong> " + escapeHtml(data.recorrente));
          if (data.relator) parts.push("<strong>Relator:</strong> " + escapeHtml(data.relator));
          infoEl.innerHTML = parts.join(" &nbsp;|&nbsp; ");
        }

        // Checklist de auditoria (itens detalhados)
        var checklist = data.checklist;
        if (checklist && Array.isArray(checklist) && checklist.length > 0) {
          var container = document.getElementById("audit-checklist");
          if (container) {
            var html = "";
            var itensOk = 0;
            checklist.forEach(function(item, idx) {
              var ok = item.ok || item.passed || item.status === true;
              if (ok) itensOk++;
              var dotClass = ok ? "bg-green-500" : "bg-red-500";
              var statusLabel = ok ? "Conforme" : "N\u00e3o conforme";
              var statusColor = ok ? "text-green-700" : "text-red-700";
              var itemLabel = item.label || item.descricao || item.name || "";
              var detalhe = item.detalhe || "";

              html += '<div>';
              html += '<p class="text-sm text-gray-800 leading-relaxed">';
              html += '<strong class="text-gray-900">' + (idx + 1) + '. ' + escapeHtml(itemLabel) + ':</strong> ';
              html += '<span class="inline-flex items-center gap-1 mx-1">';
              html += '<span class="w-2.5 h-2.5 rounded-full inline-block ' + dotClass + '"></span>';
              html += '<span class="font-medium ' + statusColor + '">' + statusLabel + '</span>';
              html += '</span>';
              if (detalhe) html += ' \u2014 ' + escapeHtml(detalhe);
              html += '</p>';
              html += '</div>';
            });
            container.innerHTML = html;

            // Resultado final
            var resultDiv = document.getElementById("audit-resultado-final");
            if (resultDiv) {
              resultDiv.classList.remove("hidden");
              var total = checklist.length;
              if (itensOk === total) {
                resultDiv.className = "mt-8 rounded-xl bg-green-50 border border-green-200 px-5 py-4";
                resultDiv.innerHTML = '<p class="text-sm font-bold text-green-800 italic">' +
                  '"\u2705 RESULTADO FINAL DA AUDITORIA: APROVADO SEM RESSALVAS \u2014 ' + total + '/' + total + ' ITENS CONFORMES"</p>';
              } else {
                resultDiv.className = "mt-8 rounded-xl bg-red-50 border border-red-200 px-5 py-4";
                resultDiv.innerHTML = '<p class="text-sm font-bold text-red-800 italic">' +
                  '"\u26a0\ufe0f RESULTADO FINAL DA AUDITORIA: ' + itensOk + '/' + total + ' ITENS CONFORMES \u2014 REQUER REVIS\u00c3O"</p>';
              }
            }
          }
        }
      })
      .catch(function(e) { tratarSemCredito(e, "parecer-final"); });
  }

  // Refaz a auditoria do processo já finalizado, sobre o texto salvo.
  var btnRefazer = document.getElementById("btn-refazer-auditoria");
  if (btnRefazer) {
    btnRefazer.addEventListener("click", function() {
      var editorWrap = document.getElementById("parecer-editor-final-wrap");
      if (editorWrap && !editorWrap.classList.contains("hidden")) {
        pjToast("Salve ou cancele a edição do parecer antes de refazer a auditoria.");
        return;
      }
      btnRefazer.disabled = true;
      api(urls.auditoriaRefazer, { method: "POST", body: JSON.stringify({}) })
        .then(function(r) {
          return loadFinalizado(true).then(function() {
            if (r.inconsistencias && r.inconsistencias.length) {
              pjToast("O resultado do parecer não bate com as decisões do julgador: " +
                r.inconsistencias.join("; "));
            } else {
              pjToast("Auditoria refeita: " + r.itens_ok + "/" + r.total_itens + " itens conformes.", "ok");
            }
          });
        })
        .catch(function(e) { pjToast(e && e.message ? e.message : "Erro de conexão."); })
        .then(function() { btnRefazer.disabled = false; });
    });
  }

  // ── Init: carregar dados do passo atual ─────────────────────────────────

  // Falha registrada numa tentativa anterior: mostra ao abrir a tela. Nas fases
  // em andamento ("extraindo", "gerando") quem trata é o polling mais abaixo.
  if (urls.fase && currentFase !== "documentos_extraindo" && currentFase !== "parecer_gerando") {
    api(urls.fase).then(function(d) { if (d && d.erro) mostrarFalha(d.erro, d.erro_etapa === "extrair_documentos_task" && d.passo === 2); }).catch(function() {});
  }

  if (currentPasso === 2) loadDadosExtraidos();
  if (currentPasso === 3) loadAdmissibilidade();
  if (currentPasso === 4) loadTeses();
  if (currentPasso === 5 && currentFase !== "parecer_gerando") loadParecer();
  if (currentPasso === 6) loadFinalizado();
  document.documentElement.classList.toggle("wz-scroll", currentPasso === 6);

  // ── Salvar em Pasta (passo 6) ────────────────────────────────────────────
  var btnSalvarPasta = document.getElementById("btn-salvar-pasta");
  var dropdownMeses = document.getElementById("dropdown-meses");

  if (btnSalvarPasta && dropdownMeses) {
    btnSalvarPasta.addEventListener("click", function(e) {
      e.stopPropagation();
      dropdownMeses.classList.toggle("hidden");
    });

    document.addEventListener("click", function(e) {
      if (!dropdownMeses.contains(e.target) && e.target !== btnSalvarPasta) {
        dropdownMeses.classList.add("hidden");
      }
    });

    dropdownMeses.querySelectorAll(".mes-option").forEach(function(btn) {
      btn.addEventListener("click", function() {
        var pastaNome = this.getAttribute("data-pasta-nome");
        dropdownMeses.classList.add("hidden");

        // Buscar pasta ID pelo nome e mover processo
        api(urls.pastasListar)
          .then(function(data) {
            var pasta = data.pastas.find(function(p) { return p.nome === pastaNome; });
            if (!pasta) {
              pjToast("Pasta não encontrada. Recarregue a página.");
              return;
            }
            return api(urls.processoMover, {
              method: "POST",
              body: JSON.stringify({pasta_id: pasta.id})
            });
          })
          .then(function(data) {
            if (data && data.ok) {
              var mes = pastaNome.split(" - ")[1] || pastaNome;
              // Recarrega o passo 6 com a barra de pastas no topo (já com o
              // processo no lugar) e o estado de conclusão "salvo em [mês]".
              window.location.href = location.pathname + "?salvo=" + encodeURIComponent(mes);
            }
          });
      });
    });
  }

  // Recarregou após salvar (?salvo=mês): mostra o estado de conclusão no rodapé
  // (a barra de pastas no topo já vem renderizada pelo servidor).
  if (root.dataset.salvoMes) {
    var _mesSalvo = root.dataset.salvoMes;
    var _mesEl = document.getElementById("pos-salvar-mes");
    var _acoesEl = document.getElementById("acoes-padrao");
    var _posEl = document.getElementById("pos-salvar");
    if (_mesEl) _mesEl.textContent = _mesSalvo;
    if (_acoesEl && _posEl) { _acoesEl.classList.add("hidden"); _posEl.classList.remove("hidden"); }
  }

  // Se está em estado de "extraindo" ou "gerando", fazer polling
  if (currentFase === "documentos_extraindo") {
    var modal = document.getElementById("modal-documentos");
    if (modal) modal.classList.add("hidden");
    showLoading("doc-loading");
    // Anima a barra também aqui (ex.: ao chegar da home já extraindo), senão
    // ela ficaria parada no estado inicial até a tela trocar.
    var prog = startDocProgress();
    pollFaseChange(1, function() { prog.stop(); transitionReload(); });
  }
  if (currentFase === "parecer_gerando") {
    showStep(5);
    showLoading("parecer-loading");
    startLoadingMessages("parecer-loading", "#parecer-loading-msg", [
      "Gerando parecer...",
      "Lendo o recurso e as teses acolhidas...",
      "Pesquisando a fundamentação aplicável...",
      "Estruturando o relatório do caso...",
      "Redigindo a fundamentação e o voto...",
    ], 4000);
    pollFaseChange(5, function() { transitionReload(); });
  }

})();
