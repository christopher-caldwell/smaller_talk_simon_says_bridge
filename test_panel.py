"""Offline workspace-panel proof. Run with:
    python3.13 test_panel.py /absolute/path/to/simon-says

Uses temporary clean Git projects and the clarification example's command roles. No provider,
network, host database or personal profile is touched.
"""
import concurrent.futures
import http.client
import json
import os
from pathlib import Path
import re
import select
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch as mock_patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import configure  # noqa: E402
import workspace  # noqa: E402

CHAT = "6f1d6c0e-0000-0000-0000-000000000000"
OTHER_CHAT = "7a1d6c0e-0000-0000-0000-000000000001"
ENV = {"HOME": tempfile.gettempdir(), "PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin", "LANG": "en_US.UTF-8"}


def git_project(path):
    shutil.copytree(HERE / "fixtures/clarification", path)
    for args in (["init", "-q"], ["add", "."], ["-c", "user.name=F", "-c", "user.email=f@example.invalid",
                                                 "commit", "-qm", "baseline"]):
        subprocess.run(["git", *args], cwd=path, check=True, capture_output=True)


def write_config(path, simon, storage, chat, flows):
    path.write_text(json.dumps(dict(schema=1, chat=chat, simon=str(simon), storage=str(storage), workflows=flows)))
    path.chmod(0o600)


