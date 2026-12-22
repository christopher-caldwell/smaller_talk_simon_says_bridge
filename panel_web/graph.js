"use strict";

// Layout is independent of playback. A visit selects an existing node, never a new lane.
function workflowGraph(detail, cursor, title) {
  const steps = detail.steps;
  const lab = detail.launch?.workflow === "magic-lab";
  const key = s => s.gate === "complete" ? "end" : s.stage + "/" + s.gate;
  const actions = new Map(detail.actions.map(a => [a.id, a]));
  const definition = detail.graph || {
    start:"0", nodes:steps.map((s,i) => ({...s, key:String(i)})),
    links:steps.slice(1).map((_,i) => ({source:String(i), target:String(i+1), labels:[]}))
  };
  const nodes = new Map(definition.nodes.map(s => [s.key, {...s, visits:[], out:[], row:0, span:1}]));
  const ordered = steps.map((s,i) => nodes.get(detail.graph ? key(s) : String(i)));
  const edges = definition.links.map(link => {
    const edge = {...link, from:nodes.get(link.source), to:nodes.get(link.target)};
    edge.from.out.push(edge);
    return edge;
  });
  let current = ordered[cursor];
  const live = steps[cursor].state === "current";
  const ended = live && ["complete","stopped"].includes(detail.run.status);
  ordered.forEach((node,i) => {
    if (i > cursor) return;
    node.visits.push(i);
    node.index = i;
    if (i) {
      const edge = ordered[i-1].out.find(e => e.to === node);
      if (edge) edge.used = i;
    }
  });

  // Walk the default path first. Side paths get their own lane. Removing DFS
  // back edges leaves a DAG whose longest paths position joins below all inputs.
  const order = [], stack = new Set();
  let left = 0, right = 0;
  function visit(node, lane) {
    node.lane = lane;
    stack.add(node);
    node.out.forEach((edge,i) => {
      if (stack.has(edge.to)) edge.back = true;
      else if (edge.to.lane === undefined) {
        visit(edge.to, !i ? lane : i % 2 ? --left : ++right);
      }
    });
    stack.delete(node);
    order.push(node);
  }
  visit(nodes.get(definition.start), 0);
  for (const node of nodes.values()) if (node.lane === undefined) visit(node, ++right);
  const groups = [];
  for (const node of nodes.values()) {
    const children = (detail.children || []).filter(c => ordered[steps.findIndex(s => s.actions.includes(c.owner))] === node);
    if (children.length) {
      node.span = 1 + Math.max(...children.map(c => c.steps.length));
      node.children = children;
      groups.push(node);
    }
  }
  for (const node of order.reverse()) {
    for (const edge of node.out) {
      if (!edge.back) edge.to.row = Math.max(edge.to.row, node.row + node.span);
    }
  }
  // A repair can include several stages before its return edge.
  function returnsToGate(edge, origin, seen = new Set()) {
    if (seen.has(edge.to)) return false;
    if (edge.back) return edge.to.row <= origin.row;
    seen.add(edge.to);
    return edge.to.out.some(next => returnsToGate(next, origin, seen));
  }
  const cardWidth = 236, cardHeight = 124, dx = 322, dy = 214;
  const loopPad = edges.some(e => e.back) ? 68 : 0;
  const cards = [];
  for (const node of nodes.values()) {
    const i = node.index;
    const step = steps[i] || node;
    const action = actions.get(step.actions.at(-1));
    const here = node === current;
    const pending = here && !live;
    const route = pending ? "" : step.route;
    const retry = node.out.length > 1 && node.out.some(e => e.used === i + 1 && returnsToGate(e,node));
    const isDecision = node.out.length > 1;
    const state = here && live && detail.run.status === "stopped" ? "failed" :
      here && live && detail.run.status.startsWith("awaiting") ? "attention" :
      here && node.gate !== "complete" ? "active" :
      i === undefined ? "waiting" : action?.failed ? "failed" : retry ? "attention" : "done";
    const name = lab && node.role === "gate" ? "Error gate" :
      lab && node.role === "simulation" ? "Simulation" :
      lab && node.role === "fixer" ? "Fixer" :
      node.gate === "reviewer" && node.out.length > 1 ? title(node.role) :
      node.gate === "reviewer" && nodes.size > 6 ? title(node.stage) + " review" : title(node.label);
    const report = pending ? "" : action?.failure || action?.progress || action?.report;
    const rate = isDecision && /^(\d+) bps$/.exec(report || "");
    const repeat = node.visits.length > 1 || node.visits.length && (retry || node.out.some(e => e.back));
    let badge = [repeat && "Visit " + node.visits.length, rate ? Number(rate[1])/100 + "%" + (node.role === "gate" && node.stage === "simulate" ? " errors" : "") : route && title(route)].filter(Boolean).join(" · ");
    if (lab && rate) badge = "Round " + node.visits.length + " · " + Number(rate[1])/100 + "% errors";
    if (lab && node.stage === "simulate" && node.gate === "worker" && report) badge = "";
    if (lab && node.stage === "fix" && node.visits.length) badge = "Attempt " + node.visits.length + " of 3";
    const note = here && live && node.children ? node.children.map(c => title(c.name)).join(" and ") + " in parallel" :
      lab && rate ? (retry ? (current.stage === "simulate" ? "Awaiting next result" : "Above the 5% limit") :
      route === "maintain" ? "Analyze and repair" : "Within limit") : rate ? title(route || "Recorded result") : report || (node.gate === "approval" ? "Checkpoint review" :
      node.gate === "complete" ? "End of workflow" : node.role && title(node.role) !== name ? title(node.role) : here ? "In progress" : ended ? "Unused route" : "Waiting");
    Object.assign(node, {name, badge, note, state, isDecision,
      status:here && live ? detail.run.status.replaceAll("_"," ") : here ? "Replay" : retry ? "Repair route" :
        i === undefined ? ended ? "Unused" : "Waiting" : state === "failed" ? "Failed" : "Visited",
      x:loopPad + (node.lane-left)*dx, y:node.row*dy});
    cards.push(node);
    for (const edge of node.out) {
      edge.color = edge.used && edge.used === i+1 ? state : "waiting";
      edge.label = lab && edge.back ? "Rerun all" : edge.labels.map(title).join(" / ") || (edge.back ? "Repeat" : "");
      if (lab && node.role === "gate") {
        const rules = {
          excessive:["> 5%", "Repair and rerun all games. Stop if three repairs fail."],
          accepted:["0%", "Analyze the clean round without repair."],
          maintain:["0% < rate ≤ 5%", "Analyze valid games while repairing failed games separately."]
        };
        const rule = rules[edge.labels[0]];
        if (rule) { [edge.label, edge.hint] = rule; continue; }
      }
      edge.hint = (edge.back ? "Return to " : "Continue to ") + title(edge.to.label) +
        (edge.labels.length ? " when the workflow selects " + edge.labels.join(" or ") : "") + ".";
    }
  }

  const boxes = [];
  for (const parent of groups) {
    const x = parent.lane === right ? parent.x : (right-left+1)*dx + loopPad;
    const y = parent.y + dy;
    const children = parent.children;
    const width = (children.length-1)*dx + cardWidth;
    right += children.length;
    boxes.push({x:x-20, y:y-52, width:width+40, height:(parent.span-2)*dy+cardHeight+72, name:"Parallel runs"});

    const join = parent.out.find(e => !e.back);
    if (join) join.hidden = true;
    children.forEach((child,lane) => {
      let previous = parent;
      const started = parent.visits.some(i => steps[i].actions.includes(child.owner));
      const opening = started && !live && parent.index === cursor;
      const visible = started && !opening;
      child.steps.forEach((s,n) => {
        const action = visible && child.actions.find(a => a.id === s.actions.at(-1));
        const state = opening && n === 0 ? "active" : !visible || s.state === "future" ? "waiting" :
          s.state === "current" && child.status === "stopped" ? "failed" :
          s.state === "current" && child.status !== "complete" ? "active" : "done";
        const card = {...s, key:child.name + ":" + n, name:title(s.label), state, status:state,
          badge:child.name === s.label ? "" : title(child.name), note:action?.failure || action?.progress || action?.report || title(s.role || s.gate),
          action, child:child.name, visits:[], x:x+lane*dx, y:y+n*dy};
        cards.push(card);
        edges.push({from:previous,to:card,color:state === "waiting" ? "waiting" : "done"});
        previous = card;
      });
      if (join) edges.push({from:previous,to:join.to,join:true,color:previous.state === "failed" ? "failed" : join.color});
    });
  }
  if (live && detail.run.status === "stopped") {
    // A stop is a controller result, not a new action or an available route.
    const source = current;
    source.state = "attention";
    source.status = "Stopped here";
    const bottom = Math.max(...cards.filter(c => c.x === source.x).map(c=>c.y));
    current = {key:"stopped", name:"Stopped", kind:"gate", state:"failed", status:"Stopped",
      note:detail.run.stop_reason || "Execution stopped", visits:[], index:cursor,
      x:source.x, y:bottom+dy, terminal:true};
    cards.push(current);
    edges.push({from:source,to:current,color:"failed",stop:true});
  }
  const width = Math.max(...cards.map(c=>c.x)) + cardWidth + (current.terminal ? 32 : boxes.length ? 24 : 0);
  const height = Math.max(...cards.map(c=>c.y)) + cardHeight + (boxes.length ? 24 : 0);
  return {cards, edges, boxes, ordered, current, width, height, cardWidth, cardHeight};
}

