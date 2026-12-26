"""Exercise the same local workspace through the installed-style CLI and host protocol."""
from contextlib import contextmanager
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from unittest.mock import patch

from test_panel import CHAT, ENV, Client, Panel, git_project, settle, start


@contextmanager
def browser(simon, cwd, *paths):
    with subprocess.Popen([simon, "ui", "--no-open", *paths], cwd=cwd, env=ENV,
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True) as proc:
        try:
            client = Client()
            url = proc.stdout.readline().strip()
            port, client.secret = re.fullmatch(r"http://127\.0\.0\.1:(\d+)/#([0-9a-f]{64})", url).groups()
            client.port = int(port)
            yield client
        finally:
            proc.terminate()


def check(simon, home):
    root = home / "Project"
    folder = root / "workflows"
    folder.mkdir(parents=True)
    (root / "simon.toml").write_text('[workspace]\nlabel = "Sample"\n')
    git_project(folder / "clarify")
    (folder / "alias").symlink_to(folder / "clarify")
    with browser(simon, root) as web:
        info = web.get("/api/state")[1]
        assert info["workspace"] == "Sample" and info["local"] and "chat" not in info, info
        assert [w["key"] for w in info["workflows"]] == ["clarify"]
        assert not info["workflows"][0]["issue"]
        assert not web.get("/api/runs")[1]["runs"]
        assert web.post("/api/attempt", {}, origin=None)[0] == 403
        assert web.post("/api/attempt", {}, secret="bad")[0] == 403
        attempt, launched = start(web, "clarify", "Prepare an environment")
        assert launched["result"] == "started", launched
        assert start(web, "clarify", "Prepare an environment", attempt)[1]["replayed"]
        key = launched["launch"]
        question = settle(web, key, "awaiting_clarification")
        run = Path(question["run_dir"])
        assert run.is_relative_to(home) and not run.is_relative_to(root)
        assert question["direct_answer"] and web.post("/api/draft", {"launch": key})[0] == 404
    host = Panel("", root, options=("--data", home / "profile", "--simon", simon, "--chat", CHAT))
    try:
        shared = settle(host, key, "awaiting_clarification")
        assert shared["graph"] == question["graph"] and shared["direct_answer"]
        assert host.post("/api/step", dict(launch=key, index=0, rev=shared["path_rev"]))[0] == 200
        assert host.read()["type"] == "draft"
        with browser(simon, home, root) as reopened:
            answer = {"launch": key, "request": question["decision"]["request"], "answer": "staging"}
            assert reopened.post("/api/answer", dict(answer, request="clr-" + "0"*32))[0] == 409
            assert reopened.post("/api/answer", answer)[0] == 202
            decision = settle(reopened, key, "awaiting_approval")["decision"]
            payload = {"launch": key, "id": decision["review"]}
            assert reopened.post("/api/approve", payload)[0] == 409
            status, review = reopened.post("/api/review", payload)
            assert status == 200 and "staging" in review["patch"]
            payload.update({k: review[k] for k in ("base", "commit", "digest")})
            assert reopened.post("/api/approve", dict(payload, commit="stale"))[0] == 409
            assert reopened.post("/api/approve", payload)[0] == 202
            assert settle(reopened, key, "complete")["steps"] == settle(host, key, "complete")["steps"]
        with browser(simon, home, run) as direct:
            assert direct.post("/api/approve", payload)[0] == 403
    finally:
        host.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp, patch.dict(ENV, HOME=str(Path(tmp).resolve())):
        check(Path(sys.argv[1]).resolve(strict=True), Path(tmp).resolve())
    print("Workspace discovery, isolation, launch, reconnect, chat attachment, answer and approval passed.")
