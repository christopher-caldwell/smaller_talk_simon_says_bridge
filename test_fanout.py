"""Offline fan-out integration proof through the real workspace, panel and bridge. Run with:
    python3.13 test_fanout.py /absolute/path/to/simon-says

Uses temporary Git projects copied from fixtures/fanout-offline and deterministic command roles that stand
in for models. No provider, network, host database or personal profile is touched.
"""
import json
import os
from pathlib import Path
import select
import shutil
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import install_fanout  # noqa: E402
import workspace  # noqa: E402
from test_panel import CHAT, Panel, settle, start, write_config  # noqa: E402

EXAMPLE = HERE / "fixtures/fanout-offline"
APP_ENV = {"PATH": "/usr/bin:/bin", "HOME": tempfile.gettempdir()}  # what the chat app gives its helpers

ASKER = r'''
import json, os, pathlib, subprocess, sys
packet = json.loads(pathlib.Path(os.environ["SIMON_PACKET"]).read_text())
me = os.environ["SIMON_COORD_MEMBER"]
answers = packet.get("clarification", {}).get("answers", [])
def git(*a):
    return subprocess.check_output(["git", "-c", "user.name=W", "-c", "user.email=w@example.invalid", *a], text=True).strip()
def reply(**r):
    print(json.dumps({"action_id": packet["action_id"], "candidate_commit": None, "inspected_commit": None, **r}))
n = int(me[1:])
if me == "w1" and not answers:
    reply(outcome="clarify", report="need input", question="Which fixture file should area 1 use?")
    sys.exit(0)
d = pathlib.Path(f"area-{n}"); d.mkdir(exist_ok=True)
(d / "out.txt").write_text(answers[0]["answer"] + "\n" if answers else "ok\n")
with open(json.load(open("scenario.json"))["log"], "a") as f:
    f.write(f"{me} dispatch\n")
git("add", "-A"); git("commit", "-qm", me)
reply(outcome="complete", report="done", candidate_commit=git("rev-parse", "HEAD"))
'''


def fan_project(path, behavior="normal", log=None, asker=False):
    shutil.copytree(EXAMPLE, path, ignore=shutil.ignore_patterns("README.md", "__pycache__"))
    (path / "scenario.json").write_text(json.dumps({"behavior": behavior, "log": str(log), "fail_flag": ""}))
    if asker:
        (path / "child_worker.py").write_text(ASKER)
        child = (path / "child.toml").read_text().replace('argv = ["python3", "-B", "child_worker.py"]',
                                                          'argv = ["python3", "-B", "child_worker.py"]\nclarification = true')
        (path / "child.toml").write_text(child)
    for args in (["init", "-q"], ["add", "."], ["-c", "user.name=F", "-c", "user.email=f@example.invalid",
                                                 "commit", "-qm", "baseline"]):
        subprocess.run(["git", *args], cwd=path, check=True, capture_output=True)


class Bridge:
    def __init__(self, config):
        self.proc = subprocess.Popen([sys.executable, "-B", HERE / "bridge.py", "--workspace", config, "--chat", CHAT],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=APP_ENV, bufsize=0)
        self.proc.stdin.write(b'{"type":"hello","protocol":1}\n')
        self.events = []

    def pump(self, wait=0.3):
        while select.select([self.proc.stdout], [], [], wait)[0]:
            line = self.proc.stdout.readline()
            if not line:
                return
            self.events.append(json.loads(line))
            wait = 0.05

    def until(self, pred, what, tries=200):
        for _ in range(tries):
            self.pump()
            for event in self.events:
                if pred(event):
                    return event
        raise AssertionError(f"no bridge event {what}: {[e.get('text') for e in self.events[-6:]]}")

    def send(self, obj):
        self.proc.stdin.write((json.dumps(obj) + "\n").encode())

    def stop(self):
        self.proc.stdin.close()
        self.proc.wait(timeout=10)


def simon(bin_, config, *args, check=True):
    # The chat app's environment plus the workspace's own shim, exactly as the bridge and panel supply it.
    env = workspace.child_env(config, config["workflows"]["fan"]["template"]) or {}
    return subprocess.run([bin_, *map(str, args)], capture_output=True, text=True, check=check,
                          env={**APP_ENV, **env})


def lines(path):
    return path.read_text().splitlines() if path.exists() else []