class Client:
    def req(self, method, path, headers, body=None, host=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        conn.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        for k, v in {"Host": host or f"127.0.0.1:{self.port}", **headers}.items():
            conn.putheader(k, v)
        if body is not None:
            conn.putheader("Content-Length", str(len(body)))
        conn.endheaders(body)
        resp = conn.getresponse()
        data = resp.read()
        heads = {k.lower(): v for k, v in resp.getheaders()}
        conn.close()
        return resp.status, heads, data

    def get(self, path):
        s, h, b = self.req("GET", path, {"X-Panel-Secret": self.secret})
        return s, json.loads(b)

    def post(self, path, payload, origin="default", secret="default"):
        headers = {"Content-Type": "application/json"}
        if origin == "default":
            origin = f"http://127.0.0.1:{self.port}"
        if origin:
            headers["Origin"] = origin
        if secret:
            headers["X-Panel-Secret"] = self.secret if secret == "default" else secret
        s, h, b = self.req("POST", path, headers, json.dumps(payload).encode())
        return s, json.loads(b)


class Panel(Client):
    def __init__(self, config, root, opened=None, options=(), **context):
        self.proc = subprocess.Popen([sys.executable, "-B", HERE / "panel.py", "--workspace", config,
                                      "--project-root", root, *options], cwd=HERE, env=ENV, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.send({"type": "open", "protocol": 1, "project": str(opened or root), **context})
        self.first = self.read()
        if self.first["type"] != "ready":
            return
        self.port = int(re.fullmatch(r"http://127\.0\.0\.1:(\d+)/", self.first["url"]).group(1))
        page = self.req("GET", "/", {})[2].decode()
        self.secret = re.search(r'name="panel-secret" content="([0-9a-f]{64})"', page).group(1)

    def send(self, obj):
        self.proc.stdin.write((json.dumps(obj) + "\n").encode())
        self.proc.stdin.flush()

    def read(self, wait=15):
        if not select.select([self.proc.stdout], [], [], wait)[0]:
            return None
        line = self.proc.stdout.readline()
        return json.loads(line) if line else None

    def stdout_idle(self, wait=0.7):
        return not select.select([self.proc.stdout], [], [], wait)[0]

    def close(self, wait=4):
        self.proc.stdin.close()
        started = time.time()
        code = self.proc.wait(timeout=wait)
        self.proc.stdout.close()
        self.proc.stderr.close()
        return code, time.time() - started


def check_standalone(simon, observed):
    run = Path(observed["run_dir"])
    before = (run / "state.json").read_bytes()
    with subprocess.Popen([simon, "ui", "--no-open", run], stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, text=True) as proc:
        try:
            client = Client()
            url = proc.stdout.readline().strip()
            port, client.secret = re.fullmatch(r"http://127\.0\.0\.1:(\d+)/#([0-9a-f]{64})", url).groups()
            client.port = int(port)
            assert client.secret.encode() not in client.req("GET", "/", {})[2]
            assert client.req("GET", "/api/runs", {})[0] == 403
            assert client.req("GET", "/api/state", {"X-Panel-Secret": client.secret}, host="evil.example")[0] == 403
            state = client.get("/api/state")[1]
            assert state == {"standalone": True, "single": observed["launch"]["launch"]}
            status, detail = client.get("/api/run?launch=" + state["single"])
            assert status == 200 and detail["readonly"]
            for key in ("steps", "run", "actions", "graph", "decision", "path_rev", "report"):
                assert detail[key] == observed[key], key
            assert client.get("/api/run?launch=../../other")[0] == 404
            for route in ("start", "draft", "chat", "approve", "answer", "resume"):
                assert client.post("/api/" + route, {"launch": state["single"]})[0] == 403
        finally:
            proc.terminate()
    assert (run / "state.json").read_bytes() == before


def settle(panel, launch, want, tries=100):
    for _ in range(tries):
        s, d = panel.get(f"/api/run?launch={launch}")
        if s == 200 and d.get("run", {}).get("status") == want:
            return d
        time.sleep(0.2)
    raise AssertionError(f"{launch} never reached {want}: {d}")


def start(panel, flow, task, attempt=None):
    attempt = attempt or panel.post("/api/attempt", {})[1]["id"]
    s, r = panel.post("/api/start", {"attempt": attempt, "workflow": flow, "task": task})
    assert s == 200, (s, r)
    return attempt, r


def launch_dirs(storage):
    base = storage / "launches"
    return sorted(p.name for p in base.iterdir()) if base.exists() else []


def check_first_use(simon, root):
    host, data = root / "Book Club", root / "Private data"
    host.mkdir()
    options = ("--data", data, "--simon", simon, "--chat", CHAT)
    panel = Panel("", host, options=options, focus=0, threads=[], chat=CHAT)
    try:
        info = panel.get("/api/state")[1]
        assert info["automatic"] and info["workflows"][0]["example"] and not data.exists()
        key = panel.post("/api/attempt", {})[1]["id"]
        r = panel.post("/api/start", dict(attempt=key, workflow=workspace.EXAMPLE,
                                          task="Example", focus=0, chat="new"))[1]
        assert r["result"] == "started", r
        completed = settle(panel, r["launch"], "complete")
        folder = Path(completed["run_dir"])
        assert folder.is_relative_to(data)
        result = json.loads((folder / "worktree/fanout.json").read_text())
        assert len(result["members"]) == 3 and result["exchanges"]["unresolved"] == 0
        assert json.loads((folder.parent / "request.json").read_text())["destination"] == "new"
        assert not list(host.iterdir())
    finally:
        panel.close()

    git_project(host / "First meeting")
    (host / "Alias").symlink_to(host / "First meeting")
    (host / "workspace.json").write_text("ignore this project-supplied config")
    reopened = Panel("", host, options=options)
    try:
        flows = reopened.get("/api/state")[1]["workflows"]
        assert [f["label"] for f in flows] == ["First meeting", "Three-worker example"]
        assert reopened.get("/api/runs")[1]["runs"][0]["launch"] == r["launch"]
        _, started = start(reopened, flows[0]["key"], "Choose a target")
        settle(reopened, started["launch"], "awaiting_clarification")
    finally:
        reopened.close()


def check(simon, root):
    host = root / "host"
    a, b, outside = host / "a", host / "b", root / "elsewhere"
    host.mkdir()
    for p in (a, b, outside):
        git_project(p)
        storage = root / "private" / "runs"
    flows = {"clarify": {"template": str(a / "workflow.toml"), "project": str(a)},
             "other": {"template": str(b / "workflow.toml"), "project": str(b)},
             "outside": {"template": str(outside / "workflow.toml"), "project": str(outside)}}
    config = root / "workspace.json"
    write_config(config, simon, storage, CHAT, flows)
    digest = subprocess.run(["shasum", "-a", "256", a / "workflow.toml"], capture_output=True, text=True).stdout

    # Installing twice is safe. A different existing binding must not be overwritten.
    profile = root / "profile"
    profile.mkdir()
    setup = root / "setup.json"
    write_config(setup, simon, storage, CHAT, {"clarify": flows["clarify"]})
    for _ in range(2):
        configure.configure(setup, host, profile, "Inbox", True)
    binding = profile / "chat-extension.json"
    assert workspace.read_json(binding)["chat"] == CHAT and workspace.read_json(binding)["panel"] == "simon"
    assert "share_thread_history" not in workspace.read_json(binding)
    sharing = root / "sharing"
    sharing.mkdir()
    configure.configure(setup, host, sharing, "Inbox", True, share_thread_history=True)
    assert workspace.read_json(sharing / "chat-extension.json")["share_thread_history"] is True
    manifest = workspace.read_json(profile / "panels/simon.json")
    assert "--review-checkpoints" in manifest["args"] and str(setup) in manifest["args"]
    # A failure writing the second file must not leave a live, unpaired chat helper.
    partial = root / "partial"
    partial.mkdir()
    write_json = json.dump
    def fail_second(manifest, stream, **kwargs):
        if manifest["id"] == "simon":
            raise OSError("simulated write failure")
        return write_json(manifest, stream, **kwargs)
    with mock_patch.object(configure.json, "dump", fail_second):
        try:
            configure.configure(setup, host, partial, "Inbox", True)
            raise AssertionError("Expected a failed setup")
        except OSError:
            assert not (partial / "chat-extension.json").exists()
            assert not (partial / "panels/simon.json").exists()
    binding.write_text("{}")
    try:
        configure.configure(setup, host, profile, "Inbox", True)
        raise AssertionError("Replaced existing binding")
    except ValueError:
        assert binding.read_text() == "{}"

    # --- mismatch and canonical equality; nothing launches or is created ---
    wrong = Panel(config, host, opened=outside)
    assert wrong.first["type"] == "error" and "Wrong folder" in wrong.first["text"], wrong.first
    assert wrong.proc.wait(timeout=5) == 2 and not storage.exists()
    link = root / "host-link"
    link.symlink_to(host)
    via_link = Panel(config, host, opened=link)  # canonical equality, not string equality
    assert via_link.first["type"] == "ready"
    via_link.close()
    assert not storage.exists()
    bad_root = Panel(config, root / "nowhere")
    assert bad_root.first["type"] == "error"
    bad_root.proc.wait(timeout=5)

    panel = Panel(config, host)
    assert panel.first["type"] == "ready"
    try:
        # --- transport trust ---
        s, h, body = panel.req("GET", "/", {})
        assert s == 200 and "default-src 'none'" in h["content-security-policy"] and "access-control-allow-origin" not in h
        assert not re.search(rb"https?://", body), "remote asset"
        import simon_ui
        assets = simon_ui.load(simon).ASSETS
        for asset, content in assets.items():
            if asset != "index.html":
                assert panel.req("GET", "/" + asset, {})[2] == content
        js = "\n".join(content.decode() for name, content in assets.items() if name.endswith(".js"))
        assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(|new Function", js)
        assert panel.req("GET", "/", {}, host="localhost:%d" % panel.port)[0] == 403
        assert panel.req("GET", "/api/state", {}, host="evil.example")[0] == 403
        assert panel.req("GET", "/api/state", {})[0] == 403  # no secret
        assert panel.req("GET", "/api/state", {"X-Panel-Secret": "0" * 64})[0] == 403
        assert panel.req("GET", "/api/state", {"X-Panel-Secret": panel.secret, "Origin": "http://evil.example"})[0] == 403
        assert panel.post("/api/attempt", {}, origin=None)[0] == 403
        assert panel.post("/api/attempt", {}, origin="http://evil.example")[0] == 403
        assert panel.post("/api/attempt", {}, secret=None)[0] == 403
        assert panel.req("GET", "/etc/passwd", {})[0] == 404
        assert panel.req("OPTIONS", "/api/state", {})[0] in (501, 404, 403)

        # --- opened idle: identity visible, only in-root workflows, no launch by default ---
        s, info = panel.get("/api/state")
        assert info["chat"] == CHAT and info["root"] == str(host.resolve()) and info["workspace"] == "host"
        assert [f["key"] for f in info["workflows"]] == ["clarify", "other"], info
        assert {f["project_rel"] for f in info["workflows"]} == {"a", "b"} and info["workflows"][0]["name"] == "clarification"
        assert panel.get("/api/runs")[1]["runs"] == [] and launch_dirs(storage) == []
        assert panel.stdout_idle(), "unrequested host output"

        # --- start: attempts are server-issued; unknown workflow/attempt refused; text preserved ---
        task = "Plan for «α» $(touch /tmp/never) `x`\n  indented\n"
        assert panel.post("/api/start", {"attempt": "panel-" + "0" * 32, "workflow": "clarify", "task": task})[1]["result"] == "invalid"
        assert start(panel, "outside", task)[1]["result"] == "invalid"
        assert panel.post("/api/start", {"attempt": "../x", "workflow": "clarify", "task": task})[0] == 400
        assert start(panel, "clarify", "   \n")[1]["result"] == "invalid"
        assert launch_dirs(storage) == []
        attempt, got = start(panel, "clarify", task)
        assert got["result"] == "started" and not got["replayed"], got
        launch = got["launch"]
        d = settle(panel, launch, "awaiting_clarification")
        contexts = {json.loads(p.read_text())["run_context"] for p in (storage / "launches" / launch / "run").rglob("packet.json")}
        assert contexts == {task}, contexts

        # Explicit observation is read-only even for a launch that exists in this workspace.
        observer = Panel(config, host, options=("--observe", "Example=" + str(storage / "launches" / launch / "run")))
        try:
            rows = observer.get("/api/runs")[1]["runs"]
            view = next(r for r in rows if r.get("readonly"))
            observed = observer.get("/api/run?launch=" + view["launch"])[1]
            assert observed["readonly"] and observed["steps"] == d["steps"]
            assert observed["graph"]["start"] == "plan/worker"
            check_standalone(simon, observed)
            for command in ("check", "approve", "draft", "step", "chat"):
                assert observer.post("/api/" + command, {"launch": view["launch"]})[0] == 403
        finally:
            observer.close()

        # --- duplicate prevention: same attempt, concurrent clicks, different input ---
        again = start(panel, "clarify", task, attempt)[1]
        assert again["result"] == "started" and again["replayed"] and again["launch"] == launch
        fresh = panel.post("/api/attempt", {})[1]["id"]
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            outs = list(pool.map(lambda _: start(panel, "other", "Race task", fresh)[1], range(4)))
        assert {o["launch"] for o in outs} == {outs[0]["launch"]} and sum(not o["replayed"] for o in outs) == 1, outs
        assert start(panel, "other", "Different task", fresh)[1]["result"] == "conflict"
        assert start(panel, "clarify", task, fresh)[1]["result"] == "conflict"
        assert len(launch_dirs(storage)) == 2

        # --- decision, outcome versus applied transition, stable identity ---
        assert d["decision"]["kind"] == "clarification" and "environment" in d["decision"]["text"]
        for _ in range(50):  # the question is visible slightly before the controller records its applied step
            if d["actions"][0]["applied"]:
                break
            time.sleep(0.2)
            d = panel.get(f"/api/run?launch={launch}")[1]
        first = d["actions"][0]
        assert first["id"] == "action-0" and first["outcome"] == "clarify" and first["role"] == "planner"
        assert first["applied"]["status"] == "awaiting_clarification" and first["applied"]["transition"] is None
        run_dir = storage / "launches" / launch / "run"
        status = json.loads(subprocess.check_output([simon, "status", run_dir]))
        req = status["state"]["pending_clarification"]["request_id"]
        assert [step["label"] for step in d["steps"]] == ["plan", "Review", "Approval", "finish", "Complete"]
        assert d["steps"][0]["state"] == "current"
        select = dict(launch=launch, index=2, rev=d["path_rev"])
        assert panel.post("/api/step", select)[0] == 200
        chip = panel.read()
        assert chip["type"] == "draft" and "prompt" not in chip
        assert "Step 3 · Approval (future)" in chip["text"] and "Current position: step 1" in chip["text"]
        assert panel.post("/api/step", dict(select, index=-1))[0] == 409
        paired = Panel(config, host, chat=OTHER_CHAT, chat_title="Existing conversation", threads=[], focus=0)
        try:
            info = paired.get("/api/state")[1]
            assert info["can_route"] and info["saved"] and info["current_title"] == "Existing conversation"
            assert paired.post("/api/chat", {"focus": 0, "launch": launch, "request": "old"})[0] == 409
            assert paired.post("/api/chat", {"focus": 0, "launch": launch, "request": req})[0] == 200
            msg = paired.read()
            assert msg["type"] == "open_thread" and msg["thread"] == "inbox" and msg["request"].endswith("." + req)
            # The browser can choose only the current or a fresh chat, never an arbitrary ID.
            key = paired.post("/api/attempt", {})[1]["id"]
            assert paired.post("/api/start", dict(workflow="clarify", task=task, attempt=key, chat=CHAT, focus=0))[1]["result"] == "invalid"
            assert paired.first["scope"] == "project"
            paired.send(dict(type="focus", focus=1, chat=CHAT, chat_title="Changed"))
            for _ in range(50):
                if paired.get("/api/focus")[1]["focus"] == 1:
                    break
                time.sleep(.02)
            assert paired.get("/api/focus")[1]["current_title"] == "Changed"
            assert paired.post("/api/chat", {"focus": 0, "launch": launch, "request": req})[0] == 409
        finally:
            paired.close()
        # Same action identifier and role in another run must never authorize a stale selection.
        second = outs[0]["launch"]
        settle(panel, second, "awaiting_clarification")
        assert panel.post("/api/draft", {"launch": second, "action": "action-0", "rev": first["rev"]})[0] == 409

        # --- draft is explicit, bounded, immutable-by-revision and carries no task or raw logs ---
        assert panel.stdout_idle()
        s, r = panel.post("/api/draft", {"launch": launch, "action": "action-0", "rev": "0" * 16})
        assert s == 409 and panel.stdout_idle()
        s, r = panel.post("/api/draft", {"launch": launch, "action": "action-9", "rev": first["rev"]})
        assert s == 404 and panel.stdout_idle()
        s, r = panel.post("/api/draft", {"launch": launch, "action": "action-0", "rev": first["rev"]})
        assert s == 200 and r["ok"]
        msg = panel.read()
        assert msg["type"] == "draft" and msg["title"].startswith("Simon · clarify · action-0")
        assert len(msg["text"].encode()) <= 8192 and "action-0" in msg["text"] and "clarify" in msg["text"]
        assert "«α»" not in msg["text"] and "stdout" not in msg["text"].lower()
        assert panel.stdout_idle(), "a draft must be one explicit message"

        # --- answer through the CLI (the panel has no such control), then see applied progression ---
        subprocess.run([simon, "answer", run_dir, "--request", req, "--stdin"], input=b"staging", check=True, capture_output=True)
        subprocess.run([simon, "resume", run_dir], check=True, capture_output=True)
        d = settle(panel, launch, "awaiting_approval")
        assert [x["id"] for x in d["actions"]] == ["action-0", "action-1", "action-2"]
        assert d["actions"][0]["rev"] == first["rev"], "an earlier action's identity drifted"
        assert panel.post("/api/step", select)[0] == 409
        assert d["decision"]["kind"] == "approval" and "approve" in d["decision"]["hint"].lower()
        assert [x["outcome"] for x in d["actions"]] == ["clarify", "complete", "pass"]
        assert panel.post("/api/draft", {"launch": launch, "action": "action-0", "rev": first["rev"]})[0] == 200
        assert panel.read()["title"].endswith("planner")
        for route in ("/api/approve", "/api/answer", "/api/cancel", "/api/resume"):
            assert panel.post(route, {})[0] == 404, route
        assert "review" not in d["decision"]
        assert d["launch"]["title"].startswith("Plan for «α»")
        reviewer = Panel(config, host, options=("--review-checkpoints", "--inbox-name", "Workflow inbox"))
        try:
            assert reviewer.get("/api/state")[1]["inbox"] == "Workflow inbox"
            pending = settle(reviewer, launch, "awaiting_approval")["decision"]["review"]
            query = {"launch": launch, "id": pending}
            assert reviewer.post("/api/review", dict(query, launch=second))[0] == 409
            code, patch = reviewer.post("/api/review", query)
            assert code == 200 and "plan.json" in patch["patch"] and "staging" in patch["patch"], patch
            payload = dict(query, **{k:patch[k] for k in ("commit", "base", "digest", "patch_id")})
            assert reviewer.post("/api/explain", dict(payload, patch_id="stale"))[0] == 409
            assert reviewer.post("/api/explain", payload)[0] == 200
            draft = reviewer.read()
            assert draft["type"] == "draft" and draft["prompt"].startswith("Explain this diff")
            assert "starts finish" in draft["text"] and "Full checkpoint diff" in draft["text"]
            assert draft["text"].endswith(patch["patch"])
            settle(panel, launch, "awaiting_approval")
            for field in ("commit", "id", "digest", "base"):
                assert reviewer.post("/api/approve", {**payload, field:"stale"})[0] == 409
            assert panel.post("/api/approve", payload)[0] == 404
            assert reviewer.post("/api/approve", payload)[0] == 202
            assert reviewer.post("/api/approve", payload)[0] == 409
        finally:
            reviewer.close()
        settle(panel, launch, "complete")
        settle(panel, second, "awaiting_clarification")
        assert len(json.loads(subprocess.check_output([simon, "status", run_dir]))["state"]["approvals"]) == 1

        # --- browsing is limited to matching, well-formed, server-owned records ---
        other = root / "other.json"
        write_config(other, simon, storage, OTHER_CHAT, {"clarify": flows["clarify"]})
        assert workspace.start(workspace.load_config(other), "foreign", "clarify", b"Foreign", 30)["result"] == "started"
        launches = storage / "launches"
        (launches / ("a" * 32)).mkdir()
        (launches / ("a" * 32) / "request.json").write_text("{not json")
        (launches / ("b" * 32)).mkdir()
        (launches / ("b" * 32) / "request.json").write_text(json.dumps({"id": "x", "workflow": "clarify", "chat": CHAT,
                                                                         **flows["clarify"], "task_sha256": "0"}))
        (launches / ("c" * 32)).symlink_to(outside)
        (launches / "not-a-launch").mkdir()
        # a changed template path is not "this workspace's" launch any more
        listed = panel.get("/api/runs")[1]
        assert {r["workflow"] for r in listed["runs"]} == {"clarify", "other"} and len(listed["runs"]) == 2, listed
        assert listed["skipped"] >= 3
        for bad in ("a" * 32, "b" * 32, "c" * 32, "../" + launch, launch.upper(), "", workspace.launch_id("foreign")):
            assert panel.get("/api/run?launch=" + bad)[0] == 404, bad
        assert panel.post("/api/check", {"launch": "a" * 32})[0] == 404

        # --- uncertain, then reattach with the same ID: no new run, no new ID ---
        slow = root / "slow-simon"
        slow.write_text(f'#!/bin/sh\nsleep 3\nexec "{simon}" "$@"\n')
        slow.chmod(0o755)
        slow_config = root / "slow.json"
        write_config(slow_config, slow, storage, CHAT, flows)
        slow_cfg = workspace.load_config(slow_config)
        try:
            workspace.start(slow_cfg, "slow-1", "clarify", b"Slow task", wait=0)
            raise AssertionError("expected an uncertain launch")
        except workspace.Refused as refusal:
            assert refusal.result == "uncertain"
        slow_id = workspace.launch_id("slow-1")
        before = launch_dirs(storage)
        row = next(r for r in panel.get("/api/runs")[1]["runs"] if r["launch"] == slow_id)
        assert row["phase"] == "starting", row
        s, r = panel.post("/api/check", {"launch": slow_id})
        assert r["result"] == "started" and r["replayed"] and r["launch"] == slow_id, r
        settle(panel, slow_id, "awaiting_clarification")
        assert launch_dirs(storage) == before, "reattach created a launch"
        # A replacement file cannot supply a new title or replay context, even with identical bytes.
        task_path = launches / slow_id / "task.txt"
        saved_task = task_path.rename(task_path.with_suffix(".saved"))
        task_path.symlink_to(saved_task)
        assert "title" not in panel.get(f"/api/run?launch={slow_id}")[1]["launch"]
        assert panel.post("/api/check", {"launch": slow_id})[1]["result"] == "uncertain"
        saved_task.replace(task_path)
        # a launch record without intent is uncertain, preserved and never replaced
        damaged = launches / workspace.launch_id("slow-1") / "launch.json"
        damaged.write_text("{")
        assert next(r for r in panel.get("/api/runs")[1]["runs"] if r["launch"] == slow_id)["phase"] == "run"
        # failed launches surface their cause and recovery; no new ID is chosen for the caller
        fail_config = root / "fail.json"
        broken = root / "fails-on-run"
        broken.write_text(f'#!/bin/sh\n[ "$1" = run ] && exit 1\nexec "{simon}" "$@"\n')
        broken.chmod(0o755)
        write_config(fail_config, str(broken), storage, CHAT, flows)
        try:
            workspace.start(workspace.load_config(fail_config), "bad-1", "clarify", b"Fails", wait=5)
        except workspace.Refused as refusal:
            assert refusal.result == "failed"
        bad_launch = workspace.launch_id("bad-1")
        d = panel.get(f"/api/run?launch={bad_launch}")[1]
        assert d["launch"]["phase"] == "failed" and "initializing" in d["launch"]["error"] and "log_tail" in d
        s, r = panel.post("/api/check", {"launch": bad_launch})
        assert r["result"] == "failed" and "NEW ID" in r["recovery"]
        before = launch_dirs(storage)
        assert panel.post("/api/check", {"launch": bad_launch})[1]["result"] == "failed" and launch_dirs(storage) == before

        # --- target isolation and unchanged inputs ---
        for project in (b, outside):
            wt = subprocess.run(["git", "worktree", "list"], cwd=project, capture_output=True, text=True).stdout.splitlines()
            assert len(wt) == (2 if project == b else 1), (project, wt)  # only the one race run in b; nothing in outside
        for project in (a, b, outside):
            assert subprocess.run(["git", "status", "--porcelain"], cwd=project, capture_output=True, text=True).stdout == ""
        assert subprocess.run(["shasum", "-a", "256", a / "workflow.toml"], capture_output=True, text=True).stdout == digest
    finally:
        panel.proc.kill() if panel.proc.poll() is None else None

    # --- helper closure: EOF exits promptly; a detached controller survives mid-start ---
    slow_panel = Panel(slow_config, host)
    outcome = {}

    def slow_start():
        try:
            attempt = slow_panel.post("/api/attempt", {})[1]["id"]
            outcome["r"] = slow_panel.post("/api/start", {"attempt": attempt, "workflow": "other", "task": "Survivor"})
        except Exception as error:  # the panel is closed under this request
            outcome["error"] = error

    worker = threading.Thread(target=slow_start)
    worker.start()
    time.sleep(1.0)
    launches = storage / "launches"
    mid = next(q for q in launches.iterdir() if (q / "task.txt").exists() and (q / "task.txt").read_text() == "Survivor")
    code, took = slow_panel.close()
    assert code == 0 and took < 3.5, (code, took)
    worker.join(10)
    for _ in range(100):  # the controller outlives the helper and finishes its own start
        if simon_ui.load(simon).launches.initialized(mid):
            break
        time.sleep(0.2)
    assert simon_ui.load(simon).launches.initialized(mid), "controller did not survive helper exit"
    for _ in range(100):
        final = json.loads(subprocess.check_output([simon, "status", mid / "run"]))["state"]
        if final["status"] not in ("initializing", "preparing", "ready", "running"):
            break
        time.sleep(0.2)
    assert final["status"] == "awaiting_clarification", final

    # --- reattach after reopening: the receipt lists it and the same request confirms it ---
    reopened = Panel(config, host)
    try:
        row = next(r for r in reopened.get("/api/runs")[1]["runs"] if r["launch"] == mid.name)
        assert row["workflow"] == "other"
        r = reopened.post("/api/check", {"launch": mid.name})[1]
        assert r["result"] == "started" and r["replayed"]
    finally:
        reopened.close()


if __name__ == "__main__":
    assert sys.version_info[:2] >= (3, 13), "run with python3.13"
    simon = Path(sys.argv[1]).resolve(strict=True)
    with tempfile.TemporaryDirectory() as temp:
        check_first_use(simon, Path(temp).resolve())
        check(simon, Path(temp).resolve())
    print("Panel: mismatch, trust, start/duplicate/uncertain/failed, browse filtering, decision, "
          "pinned identity, draft, isolation, EOF and controller survival passed.")
