"""Clarification and approval across restarts, through the real bridge and panel. Run with:
    python3.13 test_restart.py /absolute/path/to/simon-says

Uses the clarification example in a temporary Git project. The question survives a bridge and panel
restart, a targeted reply resumes exactly once even when replayed, and the approval submitted from a
restarted panel is recorded exactly once. No provider or personal profile is used.
"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import workspace  # noqa: E402
from test_panel import CHAT, Panel, git_project, settle, start, write_config  # noqa: E402
from test_pilot import APP_ENV, Bridge  # noqa: E402


def check(simon, root):
    project = root / "projects" / "example"
    git_project(project)
    config = root / "workspace.json"
    write_config(config, simon, root / "private" / "runs", CHAT,
                 {"clarify": {"template": str(project / "workflow.toml"), "project": str(project)}})
    # A python3 shim on the configured tool path records the PATH each role actually receives.
    tools, log = root / "tools", root / "roles.log"
    tools.mkdir()
    shim = tools / "python3"
    shim.write_text(f'#!/bin/sh\necho "$PATH|$*" >> {log}\nexec /opt/homebrew/bin/python3 "$@"\n')
    shim.chmod(0o755)
    data = json.loads(config.read_text())
    config.write_text(json.dumps(dict(data, path=[str(tools)])))
    opts = ("--review-checkpoints",)
    bridge, panel = Bridge(sys.executable, config, simon), Panel(config, root / "projects", options=opts)
    try:
        launch = start(panel, "clarify", "Plan the environment")[1]["launch"]
        run = root / "private/runs/launches" / launch / "run"
        prefix = workspace.request_prefix(run.resolve())
        settle(panel, launch, "awaiting_clarification")
        for _ in range(100):
            bridge.pump()
            question = next((e for e in bridge.events if e.get("kind") == "question"), None)
            if question:
                break
        assert question and question["id"].startswith(prefix + "clr-")
        # Restart both helpers while the question is pending; nothing is lost or answered.
        panel.close()
        bridge.stop()
        bridge, panel = Bridge(sys.executable, config, simon), Panel(config, root / "projects", options=opts)
        for _ in range(100):
            bridge.pump()
            again = [e for e in bridge.events if e.get("id") == question["id"]]
            if again:
                break
        assert again and again[0]["text"] == question["text"]
        pending = settle(panel, launch, "awaiting_clarification")["decision"]
        assert pending["kind"] == "clarification" and prefix + pending["request"] == question["id"]
        # The reply is explicit and targeted. A replay must not dispatch twice.
        reply = json.dumps(dict(type="answer", id=question["id"], text="staging")).encode() + b"\n"
        bridge.proc.stdin.write(reply)
        for _ in range(100):
            bridge.pump()
            if any(e.get("type") == "ack" and e["id"] == question["id"] for e in bridge.events):
                break
        else:
            raise AssertionError("reply never acknowledged")
        settle(panel, launch, "awaiting_approval")
        bridge.proc.stdin.write(reply)
        # Restart the panel while approval is pending, then approve from the new process.
        panel.close()
        panel = Panel(config, root / "projects", options=opts)
        decision = settle(panel, launch, "awaiting_approval")["decision"]
        assert decision["kind"] == "approval" and decision["review"]
        code, patch = panel.post("/api/review", {"launch": launch, "id": decision["review"]})
        assert code == 200 and "staging" in patch["patch"]
        payload = {"launch": launch, "id": decision["review"], **{k: patch[k] for k in ("commit", "base", "digest", "patch_id")}}
        assert panel.post("/api/approve", payload)[0] == 202
        assert panel.post("/api/approve", payload)[0] == 409
        settle(panel, launch, "complete", 300)
        events = [json.loads(l) for l in (run / "events.jsonl").read_text().splitlines()]
        kinds = [e.get("event") for e in events]
        assert kinds.count("clarification_answered") == 1, kinds
        state = json.loads(subprocess.check_output([simon, "status", run]))["state"]
        assert len(state["approvals"]) == 1 and state["status"] == "complete"
        assert bridge.until("Run complete.", prefix)
        # Launch, the bridge's answer-driven resume and the panel's approval continuation all got the tool path.
        lines = log.read_text().splitlines()
        roles = [l.rsplit(" ", 1)[-1] for l in lines]
        assert roles == ["planner", "planner", "checker", "finisher"], roles
        assert all(l.startswith(str(tools) + ":") for l in lines), lines
        print("Question and approval across bridge and panel restarts passed")
    finally:
        panel.close()
        bridge.stop()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(sys.argv[1]).resolve(strict=True), Path(tmp).resolve())
