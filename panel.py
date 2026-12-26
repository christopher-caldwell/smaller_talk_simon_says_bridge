#!/usr/bin/env python3.13
"""Simon workspace panel for Smaller Talk (local panel protocol v1).

    panel.py --workspace /abs/workspace.json --project-root /abs/host/folder

Serves one loopback web page. Starting a run uses workspace.start unchanged; progress comes
from the real `simon-says status` / `trace --json`; chat navigation and draft attachments are explicit.
Closing the panel (stdin EOF) ends only this helper: detached controllers keep running.
Python 3.13 standard library only.
"""
import argparse
import json
import os
from pathlib import Path
import signal
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import workspace  # noqa: E402
import simon_ui

PROTOCOL = 1
MAX_LINE = 64 * 1024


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
            out.emit({"type": "error", "text": str(text)[:200]})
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
        ui = simon_ui.load(config["simon"])
        from panel_runs import Panel, clean
        from panel_host import HostHandler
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
        if not panel.flows and "inventory" not in config:
            raise workspace.Refused(2, "invalid", "No configured workflow has a project inside this folder.")
    except workspace.Refused as refusal:
        return fail("Workspace config: " + str(refusal))
    except (RuntimeError, ImportError, OSError) as error:
        return fail(str(error))
    try:
        server = ui.local_server(panel, HostHandler, out)
    except OSError:
        return fail("Could not open a local port.")
    port = server.server_address[1]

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
