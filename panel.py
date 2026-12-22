#!/usr/bin/env python3.13
"""Simon workspace panel for Smaller Talk (local panel protocol v1).

    panel.py --workspace /abs/workspace.json --project-root /abs/host/folder

Serves one loopback web page. Starting a run uses workspace.start unchanged; progress comes
from the real `simon-says status` / `trace --json`; chat navigation and draft attachments are explicit.
Closing the panel (stdin EOF) ends only this helper: detached controllers keep running.
Python 3.13 standard library only.
"""
import argparse
import hmac
import http.server
import json
import os
from pathlib import Path
import re
import secrets
import signal
import socketserver
import sys
import threading
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import workspace  # noqa: E402
from panel_runs import ACTION, Changed, Failed, Gone, Panel, clean  # noqa: E402

PROTOCOL = 1
MAX_LINE = 64 * 1024
MAX_BODY = 160 * 1024
WEB_DIR = Path(__file__).resolve().parent / "panel_web"
ATTEMPT = re.compile(r"panel-[0-9a-f]{32}")


class Output:
    def __init__(self, stream):
        self.stream, self.lock = stream, threading.Lock()

    def emit(self, obj):
        data = (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8", "replace")
        if len(data) > MAX_LINE:
            raise ValueError("protocol line too large")
        with self.lock:
            self.stream.write(data)
            self.stream.flush()


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = False


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"
    server_version = "SimonPanel"
    sys_version = ""
    timeout = 60

    def log_message(self, *args):
        pass

    def send(self, status, body, ctype):
        self.send_response(status)
        for k, v in (("Content-Type", ctype), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
                     ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"),
                     ("Referrer-Policy", "no-referrer"), ("Cross-Origin-Resource-Policy", "same-origin"),
                     ("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self'; "
                      "connect-src 'self'; img-src 'none'; font-src 'none'; base-uri 'none'; "
                      "form-action 'none'; frame-ancestors 'none'")):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def json(self, status, obj):
        self.send(status, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def fail(self, status, text):
        self.json(status, {"error": text})

    def api_ok(self, post):
        srv = self.server
        if self.headers.get("Host") != srv.expected_host:
            return self.fail(403, "Forbidden") or False
        token = self.headers.get("X-Panel-Secret", "")
        origin = self.headers.get("Origin")
        if not hmac.compare_digest(token.encode(), srv.secret.encode()) or \
                (post and origin != srv.expected_origin) or (origin is not None and origin != srv.expected_origin):
            return self.fail(403, "Forbidden") or False
        return True

    def guarded(self, fn, *args):
        try:
            return fn(*args)
        except Gone:
            self.fail(404, "That run is not available in this workspace.")
        except Changed as error:
            self.fail(409, str(error))
        except Failed as error:
            self.fail(502, str(error))
        except workspace.Refused as refusal:
            self.json(200, {"result": refusal.result, "error": clean(str(refusal), 500)})
        except Exception:
            self.fail(500, "Unexpected panel error.")

    def do_GET(self):
        srv = self.server
        if self.headers.get("Host") != srv.expected_host:
            return self.fail(403, "Forbidden")
        url = urlsplit(self.path)
        if url.path == "/":
            return self.send(200, srv.assets["index.html"].replace(b"__SECRET__", srv.secret.encode()),
                             "text/html; charset=utf-8")
        if url.path in ("/app.js", "/app.css", "/map.js", "/map.css", "/graph.js", "/fan.js", "/fan.css"):
            ctype = "text/javascript; charset=utf-8" if url.path.endswith("js") else "text/css; charset=utf-8"
            return self.send(200, srv.assets[url.path[1:]], ctype)
        if not url.path.startswith("/api/"):
            return self.fail(404, "Not found.")
        if not self.api_ok(False):
            return
        query = parse_qs(url.query)
        if url.path == "/api/focus":
            return self.json(200, srv.panel.focus_info())
        if url.path == "/api/state":
            return self.json(200, srv.panel.info())
        if url.path == "/api/runs":
            return self.guarded(lambda: self.json(200, srv.panel.runs()))
        if url.path == "/api/run":
            return self.guarded(lambda: self.json(200, srv.panel.detail((query.get("launch") or [""])[0])))
        self.fail(404, "Not found.")

    def body(self):
        if not (self.headers.get("Content-Type") or "").lower().startswith("application/json"):
            self.fail(415, "Expected JSON.")
            return None
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            self.fail(411, "Length required.")
            return None
        if not 0 < length <= MAX_BODY:
            self.fail(413, "Bad request size.")
            return None
        try:
            value = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeError):
            self.fail(400, "Bad JSON.")
            return None
        if not isinstance(value, dict):
            self.fail(400, "Bad JSON.")
            return None
        return value

    def do_POST(self):
        srv = self.server
        path = urlsplit(self.path).path
        if self.headers.get("Host") != srv.expected_host or not path.startswith("/api/"):
            return self.fail(403 if self.headers.get("Host") != srv.expected_host else 404, "Forbidden")
        if not self.api_ok(True):
            return
        data = self.body()
        if data is None:
            return
        return self.guarded(self.dispatch, path, data)

    def dispatch(self, path, data):
        panel, out = self.server.panel, self.server.out

        def text(key, limit=200):
            value = data.get(key)
            return value if isinstance(value, str) and len(value) <= limit else None

        name, focus = text("launch", 40), data.get("focus")
        if name in panel.observed:
            return self.fail(403, "This run is read-only.")
        if path == "/api/attempt":
            return self.json(200, {"id": panel.attempt()})
        if path == "/api/start":
            task = data.get("task")
            attempt, key = text("attempt"), text("workflow", 80)
            if not (attempt and ATTEMPT.fullmatch(attempt) and key and isinstance(task, str)):
                return self.fail(400, "Bad start request.")
            try:
                raw = task.encode("utf-8")
            except UnicodeEncodeError:
                return self.fail(400, "The task is not valid text.")
            result = panel.start(attempt, key, raw, data.get("chat"), focus, data.get("fanout"))
            if (result["result"] == "started" and data.get("chat") == "new"
                    and focus is not None and not result["replayed"]):
                out.emit({"type": "open_thread", "thread": result["launch"], "focus": focus})
            return self.json(200, result)
        if path == "/api/check":
            return self.json(200, panel.check(name))
        if path in ("/api/chat", "/api/step", "/api/draft", "/api/explain") and focus != panel.focus[0]:
            raise Changed("The active chat changed. Try again in the intended conversation.")
        if path == "/api/chat" and panel.threads is not None:
            target, request = panel.question(name, text("request"))
            out.emit({"type": "open_thread", "thread": target, "focus": focus, "request": request})
            return self.json(200, {"ok": True})
        if path == "/api/step":
            title, body = panel.step_draft(name, data.get("index"), text("rev", 20))
            out.emit({"type": "draft", "title": title, "text": body, "focus": focus})
            return self.json(200, {"ok": True})
        if path == "/api/draft":
            action, rev = text("action", 20), text("rev", 20)
            if not (name and action and rev and ACTION.fullmatch(action)):
                return self.fail(400, "Bad draft request.")
            title, body = panel.draft(name, action, rev)
            out.emit({"type": "draft", "title": title, "text": body, "focus": focus})
            return self.json(200, {"ok": True, "bytes": len(body.encode())})
        if panel.allow_review:
            if path == "/api/review":
                return self.json(200, panel.review(name, text("id")))
            if path == "/api/approve":
                return self.json(202, panel.approve(name, data))
            if path == "/api/explain":
                title, body, excerpt = panel.diff_draft(name, data)
                out.emit({"type": "draft", "title": title, "text": body, "focus": focus,
                          "prompt": "Explain this diff, what it changes, and what I should verify before approving."})
                return self.json(200, {"excerpt": excerpt})
        self.fail(404, "Not found.")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", type=Path, help="private extension data folder")
    ap.add_argument("--simon", type=Path, help="Simon Says executable for automatic setup")
    ap.add_argument("--workspace", required=True, help="absolute path of the workspace config")
    ap.add_argument("--project-root", required=True, help="absolute host folder this panel is configured for")
    ap.add_argument("--chat", help="installed chat; the workspace must name it and keep every project inside the root")
    ap.add_argument("--inbox-name", default="", help="display label for the configured chat")
    ap.add_argument("--review-checkpoints", action="store_true", help="allow explicit checkpoint review and approval")
    ap.add_argument("--observe", action="append", default=[], metavar="LABEL=RUN_DIR",
                    help="include a trusted Simon run as a read-only map")
    args = ap.parse_args(argv)
    out = Output(sys.stdout.buffer)

    def fail(text, code=2):
        try:
            out.emit({"type": "error", "text": clean(text, 200)})
        except Exception:
            pass
        print(text, file=sys.stderr)
        return code

    if not os.path.isabs(args.project_root) or (args.workspace and not os.path.isabs(args.workspace)):
        return fail("Panel arguments must be absolute paths.")
    line = sys.stdin.buffer.readline(MAX_LINE + 1)
    if not line:
        return fail("No open message received.", 1)
    try:
        msg = json.loads(line.decode("utf-8")) if len(line) <= MAX_LINE else None
        project = msg["project"]
        if msg.get("type") != "open" or msg.get("protocol") != PROTOCOL or not isinstance(project, str) \
                or not os.path.isabs(project):
            raise ValueError
    except (ValueError, KeyError, TypeError, AttributeError):
        return fail("Invalid open message.")
    root, opened = os.path.realpath(args.project_root), os.path.realpath(project)
    if root != opened:
        return fail(f"Wrong folder: this panel is configured for {root}, but Smaller Talk opened {opened}.")
    if not os.path.isdir(root):
        return fail("The configured project root is not a folder.")
    try:
        if args.workspace:
            config = workspace.load_config(args.workspace)
            if args.chat is not None:
                workspace.check_binding(config, args.chat, root)
        else:
            config = workspace.automatic_config(root, args.chat, args.data, args.simon)
        panel = Panel(config, Path(root), args.workspace)
        for value in args.observe:
            label, _, directory = value.partition("=")
            if not label or not os.path.isabs(directory) or len(panel.observed) >= 16:
                return fail("Expected --observe LABEL=/absolute/run-directory (up to 16).")
            panel.observe(label, Path(directory))
        panel.allow_review = args.review_checkpoints
        panel.inbox = clean(args.inbox_name, 80)
        panel.set_focus(msg)
        if isinstance(msg.get("threads"), list):
            panel.selected_thread = clean(msg.get("selected_thread"), 128)
            panel.threads = [t for t in msg["threads"] if isinstance(t, str)]
        if not panel.flows:
            raise workspace.Refused(2, "invalid", "No configured workflow has a project inside this folder.")
        assets = {n: (WEB_DIR / n).read_bytes() for n in ("index.html", "app.js", "app.css", "map.js", "map.css", "graph.js", "fan.js", "fan.css")}
    except workspace.Refused as refusal:
        return fail("Workspace config: " + str(refusal))
    except OSError:
        return fail("Panel web assets are missing.")
    try:
        server = Server(("127.0.0.1", 0), Handler)
    except OSError:
        return fail("Could not open a local port.")
    port = server.server_address[1]
    server.secret = secrets.token_hex(32)
    server.expected_host = f"127.0.0.1:{port}"
    server.expected_origin = f"http://127.0.0.1:{port}"
    server.assets, server.out, server.panel = assets, out, panel

    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, lambda *_: stop.set())

    def watch_stdin():
        try:
            while True:
                chunk = sys.stdin.buffer.readline(MAX_LINE + 1)
                if not chunk or len(chunk) > MAX_LINE:
                    break
                if panel.focus[0] is not None:
                    update = json.loads(chunk)
                    if update.get("type") == "focus" and isinstance(update.get("focus"), int) and update["focus"] > panel.focus[0]:
                        panel.set_focus(update)
        finally:
            stop.set()

    threading.Thread(target=watch_stdin, daemon=True).start()
    serving = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True)
    serving.start()
    try:
        ready = {"type": "ready", "url": f"http://127.0.0.1:{port}/"}
        if panel.focus[0] is not None:
            ready["scope"] = "project"
        out.emit(ready)
    except Exception:
        stop.set()
    while not stop.wait(0.5):
        pass
    panel.shutdown()
    threading.Thread(target=server.shutdown, daemon=True).start()
    serving.join(1.5)
    os._exit(0)  # request threads must not delay exit; detached controllers are unaffected


if __name__ == "__main__":
    sys.exit(main())
