"use strict";
// Renders the fan-out inspector against a fake DOM. Run: node test_fan.cjs, or from this
// directory with JavaScriptCore's `jsc test_fan.cjs`. No browser is required.
const hasRequire = typeof require === "function";
const read = path => hasRequire ? require("fs").readFileSync(path, "utf8") : readFile(path);
const here = typeof __dirname === "string" ? __dirname : ".";
const createFanout = new Function(read(here + "/panel_web/fan.js") + "\nreturn createFanout;")();
const ok = (cond, what) => { if (!cond) throw new Error("failed: " + what); };

class Node {
  constructor(tag) { this.tag = tag; this.kids = []; this.textContent = ""; this.hidden = false; this.className = ""; this.open = false; }
  append(...c) { this.kids.push(...c); }
  replaceChildren(...c) { this.kids = c; }
  text() { return [this.textContent, ...this.kids.map(k => k.text())].join(" "); }
  find(pred, out = []) { if (pred(this)) out.push(this); this.kids.forEach(k => k.find(pred, out)); return out; }
}
const nodes = {}, $ = id => nodes[id] || (nodes[id] = new Node("#" + id));
const el = (tag, cls, text) => { const n = new Node(tag); n.className = cls || ""; if (text !== undefined) n.textContent = text; return n; };
const title = s => s;
const calls = [];
const st = { info: { can_route: true, focus: 1, inbox: "Inbox" }, launch: "abc" };
const fan = createFanout({ $, el, title, api: (p, b) => { calls.push([p, b]); return Promise.resolve({}); }, st });

const member = (id, state, child) => ({ id, purpose: "area " + id, result: "done", owns: ["area-" + id + "/"], excludes: [], state, child });
const detail = {
  launch: { fanout: { workers: 2, peers: false } }, run: { status: "stopped" },
  fanout: {
    failure: { action: "action-0", text: "fan-out not combined: w1: child ended AwaitingClarification" },
    attention: [], recovery: [{ title: "w1 asked a question", text: "Answer it.", commands: ["simon-says answer /r --request clr-1 --stdin"] }],
    groups: [{
      id: "fan-v0", phase: "needs_attention", verified: true, peers: false, workers: 2, plan: "abc123", baseline: "0123456789abcdef",
      origin: { run: "r1", stage: "fan", visit: 0, action: "action-0", role: "fanout" },
      members: [member("w1", "needs_answer", { status: "awaiting_clarification", stage: "work", gate: "worker", stop_reason: "",
        pending: { kind: "clarification", request: "clr-1", role: "worker", text: "<img src=x onerror=alert(1)> Which file?" } }),
        member("w2", "complete", { status: "complete", stage: "work", gate: "worker", stop_reason: "", pending: null })],
      communication: { available: true, total: 1, calls: 1, truncated: false,
        counts: { notes: 0, questions: 1, answered: 1, answers: 1, unresolved: 0, open: 0, escalated: 0, stale: 0, abandoned: 0 },
        rows: [{ seq: 1, id: "m1", from: "w2", to: "coordinator", kind: "question", state: "answered", escalated: false, on_behalf_of: null, at: 0, text: "<b>x</b>" }] },
      result: { members: [{ id: "w2", commit: "abcdef123456", changed: ["area-2/a"], changed_total: 1 }] }
    }]
  }
};
fan.render(detail);
ok(!$("fanout").hidden, "section shown");
const all = $("fanout").text() + $("fan-groups").text() + $("fan-sub").textContent + $("fan-failure").textContent + $("fan-steps").text();
ok(all.includes("Chosen at launch: 2 workers, peer messages off"), "launch choice");
ok(all.includes("Peer messages are off"), "peers off note");
ok(all.includes("<img src=x onerror=alert(1)> Which file?"), "untrusted text kept literal as text");
ok(all.includes("1 question (1 answered)") && all.includes("w2 → coordinator"), "communication summary and row");
ok(all.includes("child ended") && !$("fan-failure").hidden, "failure shown for a stopped run");
ok(!$("fan-recovery").hidden && $("fan-recovery").open, "recovery open when stopped");
ok(all.includes("simon-says answer /r --request clr-1 --stdin") && all.includes("never runs these"), "commands are text only");
const buttons = $("fan-groups").find(n => n.tag === "button");
ok(buttons.length === 1 && buttons[0].textContent.startsWith("Reply in chat"), "one reply button for the one question");
buttons[0].onclick();
ok(calls[0][0] === "/api/chat" && calls[0][1].request === "clr-1" && calls[0][1].launch === "abc", "reply routes by worker request id");
st.info.can_route = false; fan.render(detail);
ok($("fan-groups").find(n => n.tag === "button").length === 0 && $("fan-groups").text().includes("Reply in Inbox"), "no routing: names the inbox");
detail.fanout = null; fan.render(detail);
ok($("fanout").hidden, "hidden without fan-out");
if (typeof print === "function") print("fan-out view rendering passed"); else console.log("fan-out view rendering passed");