def check(bin_, root):
    import simon_ui
    engine = simon_ui.load(bin_).launches
    host, storage, log = root / "host", root / "private" / "runs", root / "log.txt"
    host.mkdir()
    fan = host / "fan"
    fan_project(fan, log=log)
    plain = host / "plain"
    shutil.copytree(HERE / "fixtures/clarification", plain)
    for args in (["init", "-q"], ["add", "."], ["-c", "user.name=F", "-c", "user.email=f@example.invalid",
                                                 "commit", "-qm", "baseline"]):
        subprocess.run(["git", *args], cwd=plain, check=True, capture_output=True)
    flows = {"fan": {"template": str(fan / "workflow.toml"), "project": str(fan)},
             "plain": {"template": str(plain / "workflow.toml"), "project": str(plain)}}
    config_path = root / "workspace.json"
    write_config(config_path, bin_, storage, CHAT, flows)
    config = workspace.load_config(config_path)
    if sys.platform == "darwin":
        import pwd
        from unittest.mock import patch
        with patch.dict(os.environ, {"HOME": str(root), "PATH": "/usr/bin:/bin"}, clear=True):
            env = workspace.child_env(config, fan / "workflow.toml")
            assert env["USER"] == pwd.getpwuid(os.getuid()).pw_name and "USER" not in os.environ

    # --- the installer registers the offline example once, atomically, as a clean Git project ---
    seeded = root / "seeded.json"
    write_config(seeded, bin_, root / "private0" / "runs", CHAT, {"plain": flows["plain"]})
    seeded_project = host / "seeded-fanout"
    install_fanout.install(seeded, seeded_project)
    registered = workspace.load_config(seeded)["workflows"]["fanout"]
    assert registered["project"] == str(seeded_project.resolve())
    assert subprocess.run(["git", "status", "--porcelain"], cwd=seeded_project, capture_output=True, text=True).stdout == ""
    assert engine.fanout_info(registered["template"], registered["project"])["max_workers"] == 6
    try:
        install_fanout.install(seeded, host / "again")
        raise AssertionError("registered twice")
    except ValueError:
        assert not (host / "again").exists()
    shutil.rmtree(seeded_project)

    # --- detection from the real role argv and the project's own limit; other workflows are untouched ---
    info = engine.fanout_info(flows["fan"]["template"], flows["fan"]["project"])
    assert info == {"config": "fanout.toml", "max_workers": 6, "defaults": {"workers": 3, "peers": True}}, info
    assert engine.fanout_info(flows["plain"]["template"], flows["plain"]["project"]) is None
    text = (fan / "workflow.toml").read_text()
    assert engine.fanout_config_name(text) == "fanout.toml"
    for mutated in (text.replace('"--config", "fanout.toml"', '"--config", "../x.toml"'),
                    text.replace('"fanout", "run"', '"fanout", "plan"'),
                    text.replace('worker = "fanout"', 'worker = "planner"'),
                    "\n".join("# " + line for line in text.splitlines())):
        assert engine.fanout_config_name(mutated) is None, mutated
    assert workspace.child_env(config, flows["plain"]["template"]) is None  # existing workflows: environment unchanged
    shim = Path(workspace.child_env(config, flows["fan"]["template"])["PATH"].split(":")[0])
    assert (shim / "simon-says").resolve() == Path(bin_).resolve() and shim.parent == storage

    # --- the CLI start validates and freezes the choice; replay and conflict behave like any launch ---
    def cli_start(ident, task, *extra):
        return subprocess.run([sys.executable, "-B", HERE / "workspace.py", "start", "--config", config_path, "--id", ident,
                               "--workflow", "fan", *extra], input=task.encode(), capture_output=True, env=APP_ENV)
    for bad in (("--workers", "0"), ("--workers", "7"), ("--workers", "-1")):
        r = cli_start("bad-" + bad[1], "task", *bad)
        assert r.returncode == 2 and json.loads(r.stdout)["result"] == "invalid", (bad, r.stdout)
    assert not (storage / "launches").exists() or not list((storage / "launches").iterdir())
    plain_refused = subprocess.run([sys.executable, "-B", HERE / "workspace.py", "start", "--config", config_path, "--id", "p1",
                                    "--workflow", "plain", "--workers", "2"], input=b"task", capture_output=True, env=APP_ENV)
    assert plain_refused.returncode == 2 and "fan-out" in json.loads(plain_refused.stdout)["error"]

    # --- through the panel: choose 2 workers, peers off. The committed input file says 3 and stays untouched ---
    panel = Panel(config_path, host)
    assert panel.first["type"] == "ready", panel.first
    try:
        _, state = panel.get("/api/state")
        flow = {f["key"]: f for f in state["workflows"]}
        assert flow["fan"]["fanout"] == {"max_workers": 6, "defaults": {"workers": 3, "peers": True}}, flow["fan"]
        assert flow["plain"]["fanout"] is None
        attempt = panel.post("/api/attempt", {})[1]["id"]
        for bad in ({"workers": 0, "peers": True}, {"workers": 7, "peers": True}, {"workers": 2},
                    {"workers": True, "peers": True}, {"workers": 2, "peers": "no"}, "2", {"workers": 2, "peers": True, "x": 1}):
            s, r = panel.post("/api/start", {"attempt": attempt, "workflow": "fan", "task": "Build it", "fanout": bad})
            assert s == 200 and r["result"] == "invalid", (bad, r)
        assert not (storage / "launches").exists() or not list((storage / "launches").iterdir())
        task = "Build the three-part pipeline.\nSecond line."
        s, r = panel.post("/api/start", {"attempt": attempt, "workflow": "fan", "task": task,
                                         "fanout": {"workers": 2, "peers": False}})
        assert s == 200 and r["result"] == "started", r
        name = r["launch"]
        entry = storage / "launches" / name
        request = workspace.read_json(entry / "request.json")
        assert request["fanout"] == {"workers": 2, "peers": False}
        assert (entry / "task.txt").read_text() == task  # the plain task stays the record
        assert json.loads((entry / "context.json").read_text()) == {"simon_fanout": {"workers": 2, "peers": False}, "task": task}
        # Replay and retry see the same frozen launch; a different choice for the same ID is a conflict.
        again = panel.post("/api/start", {"attempt": attempt, "workflow": "fan", "task": task, "fanout": {"workers": 2, "peers": False}})[1]
        assert again["result"] == "started" and again["replayed"] and again["launch"] == name, again
        changed = panel.post("/api/start", {"attempt": attempt, "workflow": "fan", "task": task, "fanout": {"workers": 3, "peers": False}})[1]
        assert changed["result"] == "conflict", changed
        assert panel.post("/api/check", {"launch": name})[1]["replayed"] is True
        assert workspace.read_json(entry / "request.json") == request

        detail = settle(panel, name, "complete")
        assert detail["launch"]["title"] == "Build the three-part pipeline. Second line."  # plain task, not JSON
        assert detail["launch"]["fanout"] == {"workers": 2, "peers": False}
        packet = json.loads((entry / "run/actions/action-0/packet.json").read_text())
        assert json.loads(packet["run_context"])["simon_fanout"] == {"workers": 2, "peers": False}
        fan_view = detail["fanout"]
        (group,) = fan_view["groups"]
        assert group["verified"] and group["workers"] == 2 and group["peers"] is False and len(group["members"]) == 2
        assert group["origin"]["action"] == "action-0" and group["origin"]["stage"] == "fan" and group["origin"]["visit"] == 0
        assert group["phase"] == "collected" and [m["state"] for m in group["members"]] == ["complete", "complete"]
        assert sorted(m["id"] for m in group["result"]["members"]) == ["w1", "w2"]
        assert sorted(c["name"] for c in detail["children"]) == ["w1", "w2"]
        assert all(c["owner"] == "action-0" and c["status"] == "complete" and c["steps"] for c in detail["children"])
        talk = group["communication"]
        assert talk["total"] == 2 and talk["counts"]["questions"] == 1 and talk["counts"]["answered"] == 1
        question = next(r for r in talk["rows"] if r["kind"] == "question")
        assert question["from"] == "w2" and question["to"] == "coordinator" and "missing input" in question["text"].lower()
        assert fan_view["attention"] == [] and fan_view["failure"] is None and fan_view["recovery"] == []
        assert "E_MISSING-typed(from coordinator)" in subprocess.check_output(
            ["git", "-C", entry / "run/worktree", "show", "HEAD:area-2/render.txt"], text=True)
        listed = {r["launch"]: r for r in panel.get("/api/runs")[1]["runs"]}[name]
        assert listed["fanout"] == {"workers": 2, "peers": False} and listed["title"].startswith("Build the three-part")

        # --- peers on, three workers, a peer answers a question mid-edit ---
        s, r = panel.post("/api/start", {"attempt": panel.post("/api/attempt", {})[1]["id"], "workflow": "fan", "task": "Second run",
                                         "fanout": {"workers": 3, "peers": True}})
        second = settle(panel, r["launch"], "complete")
        group = second["fanout"]["groups"][0]
        rows = group["communication"]["rows"]
        assert group["workers"] == 3 and group["peers"] is True and len(group["members"]) == 3
        assert any(x["from"] == "w2" and x["to"] == "w1" and x["kind"] == "question" and x["state"] == "answered" for x in rows)
        assert any(x["from"] == "w1" and x["kind"] == "answer" for x in rows)
        assert any(x["from"] == "w3" and x["to"] == "coordinator" for x in rows)
        assert group["communication"]["calls"] == 1

        # --- an existing workflow still launches exactly as before: no context.json, no fan-out view ---
        s, r = panel.post("/api/start", {"attempt": panel.post("/api/attempt", {})[1]["id"], "workflow": "plain", "task": "Ship"})
        assert r["result"] == "started"
        plain_entry = storage / "launches" / r["launch"]
        assert not (plain_entry / "context.json").exists() and "fanout" not in workspace.read_json(plain_entry / "request.json")
        assert "fanout" not in panel.get(f"/api/run?launch={r['launch']}")[1]
    finally:
        panel.close()

    # --- chat bridge: a worker's question reaches the conversation and its answer resumes only that worker ---
    log2 = root / "log2.txt"
    host2 = root / "host2"
    host2.mkdir()
    fan2 = host2 / "fan"
    fan_project(fan2, log=log2, asker=True)
    storage2 = root / "private2" / "runs"
    config2_path = root / "workspace2.json"
    write_config(config2_path, bin_, storage2, CHAT, {"fan": {"template": str(fan2 / "workflow.toml"), "project": str(fan2)}})
    config2 = workspace.load_config(config2_path)
    bridge = Bridge(config2_path)
    panel2 = Panel(config2_path, host2)
    try:
        s, r = panel2.post("/api/start", {"attempt": panel2.post("/api/attempt", {})[1]["id"], "workflow": "fan", "task": "Needs input",
                                         "fanout": {"workers": 2, "peers": True}})
        assert r["result"] == "started", r
        name2 = r["launch"]
        run2 = storage2 / "launches" / name2 / "run"
        bridge.until(lambda e: e.get("text", "").startswith("fan-v0 has 2 workers. Peer messages are on."), "group start")
        ask = bridge.until(lambda e: e.get("kind") == "question", "worker question")
        assert "Which fixture file" in ask["text"] and "w1" in ask["author"], ask
        assert ask["id"].startswith(workspace.request_prefix((run2 / "groups/fan-v0/children/w1").resolve())), ask["id"]
        # The parent cannot combine an unanswered worker: it stops with a named reason, and nothing completes.
        detail2 = settle(panel2, name2, "stopped")
        group2 = detail2["fanout"]["groups"][0]
        states = {m["id"]: m["state"] for m in group2["members"]}
        assert states == {"w1": "needs_answer", "w2": "complete"}, states
        assert detail2["fanout"]["attention"][0]["member"] == "w1" and detail2["fanout"]["attention"][0]["kind"] == "clarification"
        assert "child ended" in detail2["fanout"]["failure"]["text"], detail2["fanout"]["failure"]
        commands = "\n".join(c for s in detail2["fanout"]["recovery"] for c in s["commands"])
        assert "answer" in commands and "reset" in commands and "--acknowledge-external-effects" in commands
        listed = {r["launch"]: r for r in panel2.get("/api/runs")[1]["runs"]}[name2]
        assert listed["pending"] == "worker", listed
        # The panel resolves the same question to the worker's own run for chat routing.
        import simon_ui
        simon_ui.load(bin_)
        import panel_runs  # noqa: E402
        inspector = panel_runs.Panel(config2, host2.resolve(), config2_path)
        _, prefixed = inspector.question(name2, ask["id"].rsplit(".", 1)[1])
        assert prefixed == ask["id"], (prefixed, ask["id"])
        bridge.send({"type": "answer", "id": ask["id"], "text": "fixtures/a.json"})
        bridge.until(lambda e: e.get("type") == "ack" and e["id"] == ask["id"], "answer ack")
        bridge.until(lambda e: e.get("text", "").startswith("Worker w1 complete."), "worker complete")
        bridge.until(lambda e: e.get("text", "").startswith("fan-v0 finished with"), "group summary")
        assert (run2 / "groups/fan-v0/children/w1/worktree/area-1/out.txt").read_text() == "fixtures/a.json\n"
        assert lines(log2).count("w2 dispatch") == 1
        # Recovery stays in Simon: reset and resume reuse the frozen plan and finished workers.
        simon(bin_, config2, "reset", run2, "--acknowledge-external-effects")
        simon(bin_, config2, "resume", run2)
        settle(panel2, name2, "complete")
        assert sorted(l for l in lines(log2) if l.endswith("dispatch")) == ["w1 dispatch", "w2 dispatch"], lines(log2)
        assert sum(l.startswith("plan") for l in lines(log2)) == 1, "the frozen plan was not reused"
    finally:
        panel2.close()
        bridge.stop()


if __name__ == "__main__":
    assert sys.version_info[:2] >= (3, 13), "run with python3.13"
    with tempfile.TemporaryDirectory() as temp:
        check(Path(sys.argv[1]).resolve(strict=True), Path(temp).resolve())
    print("Fan-out: detection, frozen launch choices, shim PATH, panel view, communication, worker question routing "
          "and recovery passed.")
