"use strict";

// Local navigation never dispatches a workflow action.
function createRunMap({ $, el, title, inspect }) {
  const canvas = $("canvas"), path = $("path"), split = $("split");
  const layout = split.parentElement, stacked = matchMedia("(max-width: 660px)");
  const icons = {
    agent: "M10 3C11 10 12 11 19 12C12 13 11 14 10 21C9 14 8 13 1 12C8 11 9 10 10 3ZM19 2V8M16 5H22",
    command: "M3 5L10 12L3 19M12 19H21",
    gate: "M12 3V7Q12 11 8 11Q5 11 5 15V21M12 7Q12 11 16 11Q19 11 19 15V21M2 18L5 21L8 18M16 18L19 21L22 18"
  };
  let following = true, zoom = 1, active = -1, selection = null;
  const sizes = {side: 58, stack: 60};

  function icon(kind) {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    const stroke = document.createElementNS(svg.namespaceURI, "path");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    stroke.setAttribute("d", icons[kind] || icons.gate);
    svg.append(stroke);
    return svg;
  }

  function setFollow(value) {
    following = value;
    $("track").setAttribute("aria-pressed", String(value));
    $("track").textContent = value ? "◎ Following" : "◎ Follow";
  }

  function fold(value) {
    layout.classList.toggle("folded", value);
    $("drawer").setAttribute("aria-expanded", String(!value));
    $("drawer").ariaLabel = value ? "Expand inspector" : "Collapse inspector";
  }

  let replay = null, timer, tipTimer, graph, shown, frame, origin;
  function hideTip() {
    clearTimeout(tipTimer);
    $("tip").hidden = true;
  }
  function showTip(e) {
    hideTip();
    const anchor = e.target.closest("[data-tip]");
    if (!anchor) return;
    const rect = anchor.getBoundingClientRect();
    const x = e.clientX || rect.left + rect.width/2, y = e.clientY || rect.top;
    tipTimer = setTimeout(() => {
      const tip = $("tip");
      tip.textContent = anchor.dataset.tip;
      tip.hidden = false;
      tip.style.left = Math.max(6,Math.min(innerWidth-tip.offsetWidth-6,x-tip.offsetWidth/2))+"px";
      tip.style.top = (y > tip.offsetHeight+20 ? y-tip.offsetHeight-12 : y+18)+"px";
    },700);
  }
  path.onpointerover = path.onfocusin = showTip;
  path.onpointerout = path.onfocusout = canvas.onscroll = hideTip;
  path.onkeydown = e => { if (e.key === "Escape") hideTip(); };

  function center(node = graph?.current) {
    if (!node) return;
    const children = graph.cards.filter(c => c.child && c.state === "active");
    const focus = children.length ? children[0] : node;
    const mid = children.length > 1 && canvas.clientWidth >= 590*zoom ?
      (focus.x + children.at(-1).x)/2 : focus.x;
    canvas.scrollTo(origin.x+(mid+graph.cardWidth/2)*zoom-canvas.clientWidth/2,
                    origin.y+(focus.y+graph.cardHeight/2)*zoom-canvas.clientHeight/2);
  }
  function stop() {
    clearInterval(timer);
    timer = null;
    $("play").textContent = "Play";
  }
  function go(index) {
    replay = index < active ? index : null;
    if (replay === null) stop();
    selection = null;
    setFollow(true);
    inspect(null);
  }
  $("prev").onclick = () => { stop(); go(frame-1); };
  $("advance").onclick = () => { stop(); go(frame+1); };
  $("event").onchange = e => { stop(); go(Number(e.target.value)); };
  $("play").onclick = () => {
    if (timer) return stop();
    if (frame === active) go(0);
    $("play").textContent = "Pause";
    timer = setInterval(() => go(frame+1),1800);
  };

  function select(node, index = node.index) {
    stop();
    setFollow(false);
    selection = {key:node.key, id:shown.steps[index]?.actions[0], index};
    fold(false);
    inspect(node.child ? null : shown.steps[index]?.actions.at(-1));
  }

  function render(detail, phase) {
    hideTip();
    shown = detail;
    const steps = detail.steps || [];
    active = steps.findIndex(s => s.state === "current");
    $("timeline").hidden = active < 1;
    $("tracker").hidden = $("selection").hidden = $("dock").hidden = $("attachment").hidden = active < 0;
    if (active < 0) return;
    frame = Math.min(active,replay ?? active);
    const playing = frame !== active;
    graph = workflowGraph(detail, frame, title);
    const events = steps.slice(0,active+1).map((s,i) => {
      const node = graph.ordered[i];
      return new Option((i+1)+" · "+node.name,i);
    });
    $("event").replaceChildren(...events);
    $("event").value = frame;
    $("prev").disabled = frame === 0;
    $("advance").disabled = frame === active;
    if (playing) {
      $("phase").className = "badge b-running";
      $("phase").textContent = "Replay";
      $("position").textContent = "Step "+(frame+1)+" of "+(active+1);
    }
    const picked = graph.cards.find(c => c.key === selection?.key) || graph.current;
    let index = picked.index;
    if (selection?.id) {
      const pinned = picked.visits.find(i => steps[i].actions.includes(selection.id));
      if (pinned !== undefined) index = pinned;
    }
    const current = picked === graph.current && index === frame;
    const live = current && !playing;
    const focused = document.activeElement.closest(".card")?.dataset.key;
    path.replaceChildren();
    drawRoutes(path,graph,el);
    sizeMap();
    for (const node of graph.cards) {
      const button = el("button","card "+node.state);
      button.style.left = node.x+"px";
      button.style.top = node.y+"px";
      button.dataset.key = node.key;
      button.setAttribute("aria-pressed",String(node === picked));
      if (node === graph.current) button.setAttribute("aria-current","step");
      const kind = node.mock ? "Mock agent" : {command:"Code",agent:"Agent",gate:"Workflow"}[node.kind];
      const symbol = el("span","symbol");
      symbol.append(icon(node.isDecision ? "gate" : node.kind));
      symbol.dataset.tip = {command:"Code · Runs a configured command",agent:"Agent · Uses the configured model",gate:"Workflow · Controller step"}[node.kind];
      if (node.mock) symbol.dataset.tip = "Mock agent · Scripted locally, no model calls";
      if (node.isDecision) symbol.dataset.tip = kind+" · Selects a workflow route";
      const marker = el("span","marker",{done:"✓",failed:"!",attention:"!"}[node.state] || "");
      marker.dataset.tip = title(node.status);
      button.setAttribute("aria-label",[node.name,kind,node.status,node.badge,node.note].filter(Boolean).join(", "));
      const heading = el("strong","",node.name);
      heading.dataset.tip = node.name;
      button.append(symbol,heading,marker);
      if (node.badge) button.append(el("span","visit",node.badge));
      const note = el("span","note",node.note);
      note.dataset.tip = node.note;
      button.append(note);
      button.onclick = () => select(node);
      path.append(button);
      if (focused === node.key) button.focus({preventScroll:true});
    }
    const action = picked.child ? picked.action : detail.actions.find(a => a.id === steps[index]?.actions.at(-1));
    const preview = index === undefined && !picked.child;
    const kind = picked.mock ? "Mock agent" : {command:"Code",agent:"Agent",gate:"Workflow"}[picked.kind];
    $("context").textContent = [picked.child || (current ? playing ? "Replay" : "Current" : preview ? picked.status : "Earlier"),
      kind, picked.role && title(picked.role)].filter(Boolean).join(" · ");
    $("step-title").textContent = picked.terminal ? "Stopped at "+graph.ordered[frame].name : picked.name;
    $("visits").replaceChildren();
    if (picked.visits.length > 1) picked.visits.forEach((visit,n) => {
      const button = el("button","btn","Visit "+(n+1));
      button.setAttribute("aria-pressed",String(index === visit));
      button.onclick = () => select(picked,visit);
      $("visits").append(button);
    });
    const inputs = graph.edges.filter(e => e.to === picked).map(e => title(e.from.label || e.from.name) +
      (e.label ? " · "+e.label : ""));
    const previous = graph.ordered[frame-1];
    const incoming = previous?.out.find(e => e.to === picked);
    const replayNote = picked.children ? "The coordinator starts "+picked.children.map(c=>title(c.name)).join(" and ")+" in parallel." :
      incoming?.back ? "Returning from "+previous.name+" for another pass." :
      previous ? "After "+previous.name+(steps[frame-1].route ? " · "+title(steps[frame-1].route) : "")+"." :
      "First recorded step.";
    $("summary").textContent = picked.terminal ? action?.failure || action?.report || "" :
      live && (detail.decision || phase === "complete") ? "" :
      preview ? (inputs.length ? "From " + inputs.join(" or ") : "No recorded visit.") :
      playing && current ? replayNote :
      index === picked.index && picked.role === "gate" && picked.badge ? picked.badge + " · " + picked.note :
      action?.failure || action?.report || picked.note;
    const transitions = picked.out?.map(e => (e.label ? e.label+" → " : "")+e.to.name) || [];
    $("branch").hidden = transitions.length < 2 && !picked.child;
    $("branch").textContent = picked.child ? "Child run · "+title(picked.child)+" · "+title(picked.status) :
      "Routes · "+transitions.join("  /  ");
    $("evidence").hidden = !!picked.child;
    $("evidence").querySelector("summary").textContent = playing ? "Full run history" : "Run history";
    const evidence = playing && current ? null : action;
    $("step-evidence").hidden = !evidence;
    $("step-evidence").className = picked.state;
    if (evidence) {
      const transition = evidence.applied?.transition;
      $("facts").textContent = [
        evidence.outcome && "Outcome · " + title(evidence.outcome),
        transition?.route && "Route · " + title(transition.route),
        transition?.to && "Next · " + title(transition.to),
        evidence.failure && "Failure · " + evidence.failure
      ].filter(Boolean).join("\n") || title(evidence.disposition);
      $("metadata").textContent = [
        picked.child && "Branch · "+title(picked.child),
        "Action · "+(evidence.ref || evidence.id),
        "Stage · "+evidence.stage+" / "+evidence.gate,
        evidence.attempt && "Attempt · "+evidence.attempt,
        evidence.candidate && "Commit · "+evidence.candidate,
        evidence.inspected && "Inspected · "+evidence.inspected
      ].filter(Boolean).join("\n");
    }
    // Only the controller's projected step list has a revision-bound attachment index.
    const attachIndex = index ?? graph.ordered.indexOf(picked);
    $("attachment").hidden = !!detail.readonly || attachIndex < 0 || playing;
    $("attach").dataset.index = attachIndex;
    $("next").hidden = $("live-actions").hidden = !live;
    $("dock").hidden = live && $("review").hidden && $("open-chat").hidden;
    $("latest").hidden = live;
    $("latest").textContent = playing ? "Return to latest" : "Back to "+graph.current.name;
    if (following) center();
    if (playing && graph.current.children) {
      $("phase").textContent = "Replay · "+graph.current.children.length+" branches";
    }
  }

  function resume() {
    stop(); replay = null;
    selection = null;
    setFollow(true);
    inspect(null);
  }
  $("track").onclick = () => following ? setFollow(false) : resume();
  $("latest").onclick = resume;
  $("drawer").onclick = () => fold(!layout.classList.contains("folded"));
  function resize(value) {
    const mode = stacked.matches ? "stack" : "side";
    sizes[mode] = Math.max(25, Math.min(75, value));
    layout.style.setProperty("--split", sizes[mode] + "%");
    split.setAttribute("aria-valuenow", Math.round(sizes[mode]));
    split.setAttribute("aria-orientation", stacked.matches ? "horizontal" : "vertical");
  }
  stacked.onchange = () => resize(stacked.matches ? sizes.stack : sizes.side);
  stacked.onchange();
  split.ondblclick = () => resize(stacked.matches ? 60 : 58);
  split.onkeydown = e => {
    const delta = {ArrowLeft:-3, ArrowRight:3, ArrowUp:-3, ArrowDown:3}[e.key];
    if (delta) { e.preventDefault(); resize(Number(split.getAttribute("aria-valuenow")) + delta); }
  };
  function drag(target, move) {
    target.onpointerdown = e => {
      if (e.button || e.target.closest("button")) return;
      e.preventDefault();
      target.setPointerCapture(e.pointerId);
      document.body.classList.add("dragging");
      const x = canvas.scrollLeft, y = canvas.scrollTop;
      target.onpointermove = event => move(event, x + e.clientX - event.clientX, y + e.clientY - event.clientY);
      target.onlostpointercapture = () => {
        target.onpointermove = null;
        document.body.classList.remove("dragging");
      };
    };
  }
  drag(split, event => {
    const rect = layout.getBoundingClientRect();
    resize(100 * (stacked.matches ? (event.clientY - rect.top) / rect.height : (event.clientX - rect.left) / rect.width));
  });
  drag(canvas, (_, x, y) => { setFollow(false); canvas.scrollTo(x, y); });
  canvas.addEventListener("wheel", e => {
    if (e.ctrlKey || e.metaKey) {
      e.preventDefault();
      scale(Math.min(2, Math.max(.1,zoom*Math.exp(-e.deltaY*.01))));
    } else setFollow(false);
  }, {passive:false});
  canvas.onkeydown = e => { if (/^(Arrow|Page|Home|End)/.test(e.key)) setFollow(false); };
  function sizeMap() {
    // A single transform keeps text, cards and SVG at the same scale in WebKit.
    if (!origin) {
      origin = {x:canvas.clientWidth/2, y:canvas.clientHeight/2};
      canvas.style.setProperty("--origin-x", origin.x+"px");
      canvas.style.setProperty("--origin-y", origin.y+"px");
    }
    path.style.transform = "scale("+zoom+")";
    path.parentElement.style.width = graph.width * zoom + "px";
    path.parentElement.style.height = graph.height * zoom + "px";
  }
  function scale(value) {
    const ratio = value / zoom;
    const y = canvas.scrollTop, x = canvas.scrollLeft;
    zoom = value;
    sizeMap();
    if (following) center();
    else canvas.scrollTo(x + (x + canvas.clientWidth/2 - origin.x)*(ratio-1),
                         y + (y + canvas.clientHeight/2 - origin.y)*(ratio-1));
  }
  $("plus").onclick = () => scale(Math.min(2, zoom * 1.2));
  $("minus").onclick = () => scale(Math.max(.1, zoom / 1.2));
  $("fit").onclick = () => {
    setFollow(false);
    const height = canvas.clientHeight, width = canvas.clientWidth;
    zoom = Math.min(1, Math.max(1,height - 76) / graph.height, (width - 24) / graph.width);
    sizeMap();
    canvas.scrollTo(origin.x + (graph.width*zoom-width)/2, origin.y + (graph.height*zoom-height)/2 + 24);
  };
  fold(false);
  return {render, stop, reset() { stop(); origin = null; replay = null; selection = null; setFollow(true); fold(false); zoom = 1; }};
}
