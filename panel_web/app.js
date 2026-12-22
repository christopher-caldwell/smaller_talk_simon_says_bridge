"use strict";
// Every value from Simon, the task or the workspace is untrusted text: only textContent is used.
(function () {
  var secret = document.querySelector('meta[name="panel-secret"]').content;
  var $ = function (id) { return document.getElementById(id); };
  var st = { info: null, tab: "start", flow: null, attempt: null, busy: false, runs: [], launch: null,
             pin: null, detail: null, sig: "", loadingRuns: false, loadingDetail: null, seq: { detail: 0 }, shownRev: null };
  var store = window.sessionStorage;

  function api(path, body) {
    var opts = { cache: "no-store", credentials: "omit", referrerPolicy: "no-referrer", headers: { "X-Panel-Secret": secret } };
    if (body !== undefined) { opts.method = "POST"; opts.body = JSON.stringify(body); opts.headers["Content-Type"] = "application/json"; }
    return fetch(path, opts).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) {
        if (!r.ok) { var e = new Error(d.error || "Request failed (" + r.status + ")."); e.status = r.status; throw e; }
        return d;
      });
    }, function () { var e = new Error("The panel is not reachable (it may have been closed)."); e.network = true; throw e; });
  }
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; }
  function say(id, text, kind) { var e = $(id); e.textContent = text || ""; e.className = "status" + (kind ? " " + kind : ""); }
  function save() {
    try {
      store.setItem("simon.scenario", $("scenario").value);
      store.setItem("simon.task", $("task").value);
      store.setItem("simon.flow", st.flow || "");
      if (st.attempt) store.setItem("simon.attempt", JSON.stringify(st.attempt)); else store.removeItem("simon.attempt");
    } catch (e) { /* storage is optional */ }
  }
  var LABEL = { awaiting_clarification: "needs answer", awaiting_approval: "needs approval", complete: "complete", stopped: "stopped",
                ready: "ready to resume", initializing: "initializing", preparing: "preparing", running: "recorded running", failed: "launch failed", starting: "starting",
                uncertain: "launch uncertain", unreadable: "unreadable" };
  function phaseOf(r) { return r.phase === "run" ? r.status : r.phase; }
  function badge(node, key) {
    key = key || "unknown";
    node.textContent = LABEL[key] || key || "unknown";
    var cls = key.indexOf("awaiting") === 0 ? "awaiting" : key;
    node.className = "badge b-" + cls.replace(/[^a-z]/g, "");
  }

  // ---- start ----
  function title(s) {
    return s.replace(/[-_]+/g, " ").replace(/^./, function (c) { return c.toUpperCase(); });
  }
  function preview(steps) {
    const node = $("preview");
    node.replaceChildren();
    steps.forEach((step, i) => {
      const li = el("li"), cell = el("div", "node"), caption = el("span", "caption");
      caption.append(el("strong", "", title(step.label)));
      if (step.role) caption.append(el("small", "", title(step.role)));
      cell.append(el("span", "dot", String(i + 1)), caption);
      li.append(cell);
      node.append(li);
    });
    layoutPath(node);
  }

  const fan = createFanout({$, el, title, api, st});
  const map = createRunMap({$, el, title, inspect(id) {
    st.pin = id || null;
    $("scroll").scrollTop = 0;
    $("step-hint").textContent = "";
    renderDetail();
  }});

  $("attach").onclick = async function () {
    const launch = st.launch, index = Number(this.dataset.index), rev = st.detail.path_rev;
    const label = title(st.detail.steps[index].label);
    this.disabled = true;
    try {
      await api("/api/step", {launch, index, rev, focus:st.info.focus});
      if (launch === st.launch) $("step-hint").textContent = label + " attached to your chat draft.";
    } catch (e) {
      if (launch === st.launch) $("step-hint").textContent = e.message;
    } finally { this.disabled = false; }
  };

  function renderStart() {
    var info = st.info, a = st.attempt;
    var flow = info.workflows.find(function (w) { return w.key === st.flow; });
    $("flows").disabled = $("destination").disabled = !!a || st.busy;
    const example = !!flow?.example;
    $("start-title").textContent = example ? "Try Simon Says" : "Start a run";
    $("workflow-picker").hidden = example && info.workflows.length === 1;
    $("welcome").hidden = $("example-help").hidden = !example;
    $("run-options").hidden = example;
    $("start").textContent = example ? "Run example" : "Start run →";
    $("workflow-source").hidden = !info.automatic || example;
    if (info.automatic && flow && !example) {
      const location = flow.project_rel === "." ? info.workspace : flow.project_rel;
      $("workflow-source").textContent = "Only start this workflow if you trust the programs in “" + location + "”.";
    }
    const lab = flow?.name === "magic-lab" && flow.key === "magic-lab";
    $("lab").hidden = !lab;
    $("scenario").disabled = !!a || st.busy;
    $("task").placeholder = lab ? "Cultivate or Kodama’s Reach?" : flow?.name === "checkout-lab" ? "Duplicate orders on retry" : "Paste a ticket or describe the task…";
    $("purpose").textContent = flow ? flow.purpose : "";
    preview(flow ? flow.steps : []);
    $("branch-preview").hidden = !flow || !flow.steps.length || flow.steps.at(-1).gate === "complete";
    $("dest").textContent = $("destination").value === "new"
      ? "Simon will open a separate chat for updates and questions."
      : "Simon will post updates and questions in the selected chat.";
    $("task").readOnly = st.busy || !!a;
    const bad = renderFan(flow);
    $("start").disabled = st.busy || !!a || !flow || !!bad || (!example && !lab && flow?.name !== "checkout-lab" && !$("task").value.trim());
    $("attempt").hidden = !a;
    if (a) {
      $("attempt-text").textContent = a.state === "failed"
        ? "This launch failed and was recorded. Nothing is retried automatically. Fix the cause, then start again with a new ID."
        : "The result of this launch is unknown. It may be starting. Nothing is retried automatically; check the same request, or look in Runs.";
      $("retry").hidden = a.state === "failed"; $("retry").disabled = st.busy;
      $("fresh").textContent = a.state === "failed" ? "Start again with a new ID…" : "Use a new ID…";
      $("fresh-confirm").hidden = true;
    }
    var n = new TextEncoder().encode($("task").value).length;
    $("bytes").textContent = n > info.max_task * 0.9 ? n + " / " + info.max_task + " bytes" : "";
  }
  // Worker count and peer switch: chosen here, validated against the project's own limit, then frozen with the launch.
  function fanChoice(flow) {
    const fo = flow && flow.fanout;
    if (!fo || fo.error || !fo.max_workers) return null;
    const a = st.attempt && st.attempt.flow === flow.key ? st.attempt.fanout : null;
    if (a) return a;
    const n = Number($("workers").value);
    return Number.isInteger(n) && n >= 1 && n <= fo.max_workers ? {workers: n, peers: $("peers").checked} : null;
  }
  function renderFan(flow) {
    const fo = flow && flow.fanout, box = $("fan");
    box.hidden = !fo;
    if (!fo) return "";
    const locked = st.busy || !!st.attempt;
    $("workers").disabled = $("peers").disabled = locked || !!fo.error;
    if (fo.error) { $("fan-note").textContent = fo.error; $("workers-max").textContent = ""; return fo.error; }
    $("workers").max = fo.max_workers;
    $("workers-max").textContent = "(1 to " + fo.max_workers + ")";
    if (st.fanFlow !== flow.key) {
      st.fanFlow = flow.key;
      let saved = null;
      try { saved = JSON.parse(store.getItem("simon.fan." + flow.key) || "null"); } catch (e) { saved = null; }
      const d = saved && Number.isInteger(saved.workers) && saved.workers >= 1 && saved.workers <= fo.max_workers ? saved : fo.defaults;
      $("workers").value = d.workers; $("peers").checked = !!d.peers;
    }
    if (st.attempt && st.attempt.flow === flow.key && st.attempt.fanout) {
      $("workers").value = st.attempt.fanout.workers; $("peers").checked = st.attempt.fanout.peers;
    }
    const c = fanChoice(flow);
    $("fan-note").textContent = c ? "A coordinator divides the task among exactly " + c.workers + " worker" + (c.workers === 1 ? "" : "s") +
      " (the coordinator is extra). " + (c.peers ? "Workers may ask each other questions." : "Workers may ask only the coordinator.") +
      " These choices are saved with the launch." : "Enter a whole number from 1 to " + fo.max_workers + ".";
    return c ? "" : "invalid";
  }
  function saveFan() {
    const flow = st.info.workflows.find(w => w.key === st.flow), c = fanChoice(flow);
    try { if (c && !st.attempt) store.setItem("simon.fan." + st.flow, JSON.stringify(c)); } catch (e) { /* optional */ }
  }
  function startResult(r) {
    var a = st.attempt;
    if (r.result === "started") {
      st.attempt = null; $("task").value = ""; $("destination").selectedIndex = 0; save();
      say("start-status", ""); loadRuns();
      openRun(r.launch); return;
    }
    var text = (r.error || "Not started.") + (r.recovery ? "\n" + r.recovery : "");
    if (r.result === "invalid") { st.attempt = null; }
    else if (a) { a.state = r.result === "failed" ? "failed" : "uncertain"; }
    save(); say("start-status", text, "error"); renderStart(); loadRuns();
  }
  async function startRun() {
    if (st.busy) return;
    const retry = st.attempt;
    const flow = retry ? retry.flow : st.flow;
    const flowInfo = st.info.workflows.find(w => w.key === flow);
    const task = retry ? retry.task : flowInfo?.example ? "Simon Says · Three workers" : $("lab").hidden ? ($("task").value || (flow === "checkout-lab" ? $("task").placeholder : "")) :
      $("scenario").value + "\n" + ($("task").value.trim() || $("task").placeholder);
    if (!flow) return say("start-status", "Choose a workflow.", "error");
    if (!task.trim()) return say("start-status", "Write the task first.", "error");
    const fanout = retry ? retry.fanout : flowInfo && flowInfo.fanout ? fanChoice(flowInfo) : null;
    if (flowInfo && flowInfo.fanout && !fanout) return say("start-status", "Choose a valid worker count.", "error");
    if (new TextEncoder().encode(task).length > st.info.max_task) return say("start-status", "The task is too long.", "error");
    st.busy = true;
    renderStart();
    say("start-status", retry ? "Checking the same request…" : "Starting…");
    try {
      if (!retry) {
        // Capture the destination before yielding. Retries use this same request.
        const chat = flowInfo?.example && st.info.can_route ? "new" : $("destination").value || null, focus = st.info.focus;
        const {id} = await api("/api/attempt", {});
        st.attempt = {id, flow, task, chat, focus, fanout, state: "pending"};
        save();
      }
      const {id, chat, focus} = st.attempt;
      const body = {attempt: id, workflow: flow, task, chat, focus};
      if (st.attempt.fanout) body.fanout = st.attempt.fanout;
      startResult(await api("/api/start", body));
    } catch (e) {
      if (!retry && st.attempt) {
        if (e.network || e.status >= 500) st.attempt.state = "uncertain";
        else st.attempt = null;
        save();
      }
      say("start-status", e.message, "error");
    } finally {
      st.busy = false;
      renderStart();
    }
  }

  // ---- runs ----
  function group(r) {
    const phase = phaseOf(r);
    if (r.pending || ["ready", "failed", "stopped", "uncertain", "unreadable"].includes(phase)) return "Needs attention";
    return phase === "complete" ? "Completed" : "In progress";
  }
  function runLabel(r) {
    const time = new Date(r.created * 1000).toLocaleString([], {month:"short", day:"numeric", hour:"numeric", minute:"2-digit"});
    return title(r.workflow) + (r.scenario ? " · " + title(r.scenario) : "") +
      (r.fanout ? " · " + r.fanout.workers + " worker" + (r.fanout.workers === 1 ? "" : "s") + (r.fanout.peers ? "" : ", no peer chat") : "") + " · " + time + " · #" + r.launch.replace(/^view-/, "").slice(0, 8);
  }
  function renderRuns() {
    var ul = $("runs"); ul.textContent = "";
    let heading;
    st.runs.forEach(function (r) {
      if (heading !== group(r)) {
        heading = group(r);
        const section = el("li", "group");
        section.appendChild(el("h3", "", heading));
        ul.appendChild(section);
      }
      var li = el("li"), b = el("button", "run"); b.type = "button";
      var top = el("span", "run-title"); top.appendChild(el("strong", "", r.title || r.workflow));
      var bd = el("span", "badge"); badge(bd, phaseOf(r)); top.appendChild(bd); b.appendChild(top);
      const stage = r.pending === "approval" ? "Approval" : r.gate === "reviewer" ? "Review" : r.stage;
      b.appendChild(el("span", "sub", (r.pending === "worker" ? "A worker needs you · " : "") +
        (stage && r.status !== "complete" ? title(stage) + " / " : "") + runLabel(r)));
      b.addEventListener("click", function () { openRun(r.launch); });
      li.appendChild(b); ul.appendChild(li);
    });
    $("count").textContent = st.runs.length ? "(" + st.runs.length + ")" : "";
  }
  function loadRuns() {
    if (st.loadingRuns) return;
    st.loadingRuns = true;
    return api("/api/runs").then(function (d) {
      const order = ["Needs attention", "In progress", "Completed"];
      const rows = d.runs.sort((a,b) => order.indexOf(group(a)) - order.indexOf(group(b)));
      if (JSON.stringify(st.runs) !== JSON.stringify(rows)) {
        st.runs = rows;
        renderRuns();
      }
      $("runs-note").textContent = d.runs.length ? "" : "No launches for this workspace yet.";
      if (d.skipped) $("runs-note").textContent += " " + d.skipped + " unrelated or malformed record(s) skipped.";
      say("runs-status", "");
    }, function (e) { say("runs-status", e.message, "error"); })
      .finally(function () { st.loadingRuns = false; });
  }

  // ---- detail ----
  function openRun(launch) {
    if (st.launch !== launch) {
      bindReview(null, null); $("location").open = $("evidence").open = false;
      $("tracker").hidden = $("evidence").hidden = true;
      st.launch = launch; map.reset(); st.pin = null; st.detail = null; st.sig = ""; st.shownRev = null;
      // Never leave the previous run's decision or retry control live during a fetch.
      $("d-title").textContent = "Loading run…";
      $("d-sub").textContent = launch.slice(0, 8);
      $("phase").textContent = $("position").textContent = $("step-hint").textContent = "";
      $("timeline").hidden = $("attachment").hidden = $("selection").hidden = $("dock").hidden = true;
      $("scroll").scrollTop = 0;
      $("actions").textContent = "";
      ["launch-box", "result", "decision", "trunc", "action", "review", "location", "fanout"].forEach(function (id) { $(id).hidden = true; });
      say("detail-status", "");
    }
    showTab("detail"); window.scrollTo(0,0); loadDetail();
  }
  function appliedText(a) {
    if (!a) return "Not applied (no controller step recorded)";
    var t = a.transition;
    return (t ? t.from + " → " + t.to + (t.route ? " via " + t.route : "") : "no stage change") +
      "; run then " + a.status + " at " + a.stage + "/" + a.gate + " (" + a.via + ")";
  }
  function selected(d) {
    var list = d.actions || [];
    if (st.pin) return list.filter(function (a) { return a.id === st.pin; })[0] || null;
    return list.length ? list[list.length - 1] : null;
  }
  function renderDetail() {
    var d = st.detail; if (!d) return;
    var l = d.launch;
    $("d-title").textContent = l.title || l.workflow;
    $("d-sub").textContent = runLabel(l);
    var steps = d.steps || [], current = steps.findIndex(function (s) { return s.state === "current"; });
    $("evidence").hidden = !d.run;
    $("position").textContent = current < 0 ? "Run status" : "Step " + (current + 1) +
      (steps.at(-1).gate === "complete" && !d.truncated ? " of " + steps.length : "");
    $("directory").textContent = d.run_dir;
    $("location").hidden = !d.run;
    bindReview(l.launch, d.decision && d.decision.review);
    badge($("phase"), phaseOf(l));
    var dec = d.decision;
    $("open-chat").hidden = true;
    $("draft").hidden = !!d.readonly;
    $("decision").hidden = !dec;
    if (dec) {
      var ask = dec.kind === "clarification";
      $("dec-head").textContent = ask ? title(dec.role) + " needs your input" :
        {approval: "Changes awaiting approval", stopped: "Run stopped", ready: "Ready to resume"}[dec.kind] || "Next step";
      $("dec-text").textContent = dec.review ? "" : dec.text;
      $("open-chat").hidden = d.readonly || !ask || !st.info.can_route;
      $("dec-hint").textContent = ask ? (st.info.can_route ? "" : "Reply in " + (st.info.inbox || "the configured chat") + ".")
        : dec.review ? "" : dec.hint;
    }
    map.render(d, phaseOf(l));
    fan.render(d);
    var lb = $("launch-box"); lb.hidden = l.phase === "run";
    if (l.phase !== "run") {
      $("launch-text").textContent = (l.phase === "failed" ? (l.error || "Launch failed.") + (d.log_tail ? "\n\nLast launch log lines:\n" + d.log_tail : "") +
        "\nStart again with a new ID from New run; this ID cannot be reused."
        : "The launch is " + LABEL[l.phase] + ". The run has no readable state yet. Check the same request, then inspect the launch directory if it stays uncertain.");
      $("check").hidden = l.phase === "failed";
    }
    var acts = d.actions || [], sel = selected(d), ol = $("actions");
    const last = acts.at(-1);
    var rep = d.report;
    $("result-note").textContent = "";
    $("result").hidden = !rep && (l.status !== "complete" || !last?.report);
    if (rep) {
      // Text read from an accepted Git checkpoint. A sibling branch's failure never hides it.
      $("result-head").textContent = "Research report";
      $("result-text").textContent = rep.text + (rep.truncated ? "\n[truncated]" : "");
      $("result-note").textContent = "Accepted checkpoint " + rep.commit.slice(0, 10) + " (" + rep.source + ")" +
        (rep.publication === "differs" ? " · the published copy differs; trust this checkpoint" : "") +
        rep.others.map(function (o) {
          var why = (o.reason || "").split(";")[0].slice(0, 100);
          // A branch can finish yet record a failed repair: say failed, not finished.
          return " · " + title(o.name) + " " + (o.status === "complete" ? (why || "finished") : o.status + (why ? " (" + why + ")" : ""));
        }).join("");
    } else if (!$("result").hidden) {
      $("result-head").textContent = (l.status === "complete" ? "Final report" : "Latest report") + " · " + title(last.role);
      $("result-text").textContent = last.report;
    }
    ol.textContent = "";
    acts.forEach(function (a, i) {
      var li = el("li"), b = el("button", "step" + (i === acts.length - 1 ? " latest" : "")); b.type = "button";
      if (sel && sel.id === a.id) b.setAttribute("aria-current", "true");

      b.appendChild(el("span", "main", title(a.role) + " · " + title(a.stage)));
      var t = a.failed ? "failed" : a.current ? "running" : (a.outcome || a.disposition);
      if (a.applied && a.applied.transition) t += " → " + a.applied.transition.to;
      b.appendChild(el("span", "tag", t === "clarify" ? "Asked a question" : title(t)));
      b.addEventListener("click", function () { st.pin = a.id; st.sig = ""; renderDetail(); });
      li.appendChild(b); ol.appendChild(li);
    });
    $("trunc").hidden = !d.truncated;
    $("trunc").textContent = "Showing the most recent " + acts.length + " of " + d.actions_total + " actions.";
    $("follow").hidden = !st.pin;
    $("follow").setAttribute("aria-pressed", String(!st.pin));
    var card = $("action");
    card.hidden = !(sel || st.pin);
    if (!sel || st.shownRev !== sel.rev) $("draft-status").textContent = "";
    st.shownRev = sel ? sel.rev : null;
    if (!sel) { if (st.pin) { $("a-head").textContent = "Pinned action " + st.pin + " is not in the recent trace."; $("a-dl").textContent = ""; $("a-report").hidden = true; $("draft").disabled = true; } return; }
    $("a-head").textContent = title(sel.role) + " report";
    var rows = [["Action", sel.id], ["Stage / gate", sel.stage + " / " + sel.gate + (sel.attempt ? " · attempt " + sel.attempt : "")],
      ["Disposition", sel.disposition], ["Recorded outcome", (sel.outcome || "none") + (sel.route ? " (route " + sel.route + ")" : "")],
      ["Applied", appliedText(sel.applied)]];
    if (sel.candidate || sel.inspected) rows.push(["Commits", "candidate " + (sel.candidate || "-") + " · inspected " + (sel.inspected || "-")]);
    if (sel.failed) rows.push(["Failure", sel.failure || "recorded"]);
    var dl = $("a-dl"); dl.textContent = "";
    rows.forEach(function (r) { dl.appendChild(el("dt", "", r[0])); dl.appendChild(el("dd", "", r[1])); });
    $("a-report").hidden = !sel.report; $("a-report").textContent = sel.report;
    $("draft").disabled = false;
  }
  // Keep a review attached to the exact visit, even when the panel polls or changes runs.
  var review = null;
  function bindReview(launch, id, deferred) {
    if (id && review && review.id === id && review.launch === launch) return;
    review = id ? {launch: launch, id: id} : null;
    $("review").hidden = !review;
    $("changes").hidden = true;
    $("patch").textContent = "";
    $("inspect").hidden = false;
    $("inspect").disabled = false;
    $("approve").disabled = false;
    $("raw").open = false;
    say("review-status", "");
    if (review && !deferred) $("inspect").click();
  }
  function renderFiles(patch) {
    var files = $("files");
    files.replaceChildren();
    if (!patch) { files.textContent = "No file changes."; return; }
    patch.replace(/\n$/, "").split(/^(?=diff --git )/m).forEach(function (part) {
      var lines = part.split("\n"), start = lines.findIndex(line => line.startsWith("@@ "));
      var header = lines.slice(0, start < 0 ? lines.length : start);
      var path = header.find(line => line.startsWith("+++ b/")) || header.find(line => line.startsWith("--- a/"));
      var file = el("section", "file");
      var mode = header.filter(line => /^(new|deleted|old) /.test(line)).join(" · ");
      if (path) file.appendChild(el("strong", "", path.slice(6).trimEnd()));
      if (start < 0 || !path) {
        file.appendChild(el("pre", "pre mono", part));
      } else {
        if (mode) file.appendChild(el("span", "small dim", /^new file mode 100644$/.test(mode) ? "Added" : mode));
        var code = el("pre", "mono");
        lines.slice(start).forEach(function (line) {
          if (line.startsWith("@@ ") && mode === "new file mode 100644") return;
          code.appendChild(el("span", line[0] === "+" ? "ins" : line[0] === "-" ? "del" : line[0] === "@" ? "dim" : "", line + "\n"));
        });
        file.appendChild(code);
      }
      files.appendChild(file);
    });
  }
  $("explain").onclick = function () {
    var current = review;
    if (!current || !current.commit) return;
    $("explain").disabled = true;
    api("/api/explain", Object.assign({focus:st.info.focus}, current)).then(function (r) {
      if (review === current) say("review-status", (r.excerpt ? "Diff excerpt only. " : "") + "Check your assistant draft before sending. Approval is still pending.");
    }, function (e) {
      if (review === current) say("review-status", e.message, "error");
    }).finally(function () { $("explain").disabled = false; });
  };
  $("inspect").onclick = function () {
    var current = review;
    $("inspect").disabled = true;
    say("review-status", "Loading checkpoint…");
    api("/api/review", current).then(function (r) {
      if (review !== current) return;
      current.patch_id = r.patch_id; current.commit = r.commit; current.digest = r.digest; current.base = r.base;
      $("range").textContent = r.reviewer + " · " + r.base.slice(0,10) + " → " + r.commit.slice(0,10) + (r.route ? " · " + r.route : "");
      $("patch").textContent = r.patch || "No file changes in this checkpoint.";
      $("changes").hidden = false; $("inspect").hidden = true;
      renderFiles(r.patch);
      $("consequence").textContent = r.effect;
      say("review-status", "");
    }, function (e) {
      if (review === current) { $("inspect").disabled = false; say("review-status", e.message, "error"); }
    });
  };
  $("defer").onclick = function () {
    var prev = review; review = null; bindReview(prev.launch, prev.id, true);
  };
  $("approve").onclick = function () {
    var current = review;
    if (!current || !current.commit) return;
    $("approve").disabled = true; $("changes").hidden = true;
    say("review-status", "Submitting…");
    api("/api/approve", current).then(function () {
      if (review === current) { say("review-status", "Submitted. Checking run…"); loadDetail(); }
    }, function (e) {
      if (review === current) { $("defer").click(); say("review-status", e.message + " Check the run before retrying.", "error"); loadDetail(); }
    });
  };
  function loadDetail() {
    var launch = st.launch; if (!launch) return Promise.resolve();
    if (st.loadingDetail === launch) return;
    st.loadingDetail = launch;
    var n = ++st.seq.detail;
    return api("/api/run?launch=" + encodeURIComponent(launch)).then(function (d) {
      if (n !== st.seq.detail || launch !== st.launch) return;
      var sig = JSON.stringify(d);
      st.detail = d; say("detail-status", "");
      if (sig !== st.sig) { st.sig = sig; renderDetail(); }
    }, function (e) { if (n === st.seq.detail && launch === st.launch) say("detail-status", e.message + (st.detail ? " Showing the last read." : ""), "error"); })
      .finally(function () { if (n === st.seq.detail) st.loadingDetail = null; });
  }
  function addDraft() {
    var sel = st.detail && selected(st.detail); if (!sel || !st.shownRev) return;
    var launch = st.launch, rev = st.shownRev;
    $("draft").disabled = true; $("draft-status").textContent = "Adding…";
    api("/api/draft", { focus: st.info.focus, launch: st.launch, action: sel.id, rev: st.shownRev }).then(function () {
      if (launch === st.launch && rev === st.shownRev) $("draft-status").textContent = "Check your chat draft before sending.";
    }, function (e) { if (launch === st.launch && rev === st.shownRev) $("draft-status").textContent = e.message; })
      .then(function () { $("draft").disabled = false; });
  }
  function checkSame() {
    var launch = st.launch;
    if (!st.detail || st.detail.launch.launch !== launch) return;
    $("check").disabled = true; say("detail-status", "Checking…");
    api("/api/check", { launch: launch }).then(function (r) {
      if (launch !== st.launch) return;
      say("detail-status", r.result === "started" ? "Run initialized." : (r.error || r.result) + (r.recovery ? "\n" + r.recovery : ""), r.result === "started" ? "ok" : "error");
      st.sig = ""; return loadDetail();
    }, function (e) { if (launch === st.launch) say("detail-status", e.message, "error"); }).then(function () { $("check").disabled = false; });
  }

  // ---- shell ----
  function showTab(name) {
    if (name !== "detail") map.stop();
    st.tab = name;
    $("start-view").hidden = name !== "start"; $("runs-view").hidden = name !== "runs"; $("detail-view").hidden = name !== "detail";
    $("list-title").hidden = name !== "runs";
    $("tab-start").hidden = name === "start";
    $("tab-runs").hidden = name === "runs";
    if (name === "runs" && !st.loadingRuns) loadRuns();
    if (name === "detail") {
      $("d-title").focus({preventScroll:true});
      if (st.detail) renderDetail();
    }
  }
  function destinations(info) {
    $("destination").replaceChildren();
    if (info.can_route) {
      $("destination").add(new Option("New chat", "new"));
      if (info.saved) $("destination").add(new Option("This chat" + (info.current_title ? " · " + info.current_title : ""), "current"));
    } else $("destination").add(new Option(info.inbox || "Configured chat", ""));
  }
  function init(info) {
    st.info = info;
    info.workflows.forEach(function (w) { $("flows").add(new Option(title(w.label || w.key), w.key)); });
    destinations(info);
    if (info.focus != null) setInterval(function () {
      if (document.hidden) return;
      api("/api/focus").then(function (update) {
        if (update.focus <= info.focus) return;
        Object.assign(info, update);
        destinations(info);
        renderStart();
      }).catch(function () { /* The next command checks the generation too. */ });
    }, 1000);
    try {
      $("scenario").value = store.getItem("simon.scenario") || "rerun";
      $("task").value = store.getItem("simon.task") || "";
      var f = store.getItem("simon.flow"), a = JSON.parse(store.getItem("simon.attempt") || "null");
      if (a && a.id && a.flow && typeof a.task === "string") { st.attempt = a; $("task").value = a.flow === "magic-lab" ? a.task.slice(a.task.indexOf("\n")+1) : a.task; f = a.flow; }
      if (f && info.workflows.some(function (w) { return w.key === f; })) st.flow = f;
    } catch (e) { st.attempt = null; }
    st.flow = st.flow || $("flows").value;
    $("flows").value = st.flow;
    if (st.attempt && st.attempt.chat) $("destination").value = st.attempt.chat;
    renderStart();
    loadRuns().then(function () {
      if ((info.can_route && !info.saved) || st.tab !== "start" || st.busy || st.attempt || $("task").value || st.navigated) return;
      var explicit = st.runs.find(function (r) { return r.launch === info.selected_thread; });
      if (explicit) return openRun(explicit.launch);
      var related = st.runs.filter(function (r) { return (info.threads || []).includes(r.launch); });
      var live = st.runs.filter(function (r) { return r.pending || ["running","starting","initializing"].includes(phaseOf(r)); });
      if (related.length) openRun((related.find(function (r) { return r.pending; }) || related[0]).launch);
      else if (live.length === 1) openRun(live[0].launch);
      else if (st.runs.length) showTab("runs");
    });
  }
  $("start-view").addEventListener("focusin", function () { st.navigated = true; });
  $("flows").onchange = function () { st.flow = this.value; save(); renderStart(); };
  $("scenario").onchange = save;
  $("workers").addEventListener("input", function () { saveFan(); renderStart(); });
  $("peers").addEventListener("change", function () { saveFan(); renderStart(); });
  $("destination").onchange = renderStart;

  $("open-chat").onclick = function () {
    var launch = st.launch;
    api("/api/chat", {focus: st.info.focus, launch: launch, request: st.detail.decision.request}).catch(function (e) {
      if (launch === st.launch) say("detail-status", e.message, "error");
    });
  };
  $("tab-start").addEventListener("click", function () { st.navigated = true; showTab("start"); });
  $("tab-runs").addEventListener("click", function () { showTab("runs"); });
  $("task").addEventListener("input", function () { save(); renderStart(); });
  $("start").addEventListener("click", startRun);
  $("retry").addEventListener("click", startRun);
  $("fresh").addEventListener("click", function () { $("fresh-confirm").hidden = false; });
  $("fresh-yes").addEventListener("click", function () {
    st.attempt = null; save(); renderStart(); say("start-status", "A new ID will be used. Press Start run to launch again.");
  });
  $("follow").addEventListener("click", function () { st.pin = null; st.sig = ""; renderDetail(); });
  $("draft").addEventListener("click", addDraft);
  $("check").addEventListener("click", checkSame);
  let tick = 0;
  setInterval(function () {
    if (document.hidden) return;
    const lab = ["magic-lab","checkout-lab"].includes(st.detail?.launch.workflow) && st.detail?.run?.status === "running";
    if (++tick % 4 && !(lab && st.tab === "detail")) return;
    if (st.tab === "detail") loadDetail(); else if (st.tab === "runs") loadRuns();
  }, 750);
  function layoutPath(node) {
    node.classList.toggle("vertical", innerWidth < 480 || node.children.length * 92 > innerWidth - 64);
  }
  window.addEventListener("resize", function () {
    layoutPath($("preview"));
  });
  showTab("start");
  api("/api/state").then(init, function (e) { say("start-status", e.message, "error"); });
})();
