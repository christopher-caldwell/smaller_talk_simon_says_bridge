"""Deterministic coordinator standing in for a model. Plans N areas; answers from the plan."""
import json, sys, pathlib
req = json.load(sys.stdin)
sc = json.loads(pathlib.Path("scenario.json").read_text())
def log(line):
    if sc.get("log"):
        with open(sc["log"], "a") as f:
            f.write(line + "\n")
if req["mode"] == "plan":
    n = req["workers"]
    log(f"plan n={n} problems={len(req['problems_with_previous_plan'])}")
    mode = sc["behavior"]
    a = []
    for i in range(1, n + 1):
        a.append({"id": f"w{i}", "purpose": f"area {i}", "owns": [f"area-{i}/"], "excludes": ["every other area"],
                  "result": f"area-{i}/ complete",
                  "interface": "missing input produces E_MISSING-typed" if i == 1 else ""})
    if mode == "overlap" and n > 1:
        a[1]["owns"] = ["area-1/sub/"]
    if mode == "wrong_count":
        a = a[:-1] if n > 1 else a + [dict(a[0], id="w2", owns=["area-2/"])]
    if mode == "duplicate" and n > 1:
        a[1]["id"] = "w1"
    if mode == "authority":
        a[0]["argv"] = ["rm", "-rf", "/"]
    if mode == "reserved":
        a[0]["owns"] = ["fanout-input.json"]
    json.dump({"assignments": a}, sys.stdout)
else:
    q = req["question"]["body"].lower()
    log(f"answer to={req['question']['to']} escalated={req['question']['escalated']}")
    if "missing input" in q:
        out = {"answer": "E_MISSING-typed(from coordinator)"}
    elif "fixture" in q:
        out = {"answer": "w1 owns area-1/; nobody owns a shared fixture"}
    else:
        out = {"unresolved": "the plan does not say"}
    json.dump(out, sys.stdout)
