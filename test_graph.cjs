"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const project = require("./panel_web/graph.js");

function step(stage, gate = "worker") {
  return {key:stage+"/"+gate, label:stage, stage, role:stage, gate, kind:"command", actions:[]};
}

function run() {
  const [simulate, gate, repair, analyze] = [
    step("simulate"), step("simulate","reviewer"), step("repair"), step("analyze")
  ];
  const edge = (a,b,...labels) => ({source:a.key, target:b.key, labels});
  return {
    graph:{start:simulate.key, nodes:[simulate,gate,repair,analyze],
      links:[edge(simulate,gate),edge(gate,analyze,"accept"),edge(gate,repair,"retry"),edge(repair,simulate)]},
    steps:[simulate,{...gate,route:"retry"},repair,simulate,{...gate,route:"accept"},analyze]
      .map((s,i) => ({...s,actions:["action-"+i],state:i === 5 ? "current" : "past"})),
    actions:[], run:{status:"running"}
  };
}

test("a rerun keeps the last gate warning until the gate runs again", () => {
  const data = run();
  const snapshot = i => project(data,i,String);
  const repair = snapshot(2);
  assert.equal(repair.current.state,"active");
  assert.equal(repair.edges.find(e=>e.labels.includes("retry")).color,"attention");
  const rerun = snapshot(3);
  assert.equal(rerun.current.visits.length,2);
  assert.equal(rerun.ordered[1].state,"attention");
  assert.equal(rerun.edges.find(e=>e.back).color,"done");
  assert.equal(snapshot(4).ordered[1].state,"active");
  assert.equal(snapshot(5).ordered[1].state,"done");
  assert.equal(snapshot(5).edges.find(e=>e.labels.includes("retry")).color,"waiting");
});

test("parallel child action IDs cannot replace parent or sibling evidence", () => {
  const data = run();
  data.children = ["one","two"].map(name => ({
    name,owner:"action-2",status:"complete",
    steps:[{...step(name),actions:["action-0"],state:"past"}],
    actions:[{id:"action-0", report:name}]
  }));
  const graph = project(data,5,String);
  assert.deepEqual(graph.cards.filter(c=>c.child).map(c=>c.note),["one","two"]);
  assert.equal(graph.boxes.length,1);
  const earlier = project(data,1,String);
  assert(earlier.cards.filter(c=>c.child).every(c=>!c.action && c.state === "waiting"));
});

test("a stop is visible without adding an action to the recorded trace", () => {
  const data = run();
  data.run = {status:"stopped",stop_reason:"Limit reached"};
  const graph = project(data,5,String);
  assert.equal(graph.current.note,"Limit reached");
  assert.equal(graph.current.state,"failed");
  assert.equal(graph.ordered.length,6);
  assert(!project(data,3,String).cards.some(c=>c.terminal));
});
