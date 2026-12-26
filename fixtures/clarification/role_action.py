import json, os, pathlib, subprocess, sys
role = sys.argv[1]
p = json.loads(pathlib.Path(os.environ["SIMON_PACKET"]).read_text())
def git(*a):
    return subprocess.check_output(["git", "-c", "user.name=Example", "-c", "user.email=example@example.invalid", *a], text=True).strip()
def reply(**r):
    base = {"action_id": p["action_id"], "candidate_commit": None, "inspected_commit": None}
    print(json.dumps({**base, **r}))
def commit(path, data):
    pathlib.Path(path).write_text(json.dumps(data) + "\n")
    git("add", "--", path); git("commit", "-qm", f"{role} output")
    return git("rev-parse", "HEAD")
if role == "planner":
    answers = p["clarification"]["answers"]
    if not answers:
        reply(outcome="clarify", report="target environment not stated",
              question="Which environment should the plan target?")
    else:
        head = commit("plan.json", {"environment": answers[0]["answer"]})
        reply(outcome="complete", report="planned", candidate_commit=head)
elif role == "checker":
    plan = json.loads(pathlib.Path("plan.json").read_text())
    if not str(plan.get("environment", "")).strip():
        raise SystemExit("plan.json names no environment")
    reply(outcome="pass", report="ok", inspected_commit=git("rev-parse", "HEAD"))
else:
    head = commit("final.json", {"plan": json.loads(pathlib.Path("plan.json").read_text())})
    reply(outcome="complete", report="done", candidate_commit=head)
