"""Provider-free Magic pilot proof through the real panel and bridge. Run with:
    python3.13 test_pilot.py SIMON TOOLS_DIR HANDOFF_PROJECTS REPORT_TOOL [KEEP_ROOT]

SIMON is the absolute simon-says binary, TOOLS_DIR the directory holding magic-offline, HANDOFF_PROJECTS
the folder of clean Git case projects, REPORT_TOOL the external workflow’s research.py. Everything runs in a new isolated root (KEEP_ROOT if given, else a
temporary directory). Only offline fixture roles run; no provider, network or personal profile is used.
"""
import json
import os
import shutil
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import install_pilot  # noqa: E402
import workspace  # noqa: E402
from test_panel import CHAT, Panel, settle, start  # noqa: E402

APP_ENV = {"PATH": "/usr/bin:/bin", "HOME": tempfile.gettempdir()}  # what the chat app gives its helpers


class Bridge:
    def __init__(self, python, config, simon):
        self.proc = subprocess.Popen([python, "-B", HERE / "bridge.py", "--workspace", config, "--chat", CHAT],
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

    def until(self, text, prefix, tries=150):
        for _ in range(tries):
            self.pump()
            for event in self.events:
                if event["id"].startswith(prefix) and event.get("text", "").startswith(text):
                    return event
        raise AssertionError(f"no bridge event {text!r} for {prefix}: {self.events[-3:]}")

    def stop(self):
        self.proc.stdin.close()
        self.proc.wait(timeout=10)


def cli(simon, config, *args, check=True):
    return subprocess.run([simon, *map(str, args)], capture_output=True, text=True, check=check,
                          env=workspace.child_env(config) or None)


def trace(simon, config, run):
    return json.loads(cli(simon, config, "trace", run, "--json").stdout)


def git_show(run, commit, name):
    return subprocess.check_output(["git", "-C", run / "worktree", "show", f"{commit}:{name}"])


def launch(panel, case, task):
    _, got = start(panel, "magic-" + case, task)
    assert got["result"] == "started", got
    return got["launch"]


def check_children(simon, config, panel, name, run, expect_status):
    detail = panel.get(f"/api/run?launch={name}")[1]
    rows = {c["name"]: c for c in detail["children"]}
    assert set(rows) == {"answer", "maintenance"}, rows.keys()
    parent = trace(simon, config, run)
    coordinator = next(a for a in parent["actions"] if a["role"] == "coordinator")
    base = coordinator["baseline_commit"]
    for branch, row in rows.items():
        child = trace(simon, config, run / "branches" / branch)
        assert row["baseline"] == base == row["baseline"], (branch, row["baseline"], base)
        assert row["owner"] == coordinator["action_id"]
        assert json.loads((run / "branches" / branch / "state.json").read_text())["worktree"]["baseline"] == base
        assert [a["id"] for a in row["actions"]] == [a["action_id"] for a in child["actions"]]
        assert all(a["ref"] == f"branches/{branch}/{a['id']}" for a in row["actions"])
    assert len({a["ref"] for r in rows.values() for a in r["actions"]}) == sum(len(r["actions"]) for r in rows.values())
    assert rows["answer"]["status"] == "complete" and rows["maintenance"]["status"] == expect_status, rows
    return detail, rows


def check_report(simon, config, detail, run, source, ):
    report = detail["report"]
    assert report and report["source"] == source, report and report["source"]
    owner = run if source == "run" else run / source
    state = json.loads((owner / "state.json").read_text())["state"]
    assert report["commit"] == state["accepted_commit"], "report is not the accepted checkpoint"
    exact = git_show(run, report["commit"], "research.md").decode()
    assert report["text"].strip() == exact.strip() and report["text"].startswith("#"), report["text"][:80]
    assert report["publication"] == "matches", report["publication"]
    return report


def check(simon, tools, projects, root, report_tool):
    python = sys.executable
    config = install_pilot.install(root, simon, tools, projects, ["clean", "low", "post_failure", "recover", "persistent"], CHAT)
    storage = root / "storage" / "runs"
    cfg = workspace.load_config(config)
    for bad in ({"path": ["/usr/bin/../bin"]}, {"path": ["relative"]}, {"path": []}):
        try:
            workspace.trusted_path(bad["path"])
            raise AssertionError(bad)
        except workspace.Refused:
            pass
    assert workspace.child_env({}) is None  # nonlab workspaces keep their environment

    bridge = Bridge(python, config, simon)
    panel = Panel(config, root / "projects", options=("--review-checkpoints",))
    assert panel.first["type"] == "ready", panel.first
    runs = {}
    try:
        flows = {w["key"] for w in panel.get("/api/state")[1]["workflows"]}
        assert flows == {f"magic-{c}" for c in ("clean", "low", "post_failure", "recover", "persistent")}, flows
        for case in ("clean", "low", "recover", "persistent"):
            runs[case] = launch(panel, case, f"Pilot {case}: should both targets stay?")
        # Tools reach Simon's commands only through the config: the launching panel has no magic-offline on PATH.
        assert "magic-offline" not in subprocess.run(["/usr/bin/which", "magic-offline"], capture_output=True,
                                                     text=True, env=APP_ENV).stdout

        # Completed Magic studies: clean (no branches), 2% error (answer + maintenance branches), recovered.
        clean = settle(panel, runs["clean"], "complete", 600)
        run = storage / "launches" / runs["clean"] / "run"
        assert not clean.get("children")
        check_report(simon, cfg, clean, run, "run")
        low = settle(panel, runs["low"], "complete", 600)
        run = storage / "launches" / runs["low"] / "run"
        low, rows = check_children(simon, cfg, panel, runs["low"], run, "complete")
        check_report(simon, cfg, low, run, "run")
        assert [o["name"] for o in low["report"]["others"]] == ["answer", "maintenance"]
        recover = settle(panel, runs["recover"], "complete", 600)
        run = storage / "launches" / runs["recover"] / "run"
        roles = [a["role"] for a in recover["actions"]]
        assert "fixer" in roles and roles.count("simulate") == 2, roles
        assert any(a["route"] == "excessive" for a in recover["actions"]), "retry route not recorded"
        check_report(simon, cfg, recover, run, "run")

        # Persistent excess stops with Simon's own reason and recovery step; no report is invented.
        stopped = settle(panel, runs["persistent"], "stopped", 600)
        dec = stopped["decision"]
        assert dec["kind"] == "stopped" and "no unblocker configured" in dec["text"] and "Still above threshold" in dec["text"], dec
        assert "reset" in dec["hint"], dec
        assert stopped["report"] is None

        # Maintenance cancelled while the answer branch finishes: the report stays visible from the answer
        # child's accepted checkpoint although the parent is stopped.
        runs["post_failure"] = launch(panel, "post_failure", "Pilot post_failure: should both targets stay?")
        run = storage / "launches" / runs["post_failure"] / "run"
        maintenance = run / "branches/maintenance"
        for _ in range(600):
            if (maintenance / "actions/action-0/process.json").is_file():
                cli(simon, cfg, "cancel", maintenance, "--expected-action", "action-0", check=False)
                break
            time.sleep(0.1)
        else:
            raise AssertionError("maintenance never started")
        seen = None
        for _ in range(600):
            detail = panel.get(f"/api/run?launch={runs['post_failure']}")[1]
            if detail.get("report") and detail["run"]["status"] != "complete":
                seen = detail
                break
            time.sleep(0.2)
        assert seen, "answer report never became visible"
        assert seen["report"]["source"] == "branches/answer", seen["report"]["source"]
        accepted = json.loads((run / "branches/answer/state.json").read_text())["state"]["accepted_commit"]
        assert seen["report"]["commit"] == accepted
        stopped = settle(panel, runs["post_failure"], "stopped", 600)
        detail, rows = check_children(simon, cfg, panel, runs["post_failure"], run, "stopped")
        assert "cancelled by operator" in rows["maintenance"]["stop_reason"], rows["maintenance"]["stop_reason"]
        assert stopped["report"]["source"] == "branches/answer" and stopped["report"]["others"][0]["status"] == "stopped"
        assert "maintenance" in json.dumps(stopped["report"]["others"])
        publication = run / "branches/answer/publication/research.md"
        stamp = publication.stat().st_ino
        # Magic's own byte verifier agrees with the panel: same file, same bytes, maintenance on stderr.
        ours = subprocess.run([sys.executable, "-B", report_tool, "report", run],
                              capture_output=True, text=True, env={**(workspace.child_env(cfg)), "PATH": f"{tools}:{simon.parent}:/usr/bin:/bin"})
        assert ours.returncode == 0 and Path(ours.stdout.strip()) == publication, ours
        assert "Maintenance:" in ours.stderr and "cancelled" in ours.stderr, ours.stderr
        assert publication.read_text().strip() == stopped["report"]["text"].strip()

        # Restart and recover from the CLI: the answer is not republished and the same checkpoint remains.
        panel.close()
        for scope in (maintenance, run):
            cli(simon, cfg, "reset", scope, "--acknowledge-external-effects")
            cli(simon, cfg, "resume", scope)
        panel = Panel(config, root / "projects", options=("--review-checkpoints",))
        done = settle(panel, runs["post_failure"], "complete", 600)
        assert json.loads((run / "branches/answer/state.json").read_text())["state"]["accepted_commit"] == accepted
        assert publication.stat().st_ino == stamp
        log = subprocess.check_output(["git", "-C", run / "worktree", "log", "--format=%s", accepted]).decode().splitlines()
        assert log.count("Published research") == 1, log
        assert done["report"]["source"] == "run" and done["report"]["publication"] == "matches"

        # Uncancelled post_failure: maintenance "completes" but its own checkpoint records the failed repair.
        failing = launch(panel, "post_failure", "Pilot post_failure again")
        run = storage / "launches" / failing / "run"
        done = settle(panel, failing, "complete", 600)
        answer = run / "branches/answer/publication/research.md"
        ours = subprocess.run([sys.executable, "-B", report_tool, "report", run],
                              capture_output=True, text=True, env={**workspace.child_env(cfg), "PATH": f"{tools}:{simon.parent}:/usr/bin:/bin"})
        assert ours.returncode == 0 and Path(ours.stdout.strip()) == answer and "Maintenance: failed: failed replay" in ours.stderr, ours
        assert done["report"]["source"] == "run" and done["report"]["publication"] == "matches"
        others = {o["name"]: o for o in done["report"]["others"]}
        assert others["maintenance"]["reason"] == "failed: failed replay", others
        runs["post_failure_2"] = failing

        # A publication that is a symlink or FIFO is never followed or blocked on; the checkpoint text still shows.
        for kind in ("symlink", "fifo"):
            backup = answer.with_name("research.keep")
            answer.rename(backup)
            try:
                if kind == "symlink":
                    answer.symlink_to(backup)
                else:
                    os.mkfifo(answer)
                got = panel.get(f"/api/run?launch={failing}")[1]["report"]
                assert got["publication"] == "unreadable" and got["text"].startswith("#"), (kind, got["publication"])
            finally:
                answer.unlink()
                backup.rename(answer)
        assert panel.get(f"/api/run?launch={failing}")[1]["report"]["publication"] == "matches"

        # Bridge: one run-scoped event per terminal state, distinct per run, same IDs after a restart.
        def prefix(name):
            return workspace.request_prefix((storage / "launches" / name / "run").resolve())

        for case, name in runs.items():
            bridge.until("Started workflow", prefix(name))
            if case in ("persistent", "post_failure"):
                bridge.until("Run stopped.", prefix(name))
            else:
                bridge.until("Run complete.", prefix(name))
        first = {(e["id"], e["text"]) for e in bridge.events}
        assert len({i for i, _ in first}) == len(first)
        # A stopped run is not polled again: the recovery needs a bridge reconnect to be reported.
        bridge.pump(2)
        assert not any(e["text"] == "Run complete." and e["id"].startswith(prefix(runs["post_failure"]))
                       for e in bridge.events)
        bridge.stop()
        bridge = Bridge(python, config, simon)
        bridge.until("Run complete.", prefix(runs["post_failure"]))
        bridge.pump(3)
        again = {(e["id"], e["text"]) for e in bridge.events}
        unchanged = {pair for pair in first if not pair[0].startswith(prefix(runs["post_failure"]) + "5")}
        assert unchanged <= again, unchanged - again  # replayed with identical IDs, never duplicated
        assert len(bridge.events) == len(again)
        # Helpers resolve tools exactly as launch does, and only when the config asks for it.
        from bridge import Workspace
        found = {}
        Workspace(Path(simon), cfg).discover(found)
        assert len(found) == len(runs) and all(r.env["PATH"].startswith(str(tools)) for r in found.values())
        # CLI stays usable beside the panel.
        assert cli(simon, cfg, "status", storage / "launches" / runs["low"] / "run").returncode == 0
        # A research.md that predates the run is never reported as its result (Magic itself refuses such a project,
        # so use a hand-made checkpoint pair).
        import simon_ui
        simon_ui.load(simon)
        import panel_runs
        scratch = root / "stale"
        (scratch / "worktree").mkdir(parents=True)
        def git(*args):
            return subprocess.run(["git", "-c", "user.name=F", "-c", "user.email=f@example.invalid", *args],
                                  cwd=scratch / "worktree", check=True, capture_output=True, text=True).stdout.strip()
        git("init", "-q")
        (scratch / "worktree/research.md").write_text("# old\n")
        git("add", "."); git("commit", "-qm", "base")
        base = git("rev-parse", "HEAD")
        git("commit", "-qm", "unrelated", "--allow-empty")
        same = git("rev-parse", "HEAD")
        view = panel_runs.Panel(cfg, (root / "projects").resolve(), str(config))
        assert view.report(scratch, {"accepted_commit": same}, [], "complete", base) is None
        (scratch / "worktree/research.md").write_text("# new\n")
        git("commit", "-qam", "result")
        new = view.report(scratch, {"accepted_commit": git("rev-parse", "HEAD")}, [], "complete", base)
        assert new and new["text"] == "# new\n" and new["publication"] == "none", new
        print("Magic pilot launch, branches, report, stop, restart and recovery passed")
        print(json.dumps({"root": str(root), "workspace": str(config), "launches": runs}))
    finally:
        panel.close()
        bridge.stop()


if __name__ == "__main__":
    simon, tools, projects, report_tool = (Path(a).resolve(strict=True) for a in sys.argv[1:5])
    if len(sys.argv) > 5:
        check(simon, tools, projects, Path(sys.argv[5]), report_tool)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            check(simon, tools, projects, Path(tmp).resolve() / "pilot", report_tool)