function drawRoutes(path, graph, el) {
  const {width,height,cardWidth:w,cardHeight:h} = graph;
  path.style.width = width + "px";
  path.style.height = height + "px";
  for (const box of graph.boxes) {
    const group = el("div","parallel",box.name);
    for (const [key,value] of Object.entries({left:box.x,top:box.y,width:box.width,height:box.height})) group.style[key] = value+"px";
    path.append(group);
  }
  function svg(name, attrs) {
    const element = document.createElementNS("http://www.w3.org/2000/svg",name);
    for (const [key,value] of Object.entries(attrs)) element.setAttribute(key,value);
    return element;
  }
  const layer = svg("svg",{width,height,"aria-hidden":"true",class:"routes"});
  path.append(layer);
  for (const edge of [...graph.edges].sort((a,b) => Number(b.color === "waiting") - Number(a.color === "waiting"))) {
    if (edge.hidden) continue;
    const {from:a,to:b} = edge;
    const x = a.x+w/2, y = a.y+h, end = b.x+w/2;
    const mid = edge.join ? b.y-45 : y + 30;
    let d = 'M'+x+' '+y+' V'+mid+' H'+end+' V'+(b.y-8);
    let arrow = 'M'+(end-5)+' '+(b.y-9)+'h10l-5 9Z';
    let lx = end, ly = b.y-39;
    if (edge.back) {
      const rail = Math.min(a.x,b.x)-48;
      d = 'M'+a.x+' '+(a.y+h/2)+' H'+rail+' V'+(b.y+h/2)+' H'+(b.x-8);
      arrow = 'M'+(b.x-9)+' '+(b.y+h/2-5)+'v10l9 -5Z';
      lx = (rail+b.x)/2; ly = b.y+h/2-18;
    }
    if (edge.stop) {
      const rail = a.x+w+25;
      d = 'M'+(a.x+w)+' '+(a.y+h/2)+' H'+rail+' V'+(b.y-45)+' H'+end+' V'+(b.y-8);
    }
    const group = svg("g",{class:edge.color});
    group.append(svg("path",{d,fill:"none",stroke:"currentColor","stroke-width":1.7}),
                 svg("path",{d:arrow,fill:"currentColor"}));
    layer.append(group);
    if (edge.label) {
      const tag = el("span","route-label",edge.label);
      tag.style.left = Math.max(65,lx)+"px";
      tag.style.top = ly+"px";
      tag.tabIndex = 0;
      tag.dataset.tip = edge.hint;
      path.append(tag);
    }
  }
}

// Keep the projection testable without a browser or a running controller.
if (typeof module !== "undefined") module.exports = workflowGraph;
