"use strict";
// Fan-out view. Workers, plans and messages are untrusted text: only textContent is used.
// This view starts nothing; recovery steps are shown as text and run in Simon.
function createFanout({ $, el, title, api, st }) {
  const STATE = {
    waiting: ["waiting to start", ""], working: ["working", "b-running"], complete: ["complete", "b-complete"],
    needs_answer: ["needs answer", "b-awaiting"], needs_approval: ["needs approval", "b-awaiting"],
    stopped: ["stopped", "b-stopped"], ready: ["ready to resume", "b-ready"], unreadable: ["unreadable", "b-unreadable"]
  };
  const PHASE = {
    planning: "planning", starting: "starting workers", working: "working", collecting: "all workers complete",
    collected: "results gathered", needs_attention: "needs attention"
  };
  function badge(label, cls) { const b = el("span", "badge " + (cls || ""), label); return b; }
  function line(parent, label, value) {
    if (!value) return;
    parent.append(el("dt", "", label), el("dd", "", value));
  }
  function worker(group, m, list) {
    const li = el("li", "fan-worker"), head = el("div", "row");
    const [label, cls] = STATE[m.state] || [m.state, ""];
    head.append(el("strong", "", m.id), badge(label, cls));
    li.append(head, el("p", "small", m.purpose));
    if (m.owns.length) li.append(el("p", "small dim", "Owns: " + m.owns.join(", ")));
    if (m.result) li.append(el("p", "small dim", "Expected: " + m.result));
    const c = m.child;
    if (c && c.status === "unreadable") li.append(el("p", "small warn", "Worker run not readable: " + (c.reason || "")));
    else if (c) {
      li.append(el("p", "small dim", title(c.stage || "") + " / " + c.gate + (c.stop_reason ? " · " + c.stop_reason : "")));
      const p = c.pending;
      if (p) {
        const box = el("div", "fan-ask");
        box.append(el("b", "", p.kind === "clarification" ? title(p.role || "worker") + " asks" : "Approval needed"));
        box.append(el("p", "pre", p.text));
        if (p.kind === "clarification" && st.info.can_route) {
          const b = el("button", "btn primary", "Reply in chat →"); b.type = "button";
          b.onclick = function () {
            const launch = st.launch;
            api("/api/chat", { focus: st.info.focus, launch, request: p.request }).catch(function (e) {
              if (launch === st.launch) $("detail-status").textContent = e.message;
            });
          };
          box.append(b);
        } else if (p.kind === "clarification") box.append(el("p", "small dim", "Reply in " + (st.info.inbox || "the configured chat") + " or see Recovery steps."));
        li.append(box);
      }
    }
    list.append(li);
  }
  function talk(group) {
    const c = group.communication, box = el("div", "fan-talk");
    if (!group.peers) box.append(el("p", "small dim", "Peer messages are off: workers can reach only the coordinator."));
    if (!c || !c.total) { box.append(el("p", "small dim", c && c.available ? "No messages recorded." : "No communication recorded yet.")); return box; }
    const n = c.counts;
    box.append(el("p", "small", c.total + " message" + (c.total === 1 ? "" : "s") + " · " + n.questions + " question" + (n.questions === 1 ? "" : "s") +
      " (" + n.answered + " answered" + (n.open ? ", " + n.open + " open" : "") + (n.escalated ? ", " + n.escalated + " escalated" : "") +
      (n.abandoned ? ", " + n.abandoned + " abandoned" : "") + ") · coordinator calls " + c.calls + (n.stale ? " · " + n.stale + " stale" : "") +
      (n.unresolved ? " · " + n.unresolved + " unresolved" : "")));
    const d = el("details"); d.append(el("summary", "", "Messages" + (c.truncated ? " (latest " + c.rows.length + ")" : "")));
    const ol = el("ol", "list fan-log");
    c.rows.forEach(function (r) {
      const li = el("li");
      li.append(el("span", "small dim", "#" + r.seq + " " + r.from + " → " + r.to + " · " + r.kind + " · " + r.state +
        (r.escalated ? " · escalated" : "") + (r.on_behalf_of ? " · for " + r.on_behalf_of : "")), el("p", "pre small", r.text));
      ol.append(li);
    });
    d.append(ol); box.append(d);
    return box;
  }
  function render(d) {
    const f = d && d.fanout, root = $("fanout");
    root.hidden = !f;
    if (!f) return;
    const launch = d.launch.fanout;
    $("fan-head").textContent = "Fan-out";
    $("fan-sub").textContent = launch ? "Chosen at launch: " + launch.workers + " worker" + (launch.workers === 1 ? "" : "s") +
      ", peer messages " + (launch.peers ? "on" : "off") + ". Recorded state only; no process is probed." : "Recorded state only; no process is probed.";
    const fail = $("fan-failure");
    fail.hidden = !(f.failure && ["stopped", "ready"].includes(d.run && d.run.status));
    fail.textContent = f.failure ? "Last blocked report (" + f.failure.action + "):\n" + f.failure.text : "";
    const host = $("fan-groups"); host.replaceChildren();
    f.groups.forEach(function (g) {
      const art = el("article", "fan-group"), head = el("div", "row between");
      head.append(el("strong", "", "Group " + g.id), badge(PHASE[g.phase] || g.phase, g.phase === "needs_attention" ? "b-awaiting" : g.phase === "collected" ? "b-complete" : "b-running"));
      art.append(head);
      if (g.note) art.append(el("p", "small dim", g.note));
      if (g.origin) {
        const det = el("details"), dl = el("dl");
        det.append(el("summary", "", "Provenance" + (g.verified ? "" : " · NOT VERIFIED")), dl);
        line(dl, "Run", g.origin.run); line(dl, "Stage / visit", g.origin.stage + " / " + g.origin.visit);
        line(dl, "Parent action", g.origin.action + (g.origin.role ? " · " + g.origin.role : ""));
        line(dl, "Baseline", (g.baseline || "").slice(0, 12)); line(dl, "Plan", g.plan);
        line(dl, "Workers · peers", g.workers + " · " + (g.peers ? "on" : "off"));
        art.append(det);
      }
      if (g.members.length) {
        const ul = el("ul", "list fan-workers");
        g.members.forEach(function (m) { worker(g, m, ul); });
        art.append(ul);
        art.append(talk(g));
      }
      if (g.result) {
        const r = el("p", "small");
        r.textContent = "Combined from accepted results: " + g.result.members.map(function (m) {
          return m.id + " (" + m.commit + ", " + m.changed_total + " file" + (m.changed_total === 1 ? "" : "s") + ")";
        }).join(", ");
        art.append(r);
      }
      host.append(art);
    });
    const rec = $("fan-recovery"), steps = $("fan-steps"); steps.replaceChildren();
    rec.hidden = !f.recovery.length;
    rec.open = f.recovery.length > 0 && ["stopped", "ready"].includes(d.run && d.run.status);
    f.recovery.forEach(function (s) {
      const box = el("div", "fan-step");
      box.append(el("b", "", s.title), el("p", "small", s.text), el("pre", "mono pre", s.commands.join("\n")));
      steps.append(box);
    });
    if (f.recovery.length) steps.append(el("p", "small dim", "The panel never runs these. Check that no process still uses the run before any reset."));
  }
  return { render };
}
