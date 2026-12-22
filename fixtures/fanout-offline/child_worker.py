"""Deterministic worker. Its result depends on answers received through `coord`."""
import json, os, pathlib, subprocess, sys, time
packet = json.loads(pathlib.Path(os.environ["SIMON_PACKET"]).read_text())
me, binary = os.environ["SIMON_COORD_MEMBER"], os.environ["SIMON_BIN"]
sc = json.loads(pathlib.Path("scenario.json").read_text())
mode = sc["behavior"]
n = int(me[1:])
def log(line):
    if sc.get("log"):
        with open(sc["log"], "a") as f:
            f.write(f"{me} {line}\n")
def coord(*args, body=None):
    r = subprocess.run([binary, "coord", *args], input=body, text=True, capture_output=True)
    return r.returncode, (json.loads(r.stdout) if r.stdout.strip() else {}), r.stderr
def git(*a):
    return subprocess.check_output(["git", "-c", "user.name=W", "-c", "user.email=w@example.invalid", *a], text=True).strip()
def finish(outcome, report, commit=None):
    print(json.dumps({"action_id": packet["action_id"], "outcome": outcome, "report": report,
                      "candidate_commit": commit, "inspected_commit": None}))
    sys.exit(0)
log("dispatch")
if mode == "fail" and me == "w3":
    finish("blocked", "cannot proceed")
area = pathlib.Path(f"area-{n}")
area.mkdir(exist_ok=True)
roster = coord("roster")[1]
if n == 1:
    (area / "parser.txt").write_text("missing=E_MISSING\n")
    if roster["peers_allowed"] and len(roster["members"]) > 1:
        _, got, _ = coord("wait", "--seconds", "20")
        for m in got.get("messages", []):
            if m["kind"] == "question":
                coord("reply", "--to-exchange", m["id"], body="E_MISSING-typed(from w1)")
                log("answered peer")
elif n == 2:
    draft = area / "draft.txt"
    draft.write_text("local edit before asking\n")
    peers = roster["peers_allowed"]
    code, got, err = coord("ask", "--to", "w1" if peers else "coordinator", "--seconds", "20",
                           body="What does missing input produce?")
    if mode == "peer_blocked":
        code2, _, err2 = coord("send", "--to", "w1", body="direct note")
        log(f"direct_send_exit={code2}")
    answer = got.get("body", "NO-ANSWER")
    if mode == "incompatible":
        answer = "WRONG"
    (area / "render.txt").write_text(f"on missing: {answer}\ndraft_intact={draft.read_text() == 'local edit before asking' + chr(10)}\n")
    if mode == "out_of_scope":
        pathlib.Path("area-1").mkdir(exist_ok=True)
        pathlib.Path("area-1/extra.txt").write_text("not mine\n")
elif n == 3:
    (area / "draft.txt").write_text("local edit before asking\n")
    if mode == "hang":
        time.sleep(20)
    _, got, _ = coord("ask", "--to", "coordinator", "--seconds", "20", body="Who owns the shared fixture?")
    (area / "tests.txt").write_text(f"fixture: {got.get('body', 'NO-ANSWER')}\n")
else:
    (area / "done.txt").write_text("ok\n")
coord("read")
git("add", "-A")
git("commit", "-qm", f"{me} work")
finish("complete", f"{me} done", git("rev-parse", "HEAD"))
