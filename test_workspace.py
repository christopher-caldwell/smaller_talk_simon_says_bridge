"""Offline workspace proof. Run with python3 test_workspace.py /absolute/path/to/simon-says [EVIDENCE_DIR]."""
import hashlib
import json
import os
from pathlib import Path
import select
import shutil
import subprocess
import sys
import tempfile
import time

import workspace
from bridge import Workspace

HERE = Path(__file__).resolve().parent
CHAT = "6f1d6c0e-0000-0000-0000-000000000000"
HELLO = b'{"type":"hello","protocol":1}\n'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def start(config, idem, workflow, task, wait=30):
    done = subprocess.run([sys.executable, HERE / "workspace.py", "start", "--config", config, "--id", idem,
                           "--workflow", workflow, "--wait", str(wait)], input=task.encode(), capture_output=True)
    return done.returncode, json.loads(done.stdout)


def status(simon, run):
    return json.loads(subprocess.check_output([simon, "status", run]))


def settle(simon, run, want="awaiting_clarification"):
    for _ in range(100):
        if status(simon, run)["state"]["status"] == want:
            return
        time.sleep(0.2)
    raise AssertionError(f"{run} never reached {want}")


def check(simon, root):
    project = root / "project"
    shutil.copytree(HERE / "fixtures/clarification", project)
    for args in (["init", "-q"], ["add", "."], ["-c", "user.name=F", "-c", "user.email=f@example.invalid",
                                                 "commit", "-qm", "baseline"]):
        subprocess.run(["git", *args], cwd=project, check=True)
    template = project / "workflow.toml"
    digest = sha(template)
    store = root / "private" / "runs"
    config = root / "workspace.json"
    flows = {k: {"template": str(template), "project": str(project)} for k in ("clarify", "other")}
    config.write_text(json.dumps(dict(schema=1, chat=CHAT, simon=str(simon), storage=str(store), workflows=flows)))
    config.chmod(0o600)

    # Offline launches (no bridge is running): two tasks, with non-ASCII and shell-looking text.
    sentinel = root / "unexpected-shell-execution"
    task_a, task_b = f"Plan for «α» $(touch '{sentinel}'); `x`\n", "Second task"
    code, a = start(config, "id-a", "clarify", task_a)
    assert code == 0 and a["result"] == "started" and not a["replayed"], a
    cfg = workspace.load_config(config)
    def routed(idem, task, destination):
        return workspace.start(cfg, idem, "clarify", task.encode(), destination=destination)

    b = routed("id-b", task_b, "new")
    assert not b["replayed"] and a["launch"] != b["launch"]
    assert routed("id-b", task_b, "new")["replayed"]
    for destination, expected in [(CHAT, 3), (None, 3), ("current", 2), (["new"], 2)]:
        try:
            routed("id-b", task_b, destination)
        except workspace.Refused as error:
            assert error.code == expected, error
        else:
            raise AssertionError("accepted a changed or invalid destination")
    assert not sentinel.exists()
    for out, task in ((a, task_a), (b, task_b)):
        run = Path(out["run_dir"])
        settle(simon, run)
        contexts = {json.loads(p.read_text())["run_context"] for p in run.rglob("packet.json")}
        assert contexts == {task}, contexts
        assert oct((run.parent / "task.txt").stat().st_mode & 0o777) == "0o600"
    assert oct(store.stat().st_mode & 0o777) == "0o700"

    # A reconfigured workspace must not route older projects into the bound chat.
    for replacement in ({}, {"clarify": dict(flows["clarify"], project=str(root))},
                        {"clarify": dict(flows["clarify"], template=str(project / "other.toml"))}):
        found = {}
        Workspace(simon, dict(cfg, workflows=replacement)).discover(found)
        assert not found

    # Replay, conflict, and a race: one launch however many callers.
    code, again = start(config, "id-a", "clarify", task_a)
    assert code == 0 and again["replayed"] and again["run_dir"] == a["run_dir"]
    assert start(config, "id-a", "clarify", task_a + "!")[0] == 3
    assert start(config, "id-a", "other", task_a)[0] == 3
    assert start(config, "../x", "clarify", task_a)[0] == 2
    assert start(config, "id-c", "missing", task_a)[0] == 2
    racers = [subprocess.Popen([sys.executable, HERE / "workspace.py", "start", "--config", config, "--id", "id-race",
                                "--workflow", "clarify"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
              for _ in range(4)]
    for racer in racers:
        racer.stdin.write(b"race task")
        racer.stdin.close()
    outs = [json.loads(racer.stdout.read()) for racer in racers]
    assert all(racer.wait(timeout=10) == 0 for racer in racers)
    assert {o["run_dir"] for o in outs} == {outs[0]["run_dir"]} and sum(not o["replayed"] for o in outs) == 1, outs
    race_dir = Path(outs[0]["run_dir"])
    settle(simon, race_dir)
    assert len(list((race_dir.parent.parent).iterdir())) == 3  # a, b, race only

    # A failing Simon is recorded and replays the same failure; an uncertain record fails closed.
    failing = root / "failing.json"
    broken = root / "fails-on-run"
    broken.write_text(f'#!/bin/sh\n[ "$1" = run ] && exit 1\nexec "{simon}" "$@"\n')
    broken.chmod(0o755)
    failing.write_text(json.dumps(dict(schema=1, chat=CHAT, simon=str(broken), storage=str(root / "fstore"),
                                       workflows={"clarify": flows["clarify"]})))
    failing.chmod(0o600)
    first = start(failing, "f1", "clarify", "t")
    assert first[0] == 4 and first[1]["result"] == "failed" and start(failing, "f1", "clarify", "t") == first
    uncertain = next((root / "fstore/launches").iterdir())
    intent = uncertain / "launch.json"
    for damaged in ("{", "[]", '{"state":"started"}', None):
        if damaged is None:
            intent.unlink()
        else:
            intent.write_text(damaged)
        code, refusal = start(failing, "f1", "clarify", "t")
        assert code == 4 and refusal["result"] == "uncertain", refusal
        assert (intent.read_text() if intent.exists() else None) == damaged
    intent.write_text(json.dumps({"state": "launching"}))
    got = start(failing, "f1", "clarify", "t", wait=0)
    assert got[0] == 4 and got[1]["result"] == "uncertain" and "recovery" in got[1], got

    # Bridge: discovers the offline runs, routes by identity, and sees a launch made while it runs.
    command = [sys.executable, HERE / "bridge.py", "--workspace", config, "--chat", CHAT]
    bad = subprocess.run(command[:-1] + ["00000000-0000-0000-0000-000000000000"], stdin=subprocess.DEVNULL,
                         capture_output=True)
    assert bad.returncode == 2

    def receive(child, wait=20):
        if not select.select([child.stdout], [], [], wait)[0]:
            raise TimeoutError("no bridge message")
        return json.loads(child.stdout.readline())

    def collect(child, count):
        return [receive(child) for _ in range(count)]

    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0) as child:
        child.stdin.write(HELLO)
        first_msgs = collect(child, 6)  # started + question for each of a, b, race
        questions = {m["author"].split(" · ")[0]: m for m in first_msgs if m["kind"] == "question"}
        assert len(questions) == 3 and all(m["author"].startswith("clarify:id-") or "race" in m["author"]
                                           for m in questions.values()), first_msgs
        assert sum("Started" in m["text"] for m in first_msgs if m["kind"] == "event") == 3
        qa = questions["clarify:id-a"]
        assert all("thread" not in m and "destination" not in m and "thread_title" not in m
                   for m in first_msgs if "id-b" not in m["author"])
        qb = questions["clarify:id-b"]
        assert all(m["thread"] == b["launch"] and m["destination"] == "new" and m["thread_title"] == task_b
                   for m in first_msgs if "id-b" in m["author"])
        current = "12345678-0000-0000-0000-000000000000"
        late = routed("id-late", "  Late\tlaunch\nPrivate details", current)
        msgs = collect(child, 2)
        assert {m["kind"] for m in msgs} == {"event", "question"} and all("id-late" in m["author"] for m in msgs)
        assert all(m["thread"] == late["launch"] and m["destination"] == current
                   and m["thread_title"] == "Late launch" for m in msgs)
        assert msgs[0]["text"] == "Started · Late launch"
        answer = dict(type="answer", id=qa["id"], text="staging")
        child.stdin.write(json.dumps(answer).encode() + b"\n")
        assert receive(child) == dict(type="ack", id=qa["id"])
        pending = receive(child)
        assert "separate approval" in pending["text"] and "id-a" in pending["author"], pending
        child.stdin.close()
        assert child.wait(timeout=10) == 0
    settle(simon, a["run_dir"], "awaiting_approval")
    assert status(simon, b["run_dir"])["state"]["status"] == "awaiting_clarification"  # untouched

    # Restart: the unanswered questions return, the answered one is a pending approval, nothing is duplicated.
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0) as child:
        child.stdin.write(HELLO)
        again = collect(child, 4 + 4)  # (started + question|approval) for a, b, race, late
        assert sum(m["kind"] == "question" for m in again) == 3
        assert any("separate approval" in m["text"] for m in again)
        assert qb in again and all(m in again for m in msgs)
        child.stdin.write(json.dumps(dict(type="answer", id=qb["id"], text="test")).encode() + b"\n")
        assert receive(child) == dict(type="ack", id=qb["id"])
        settle(simon, b["run_dir"], "awaiting_approval")
        assert status(simon, late["run_dir"])["state"]["status"] == "awaiting_clarification"
        child.stdin.close()
        assert child.wait(timeout=10) == 0

    resumed = subprocess.run(command, input=HELLO, capture_output=True, check=True)
    after = [json.loads(line) for line in resumed.stdout.splitlines()]
    history = [m for m in after if m.get("thread") == b["launch"]]
    assert len(history) == 2 and history[0] in first_msgs
    assert history[1]["kind"] == "event" and "separate approval" in history[1]["text"]
    assert "immediately starts finish" in history[1]["text"]

    assert sha(template) == digest
    assert subprocess.run(["git", "status", "--porcelain"], cwd=project, capture_output=True, text=True).stdout == ""


if __name__ == "__main__":
    simon = Path(sys.argv[1]).resolve(strict=True)
    keep = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else None
    with tempfile.TemporaryDirectory() as temp:
        check(simon, Path(temp).resolve())
        if keep:
            shutil.copytree(temp, keep, symlinks=True, dirs_exist_ok=True)
    print("Workspace start, replay, conflict, race, fail-closed, discovery, routing and restart passed.")
