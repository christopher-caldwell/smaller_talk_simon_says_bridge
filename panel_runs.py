"""Workspace operations for the local run viewer. No HTTP or desktop lifecycle code."""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import signal
import stat
import subprocess
import tempfile
import threading
import tomllib

import fanout_view
import workspace
from progress import approval_effect, frozen_template, preview_steps, run_steps, topology

MAX_DRAFT_BYTES = 8192
CLI_TIMEOUT = 15
CLI_MAX_OUTPUT = 8 * 1024 * 1024
LIST_LIMIT = 60
ENV = {"PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin", "LANG": "en_US.UTF-8"}
LAUNCH = re.compile(r"[0-9a-f]{32}")
ACTION = re.compile(r"action-[0-9]{1,9}")
_BAD = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f؜‎‏‪-‮⁦-⁩]")


def clean(value, limit, multiline=False):
    """Bounded, control-free text. Never raises."""
    if not isinstance(value, str):
        return ""
    value = value.encode("utf-8", "replace").decode("utf-8")
    value = _BAD.sub("", value.replace("\r\n", "\n").replace("\r", "\n"))
    if not multiline:
        value = " ".join(value.split())
    return value if len(value) <= limit else value[: limit - 1] + "…"


def truncate_bytes(text, limit, marker="\n[truncated]"):
    data = text.encode("utf-8")
    if len(data) <= limit:
        return text
    return data[: max(limit - len(marker.encode()), 0)].decode("utf-8", "ignore") + marker


class Gone(Exception):
    """A requested launch is not a valid, matching record."""


class Failed(Exception):
    pass


class Changed(Failed):
    """The selection no longer matches the recorded run."""


class Panel:
    def __init__(self, config, root, config_path):
        self.config, self.root, self.config_path = config, root, config_path
        self.chat = config["chat"]
        # Trusted tool directories reach the commands Simon starts; the base environment is otherwise fixed.
        self.env = {**ENV, "PATH": ":".join(config.get("path", []) + [ENV["PATH"]])}
        self.launches = config["storage"] / "launches"
        self.flows = {k: f for k, f in config["workflows"].items() if workspace._inside(Path(f["project"]), root)
                      or (config.get("automatic") == root and k == workspace.EXAMPLE)}
        self.observed = {}
        self.issued = {}  # attempt IDs this session issued; insertion-ordered, bounded
        self.lock = threading.Lock()
        self.slots = threading.BoundedSemaphore(4)
        self.procs, self.closing = set(), False
        self.cache = {}
        self.inbox = ""
        self.focus = (None, "", "")
        self.threads = None
        self.selected_thread = ""
        self.allow_review = False
        self.approving = {}
        self.reviewed = {}

    def set_focus(self, msg):
        chat = msg.get("chat")
        saved = isinstance(chat, str) and workspace.CHAT.fullmatch(chat)
        self.focus = (msg.get("focus"), chat if saved else "", clean(msg.get("chat_title"), 80) if saved else "")

    def focus_info(self):
        generation, chat, title = self.focus
        return {"focus": generation, "saved": bool(chat), "current_title": title}

    # ---- Simon CLI (read-only calls only) ----
    def cli(self, *args):
        if self.closing:
            raise Failed("Panel is closing.")
        with self.slots:
            try:
                proc = subprocess.Popen([str(self.config["simon"]), *args], stdin=subprocess.DEVNULL,
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=self.env,
                                        cwd="/", start_new_session=True)
            except OSError:
                raise Failed("Could not execute simon-says.")
            with self.lock:
                self.procs.add(proc)
            try:
                out, _ = proc.communicate(timeout=CLI_TIMEOUT)
            except subprocess.TimeoutExpired:
                self._kill(proc)
                raise Failed("simon-says did not answer in time.")
            finally:
                with self.lock:
                    self.procs.discard(proc)
        if proc.returncode != 0 or len(out) > CLI_MAX_OUTPUT:
            raise Failed("simon-says could not read this run.")
        try:
            data = json.loads(out)
        except ValueError:
            raise Failed("simon-says returned output this panel cannot read.")
        if not isinstance(data, dict) or not isinstance(data.get("state"), dict):
            raise Failed("simon-says returned an unexpected shape.")
        return data

    @staticmethod
    def _kill(proc):
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
        try:
            proc.communicate(timeout=2)
        except Exception:
            pass

    def shutdown(self):
        """Stop only our own read-only CLI children. Detached controllers are never touched."""
        self.closing = True
        with self.lock:
            procs = list(self.procs)
        for proc in procs:
            self._kill(proc)

    # ---- static view ----
    def info(self):
        flows = []
        for key, flow in sorted(self.flows.items()):
            if self.config.get("automatic") and key == workspace.EXAMPLE:
                flows.append({"key": key, "example": True, "label": "Three-worker example", "steps": []})
                continue
            head = {}
            name = purpose = ""
            digest = ""
            try:
                text = workspace.read_text(Path(flow["template"]), 1 << 20)
                if text is not None:
                    digest = hashlib.sha256(text.encode()).hexdigest()[:12]
                    head = tomllib.loads(text)
                name, purpose = clean(head.get("name"), 80), clean(head.get("purpose"), 200)
            except (OSError, ValueError, UnicodeError):
                pass
            rel = os.path.relpath(flow["project"], self.root)
            fan = workspace.fanout_info(flow["template"], flow["project"])
            label = workspace.workflow_title(key, flow["project"]) if self.config.get("automatic") else key
            flows.append({"key": key, "label": label, "steps": preview_steps(head), "name": name, "purpose": purpose, "template": flow["template"],
                          "project": flow["project"], "project_rel": "." if rel == "." else rel, "sha": digest,
                          "fanout": fan and {k: fan[k] for k in ("max_workers", "defaults", "error") if k in fan}})
        if self.config.get("automatic"):
            flows.sort(key=lambda f: (bool(f.get("example")), f["label"].casefold()))
        return {"automatic": "automatic" in self.config, "workspace": self.root.name or str(self.root), "root": str(self.root),
                "config": os.path.basename(self.config_path), "chat": self.chat, "workflows": flows,
                "inbox": self.inbox, "can_route": self.threads is not None, **self.focus_info(),
                "threads": self.threads, "selected_thread": self.selected_thread, "max_task": workspace.MAX_TASK}

    # ---- launch records ----
    def record(self, name):
        """The validated request for one launch directory, or None. Never trusts a path from the page."""
        if not LAUNCH.fullmatch(name or ""):
            return None
        entry = self.launches / name
        try:
            if entry.is_symlink() or not entry.is_dir() or (entry / "run").is_symlink():
                return None
            request = workspace.read_json(entry / "request.json")
            if not (isinstance(request, dict) and all(isinstance(request.get(k), str) for k in
                    ("id", "workflow", "chat", "template", "project", "task_sha256"))):
                return None
            flow = self.flows.get(request["workflow"])
            if not (workspace.ID.fullmatch(request["id"]) and workspace.launch_id(request["id"]) == name
                    and request["chat"] == self.chat and flow
                    and ("destination" not in request or workspace.valid_destination(request["destination"]))
                    and ("fanout" not in request or self.frozen_fanout(request["fanout"]))
                    and request["template"] == flow["template"] and request["project"] == flow["project"]):
                return None
            return entry, request, (entry / "request.json").stat().st_mtime
        except (OSError, ValueError):
            return None

    @staticmethod
    def frozen_fanout(value):
        return (isinstance(value, dict) and set(value) == {"workers", "peers"} and type(value["workers"]) is int
                and 1 <= value["workers"] <= workspace.MAX_FANOUT_WORKERS and type(value["peers"]) is bool)

    def require_record(self, name):
        record = self.record(name)
        if not record:
            raise Gone()
        return record

    def question(self, name, request_id):
        entry, request, _ = self.require_record(name)
        run = entry / "run"
        state = self.cli("status", run)["state"]
        pending = state.get("pending_clarification")
        target = run
        if (state.get("status") != "awaiting_clarification" or not pending
                or pending["request_id"] != request_id):
            target = self.fanout_question(run, request_id)
            if target is None:
                raise Changed("This question is no longer pending. Refresh the run.")
        return (name if request.get("destination") else "inbox"), workspace.request_prefix(target.resolve()) + request_id

    def fanout_question(self, run, request_id):
        """The worker run whose pending clarification this is, if it belongs to this run's fan-out groups."""
        root = run / "groups"
        if root.is_symlink() or not root.is_dir() or not re.fullmatch(r"clr-[0-9a-f]{32}", request_id or ""):
            return None
        try:
            groups = sorted(e.name for e in os.scandir(root) if fanout_view.GROUP.fullmatch(e.name)
                            and e.is_dir(follow_symlinks=False))[:fanout_view.MAX_GROUPS]
            for group in groups:
                kids = root / group / "children"
                if kids.is_symlink() or not kids.is_dir():
                    continue
                for member in sorted(e.name for e in os.scandir(kids) if fanout_view.MEMBER.fullmatch(e.name)
                                     and e.is_dir(follow_symlinks=False))[:fanout_view.MAX_MEMBERS]:
                    path = kids / member
                    record = workspace.read_json(path / "state.json")
                    tree = record["worktree"] if isinstance(record, dict) else {}
                    if tree.get("run_dir") != str(path) or tree.get("source") != str(run / "worktree"):
                        continue
                    state = self.cli("status", path)["state"]
                    ask = state.get("pending_clarification")
                    if state.get("status") == "awaiting_clarification" and ask and ask["request_id"] == request_id:
                        return path
        except (OSError, KeyError, TypeError, Failed):
            return None
        return None

    def names(self):
        try:
            with os.scandir(self.launches) as it:
                found = []
                for e in it:
                    if LAUNCH.fullmatch(e.name) and e.is_dir(follow_symlinks=False):
                        try:
                            found.append((e.stat().st_mtime, e.name))
                        except OSError:
                            pass
        except OSError:
            return []
        return [n for _, n in sorted(found, reverse=True)]

    def phase(self, entry):
        """(phase, error text, run view or None) from launch evidence and the CLI."""
        launch = workspace.read_json(entry / "launch.json")
        state = launch.get("state") if isinstance(launch, dict) else None
        if workspace.initialized(entry):
            try:
                return "run", None, self.status(entry)
            except Failed:
                return "unreadable", None, None
        if state == "failed":
            return "failed", clean(launch.get("error"), 300), None
        if state == "launching":
            return "starting", None, None
        return "uncertain", None, None

    def status(self, entry):
        return self.run_status(entry / "run")

    def run_status(self, directory):
        path = directory / "state.json"
        try:
            info = path.stat()
        except OSError:
            raise Failed("run state missing")
        key = (str(path), info.st_mtime_ns, info.st_size)
        with self.lock:
            hit = self.cache.get(key)
        if hit:
            return hit
        data = self.cli("status", str(directory))
        state = data["state"]
        view = {"run_id": clean(data.get("run_id"), 64), "status": clean(state.get("status"), 40), "stage": clean(state.get("stage"), 80),
                "gate": clean(state.get("gate"), 40), "digest": clean(data.get("snapshot_digest"), 64),
                "baseline": clean((data.get("worktree") or {}).get("baseline"), 64),
                "pending": "clarification" if isinstance(state.get("pending_clarification"), dict)
                else "approval" if isinstance(state.get("pending_approval"), dict) else None}
        with self.lock:
            self.cache = {k: v for k, v in self.cache.items() if k[0] != key[0]}
            self.cache[key] = view
        return view

    def summary(self, name, entry, request, created):
        phase, error, run = self.phase(entry)
        row = {"launch": name, "workflow": request["workflow"], "id": request["id"], "created": created,
               "phase": phase}
        if self.config.get("automatic"):
            row["workflow"] = workspace.workflow_title(request["workflow"], request["project"])
        task = workspace.verified_task(entry, request)
        if task:
            if row["workflow"] == "magic-lab" and "\n" in task:
                scenario, task = task.split("\n", 1)
                row["scenario"] = clean(scenario, 40)
            row["title"] = clean(task, 100)
        if "fanout" in request:
            row["fanout"] = request["fanout"]
        if error:
            row["error"] = error
        if run:
            row.update(status=run["status"], stage=run["stage"], gate=run["gate"], pending=run["pending"])
            if "fanout" in request and not run["pending"] and fanout_view.waiting_children(entry / "run"):
                row["pending"] = "worker"
        return row

    def observe(self, label, directory):
        # Only the host manifest can supply a path. Browser requests use opaque IDs.
        name = "view-" + hashlib.sha256(str(directory).encode()).hexdigest()[:24]
        self.observed[name] = (clean(label, 100), directory)

    def observed_summary(self, name):
        label, directory = self.observed[name]
        row = dict(launch=name, workflow="Read only", title=label, phase="unreadable", created=0, readonly=True)
        try:
            state = self.run_status(directory)
            row.update(phase="run", status=state["status"], stage=state["stage"], gate=state["gate"],
                       created=(directory / "state.json").stat().st_mtime)
        except (Failed, OSError):
            pass
        return row

    def runs(self):
        rows, skipped = [], 0
        for name in self.names():
            rec = self.record(name)
            if not rec:
                skipped += 1
                continue
            if len(rows) < LIST_LIMIT:
                rows.append(self.summary(name, *rec))
        rows.extend(self.observed_summary(name) for name in self.observed)
        return {"runs": rows, "skipped": skipped, "limit": LIST_LIMIT}

    # ---- run detail ----
    def detail(self, name):
        if name in self.observed:
            directory = self.observed[name][1]
            return self.read_trace(name, directory, {"launch": self.observed_summary(name),
                                                     "run_dir": str(directory), "readonly": True})
        entry, request, created = self.require_record(name)
        out = {"launch": self.summary(name, entry, request, created), "run_dir": str(entry / "run")}
        out["routed"] = bool(request.get("destination"))
        if out["launch"]["phase"] != "run":
            if out["launch"]["phase"] == "failed":
                out["log_tail"] = self.log_tail(entry)
            return out
        return self.read_trace(name, entry / "run", out)

    def read_trace(self, name, directory, out):
        status = self.run_status(directory)
        trace = self.cli("trace", str(directory), "--json")
        try:
            if Path(trace.get("run_dir", "")).resolve() != directory.resolve():
                raise Failed("Trace belongs to a different run.")
        except (OSError, RuntimeError):
            raise Failed("Trace belongs to a different run.")
        state = trace["state"]
        out["run"] = {
            "status": clean(state.get("status"), 40), "stage": clean(state.get("stage"), 80),
            "gate": clean(state.get("gate"), 40), "stop_reason": clean(state.get("stop_reason"), 300),
            "digest": status["digest"], "liveness": "recorded state only; no process is probed"}
        out["decision"] = self.decision(state, trace)
        if out["decision"] and out["decision"]["kind"] == "approval" and self.allow_review and not out.get("readonly"):
            pending = state.get("pending_approval") or {}
            out["decision"].update(review=pending.get("approval_id"),
                                   hint="Check the reviewed changes before continuing.")
            with self.lock:
                progress = self.approving.get((name, pending.get("approval_id")))
            if progress:
                out["decision"].update(review=None if progress == "pending" else pending.get("approval_id"),
                                       hint="Submitting approval…" if progress == "pending" else
                                       "Approval failed. Inspect approval.log in the launch directory.")
        raw = trace.get("actions") if isinstance(trace.get("actions"), list) else []
        out["actions"] = [self.action(a, name) for a in raw
                          if isinstance(a, dict) and ACTION.fullmatch(str(a.get("action_id")))]
        self.subtitles(directory, out["actions"])
        out["steps"] = run_steps(directory, trace, out["actions"], status["digest"])
        out["graph"] = topology(frozen_template(directory, status["digest"]), out["steps"])
        fan = fanout_view.groups_view(self, directory, raw, status.get("run_id", ""))
        if out["graph"]:
            out["children"] = self.children(directory, raw) + (fan["children"] if fan else [])
        if fan:
            groups = fan["groups"]
            blocked = next((a for a in reversed(out["actions"]) if a["outcome"] == "blocked" and a["report"]), None)
            out["fanout"] = {"groups": groups, "attention": fanout_view.attention(groups),
                             "recovery": fanout_view.recovery(directory, groups, out["run"]["status"]),
                             "failure": blocked and {"action": blocked["id"], "text": blocked["report"]}}
        out["report"] = self.report(directory, state, out.get("children", []), out["run"]["status"], status.get("baseline", ""))
        out["path_rev"] = hashlib.sha256(json.dumps(
            [name, out["run"], out["steps"]], sort_keys=True).encode()).hexdigest()[:16]
        out["launch"]["status"] = out["run"]["status"]
        out["actions_total"] = trace.get("actions_total") if isinstance(trace.get("actions_total"), int) else len(out["actions"])
        out["truncated"] = len(out["actions"]) < out["actions_total"]
        return out

    @staticmethod
    def subtitles(directory, actions):
        # Advisory text only. Keep it out of decision and evidence revisions.
        for row in actions:
            if not row["current"] or row["outcome"] or row["failed"]:
                continue
            folder = directory / "actions" / row["id"]
            path = folder / "subtitle.txt"
            try:
                if folder.parent.is_symlink() or folder.is_symlink() or path.is_symlink() or not path.is_file():
                    continue
                with path.open("rb") as stream:
                    row["progress"] = clean(stream.read(1024).decode("utf8", "replace"), 240)
            except OSError:
                pass  # Optional while an adapter starts or exits.

    def children(self, directory, actions):
        """Correlate local child runs with their parent action by source and baseline."""
        root = directory / "branches"
        if root.is_symlink() or not root.is_dir():
            return []
        parent = {a["baseline_commit"]: a["action_id"] for a in actions
                  if isinstance(a, dict) and isinstance(a.get("baseline_commit"), str)
                  and ACTION.fullmatch(str(a.get("action_id")))}
        result = []
        try:
            with os.scandir(root) as entries:
                paths = []
                for entry in entries:
                    if entry.is_dir(follow_symlinks=False) and re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", entry.name):
                        paths.append(Path(entry.path))
                        if len(paths) == 8:
                            break
        except OSError:
            return []
        for path in sorted(paths):
            try:
                state = path / "state.json"
                if state.is_symlink() or not state.is_file() or state.stat().st_size > 8 << 20:
                    continue
                record = workspace.read_json(state)
                tree = record["worktree"]
                owner = parent.get(tree["baseline"])
                if not owner or tree["source"] != str(directory / "worktree") or tree["run_dir"] != str(path):
                    continue
                trace = self.cli("trace", str(path), "--json")
                if trace.get("run_dir") != str(path):
                    continue
                rows = [self.action(a, str(path)) for a in trace.get("actions", [])
                        if isinstance(a, dict) and ACTION.fullmatch(str(a.get("action_id")))]
                self.subtitles(path, rows)
                steps = run_steps(path, trace, rows, record["snapshot_digest"])
                for row in rows:
                    row["ref"] = f"branches/{path.name}/{row['id']}"  # action IDs repeat in every run
                result.append(dict(name=path.name, owner=owner, steps=steps, actions=rows,
                                   baseline=tree["baseline"], accepted=clean(trace["state"].get("accepted_commit"), 64),
                                   stop_reason=clean(trace["state"].get("stop_reason"), 300),
                                   status=clean(trace["state"].get("status"), 40)))
            except (OSError, Failed, KeyError, ValueError, TypeError, RecursionError):
                continue  # Child state may still be initializing.
        return result

    def git(self, worktree, *args, limit=1 << 16):
        """Read-only Git query on immutable objects; no config-driven diff or replace refs."""
        with tempfile.TemporaryFile() as out:
            subprocess.run(["/usr/bin/git", "--no-replace-objects", "-C", worktree, *args], env=self.env,
                           stdout=out, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, timeout=10, check=True)
            out.seek(0)
            return out.read(limit + 1)

    @staticmethod
    def read_regular(path, limit=1 << 16):
        """Bounded read of a regular file. Symlinks, FIFOs and devices are refused, never opened blocking."""
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise OSError("not a regular file")
            with os.fdopen(fd, "rb", closefd=False) as stream:
                return stream.read(limit + 1)
        finally:
            os.close(fd)

    def blob_id(self, worktree, rev):
        try:
            return self.git(worktree, "rev-parse", "--verify", rev, limit=128).decode().strip()
        except (OSError, subprocess.SubprocessError):
            return None

    def maintenance_note(self, worktree, child):
        """Outcome of a finished branch as its own accepted checkpoint records it (repair.json), if any."""
        if child["status"] != "complete":
            return child["stop_reason"]
        try:
            record = json.loads(self.git(worktree, "cat-file", "blob", child["accepted"] + ":repair.json"))
            if record.get("repaired", record.get("installed")) is False:
                return "failed: " + clean(record.get("error"), 160)
        except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
            pass
        return ""

    def report(self, directory, state, children, status, baseline=""):
        """The Markdown report, read only from an accepted Git checkpoint, never from a mutable file.

        It must be produced by this run: the blob must differ from the run's initial checkpoint, so a
        research.md already in the project cannot appear as a result. A completed branch whose baseline is
        this run's accepted checkpoint publishes independently of its siblings. Its publication copy is the one
        that branch wrote; a sibling's file never vouches for it."""
        worktree = directory / "worktree"
        commit = state.get("accepted_commit")
        sources = [("run", commit, None)] if status == "complete" else []
        sources = [(f"branches/{c['name']}", c["accepted"], c) for c in children
                   if c["status"] == "complete" and c["baseline"] == commit] + sources
        initial = self.blob_id(worktree, baseline + ":research.md") if baseline else None
        for source, sha, child in sources:
            if not re.fullmatch("[0-9a-f]{40,64}", sha or ""):
                continue
            try:
                if child:
                    self.git(worktree, "merge-base", "--is-ancestor", commit, sha)
                blob = self.git(worktree, "cat-file", "blob", sha + ":research.md")
                text = blob[:1 << 16].decode("utf-8")
                if initial and self.blob_id(worktree, sha + ":research.md") == initial:
                    continue
            except (OSError, UnicodeError, subprocess.SubprocessError):
                continue
            if "\0" in text:
                continue
            # The publisher: this branch, or for the joined parent the branch whose checkpoint holds the same bytes.
            owner = child
            if owner is None:
                owner = next((c for c in children if c["status"] == "complete" and c["accepted"] and
                              self.blob_id(worktree, c["accepted"] + ":research.md") == self.blob_id(worktree, sha + ":research.md")), None)
            path = (directory / "branches" / owner["name"] if owner else directory) / "publication/research.md"
            match = "none"
            try:
                match = "matches" if self.read_regular(path) == blob else "differs"
            except FileNotFoundError:
                pass
            except OSError:
                match = "unreadable"
            others = [{"name": c["name"], "status": c["status"], "reason": self.maintenance_note(worktree, c)}
                      for c in children if child is None or c["name"] != child["name"]]
            return {"source": source, "commit": sha, "text": clean(text, 1 << 16, multiline=True),
                    "truncated": len(blob) > 1 << 16, "publication": match, "others": others}
        return None

    @staticmethod
    def log_tail(entry):
        try:
            with open(entry / "launch.log", "rb") as log:
                log.seek(0, os.SEEK_END)
                log.seek(max(0, log.tell() - 1200))
                return clean(log.read(1200).decode("utf-8", "replace"), 700, multiline=True)
        except OSError:
            return ""

    @staticmethod
    def decision(state, trace):
        status = state.get("status")
        ask = state.get("pending_clarification")
        if status == "awaiting_clarification" and isinstance(ask, dict):
            return {"kind": "clarification", "request": ask["request_id"], "role": clean(ask.get("role"), 80),
                    "text": clean(ask.get("question"), 1000, multiline=True),
                    "hint": "Reply in the configured chat or answer with the Simon CLI."}
        if status == "awaiting_approval":
            steps = trace.get("next_steps") if isinstance(trace.get("next_steps"), list) else []
            return {"kind": "approval", "text": "Checkpoint needs approval.",
                    "hint": "Approve only in Simon. " + clean(steps[0] if steps else "", 400)}
        steps = trace.get("next_steps") if isinstance(trace.get("next_steps"), list) else []
        feedback = trace.get("feedback") if isinstance(trace.get("feedback"), list) else []
        if status == "stopped":
            reason = clean(state.get("stop_reason"), 300) or "Run stopped."
            if feedback:
                reason += "\nLast feedback: " + clean(feedback[-1], 200)
            return {"kind": "stopped", "text": reason,
                    "hint": "Simon: " + (clean(steps[-1], 300) if steps else "Inspect the run and follow its recovery guide.")}
        if status == "ready":
            failed = next((a for a in reversed(trace.get("actions") or []) if isinstance(a, dict) and a.get("failed")), None)
            reason = "Ready to resume. No controller is recorded as running."
            if failed:
                reason += " Last failure: " + clean(failed.get("failure"), 200)
            return {"kind": "ready", "text": reason,
                    "hint": "Resume with the Simon CLI."}
        return None

    @staticmethod
    def action(a, name):
        ro = a.get("recorded_outcome") if isinstance(a.get("recorded_outcome"), dict) else {}
        ap = a.get("applied") if isinstance(a.get("applied"), dict) else None
        tr = ap.get("transition") if ap and isinstance(ap.get("transition"), dict) else None
        item = {
            "id": a["action_id"], "stage": clean(a.get("stage"), 80), "gate": clean(a.get("gate"), 40),
            "role": clean(a.get("role"), 80), "attempt": a.get("attempt") if isinstance(a.get("attempt"), int) else None,
            "current": a.get("current") is True, "disposition": clean(a.get("disposition"), 60),
            "outcome": clean(ro.get("response_outcome"), 40), "route": clean(ro.get("route"), 80),
            "exit_code": ro.get("exit_code") if isinstance(ro.get("exit_code"), int) else None,
            "candidate": clean(ro.get("candidate_commit"), 40), "inspected": clean(ro.get("inspected_commit"), 40),
            "report": clean(ro.get("report_excerpt"), 500, multiline=True),
            "failed": a.get("failed") is True, "failure": clean(a.get("failure"), 300),
            "applied": ap and {"via": clean(ap.get("via"), 40), "status": clean(ap.get("status_after"), 40),
                               "stage": clean(ap.get("stage_after"), 80), "gate": clean(ap.get("gate_after"), 40),
                               "transition": tr and {"from": clean(tr.get("from"), 80), "to": clean(tr.get("to"), 80),
                                                     "route": clean(tr.get("route"), 80)}},
        }
        item["rev"] = hashlib.sha256(json.dumps([name, item], sort_keys=True).encode()).hexdigest()[:16]
        return item

    def step_draft(self, name, index, rev):
        detail = self.detail(name)
        steps = detail.get("steps", [])
        if not rev or rev != detail.get("path_rev") or type(index) is not int or not 0 <= index < len(steps):
            raise Changed("The path changed. Select the step again.")
        step = steps[index]
        current = next(i for i, s in enumerate(steps) if s["state"] == "current")
        template = frozen_template(Path(detail["run_dir"]), detail["run"]["digest"])
        spec = template.get("stages", {}).get(step["stage"], {})
        title = f'Step {index + 1} · {step["label"]}'
        lines = [f'Selected {title} ({step["state"]}) in {detail["launch"]["workflow"]} #{name[:8]}',
                 f'Current position: step {current + 1} · {steps[current]["label"]} ({detail["run"]["status"]})',
                 f'Stage: {step["stage"] or "end"} · Gate: {step["gate"]} · Role: {step["role"] or "none"}']
        if step["gate"] == "approval":
            lines.append("Requires explicit human approval of the reviewed checkpoint before continuing.")
        elif step["gate"] == "reviewer":
            lines.append("Reviews the proposed checkpoint before the workflow can advance.")
        elif step["gate"] == "worker":
            for key in ("inputs", "outputs"):
                if spec.get(key):
                    lines.append(f'Declared stage {key}: {clean(", ".join(spec[key]), 400)}')
        if index + 1 < len(steps):
            lines.append("Next on the displayed path: " + steps[index + 1]["label"])
        return title, "\n".join(lines)

    def draft(self, name, action, rev):
        """A bounded snapshot of exactly the displayed action. Refuses if it has changed since."""
        detail = self.detail(name)
        item = next((a for a in detail.get("actions", ()) if a["id"] == action), None)
        if not item:
            raise Gone()
        if item["rev"] != rev:
            raise Changed("This action changed after it was displayed. Review it again, then add it.")
        launch = detail["launch"]
        ap = item["applied"]
        if ap:
            move = (f'{ap["transition"]["from"]} → {ap["transition"]["to"]} via route {ap["transition"]["route"] or "-"}'
                    if ap["transition"] else "no stage change")
            applied = f'by {ap["via"]}: {move}; then {ap["status"]} at {ap["stage"]}/{ap["gate"]}'
        else:
            applied = "not applied (running, or no controller step recorded)"
        lines = [
            "Simon action evidence (read-only snapshot)",
            f'Workflow: {launch["workflow"]} · launch {name} · request {launch["id"]}',
            f'Run: {detail["run_dir"]}', f'Frozen definition digest: {detail["run"]["digest"]}',
            f'Action: {item["id"]} · attempt {item["attempt"]} · stage {item["stage"]} · gate {item["gate"]} · role {item["role"]}',
            f'Disposition: {item["disposition"]}',
            f'Recorded outcome: {item["outcome"] or "-"} (route {item["route"] or "-"}; exit {item["exit_code"]})',
            f'Applied transition: {applied}']
        if item["candidate"] or item["inspected"]:
            lines.append(f'Commits: candidate {item["candidate"] or "-"}; inspected {item["inspected"] or "-"}')
        if item["failed"]:
            lines.append("Failure: " + (item["failure"] or "recorded"))
        if item["report"]:
            lines += ["Report excerpt:", item["report"]]
        title = f'Simon · {launch["workflow"]} · {item["id"]} {item["role"]}'
        return clean(title, 160), truncate_bytes("\n".join(lines), MAX_DRAFT_BYTES)

    # ---- optional checkpoint review ----
    def review(self, name, expected):
        if not self.allow_review:
            raise Gone()
        entry, _, _ = self.require_record(name)
        run = entry / "run"
        status = self.cli("status", run)
        state = status["state"]
        pending = state.get("pending_approval") or {}
        if not expected or state.get("status") != "awaiting_approval" or pending.get("approval_id") != expected:
            raise Changed("This checkpoint changed. Refresh the run.")
        trace = self.cli("trace", run, "--json")
        reviewer = next((a for a in trace["actions"] if a["action_id"] == pending["review_action"]), {})
        base, commit = reviewer.get("baseline_commit"), pending["commit"]
        if (not all(re.fullmatch("[0-9a-f]{40,64}", x or "") for x in (base, commit))
                or reviewer.get("candidate_commit_input") != commit or state["accepted_commit"] != commit):
            raise Failed("The reviewed range is unavailable. Review with the Simon CLI.")
        # Compare immutable objects only. Do not execute external diff drivers or text converters.
        try:
            with tempfile.TemporaryFile() as output:
                subprocess.run(["/usr/bin/git", "--no-replace-objects", "diff", "--no-ext-diff",
                                "--no-textconv", "--no-color", "--no-renames", "--ignore-submodules=none",
                                base, commit, "--"], cwd=run / "worktree", env=self.env,
                               stdout=output, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                               timeout=10, check=True)
                if output.tell() > 128 * 1024:
                    raise Failed("This change is too large for the panel. Use the Simon CLI.")
                output.seek(0)
                patch = output.read().decode()
        except (OSError, UnicodeError, subprocess.SubprocessError):
            raise Failed("Cannot display this checkpoint. Review it with the Simon CLI.")
        if "Binary files " in patch or _BAD.search(patch):
            raise Failed("This change needs external review. Use the Simon CLI.")
        identity = {"id": expected, "commit": commit, "base": base, "digest": status["snapshot_digest"]}
        with self.lock:
            self.reviewed[name] = identity
        report = self.action(reviewer, name)
        return {**identity, "effect": approval_effect(run, status["snapshot_digest"], state),
                "verification": f'{report["role"]} · {report["outcome"]} · {report["report"] or "No report excerpt"}',
                "route": pending.get("route"), "reviewer": pending["review_action"], "patch": patch,
                "patch_id": hashlib.sha256(patch.encode()).hexdigest()}

    def diff_draft(self, name, selection):
        current = self.review(name, selection.get("id"))
        if any(current[k] != selection.get(k) for k in ("commit", "base", "digest", "patch_id")):
            raise Changed("The displayed diff changed. Review the checkpoint again.")
        title = f"Changes · {current['commit'][:10]}"
        entry, request, _ = self.require_record(name)
        task = clean(workspace.verified_task(entry, request), 300)
        header = (f'Task summary: {task}\nRun #{name[:8]} · {request["workflow"]} · isolated run worktree\n'
                  f'Reviewer record (excerpt): {current["verification"]}\n{current["effect"]}\n'
                  f'Proposed checkpoint {current["base"]} → {current["commit"]}\n')
        body = header + "Full checkpoint diff\n" + current["patch"]
        excerpt = len(body.encode()) > MAX_DRAFT_BYTES
        if excerpt:
            body = header + "Checkpoint diff excerpt only\n" + current["patch"]
        if excerpt:
            title += " (excerpt)"
        return title, truncate_bytes(body, MAX_DRAFT_BYTES), excerpt

    def approve(self, name, data):
        if not self.allow_review:
            raise Gone()
        entry, request, _ = self.require_record(name)
        # Consume the identity we actually displayed. The CLI checks it under the run lock.
        # Re-running trace and git here would make closing the viewer interrupt submission.
        with self.lock:
            review = self.reviewed.get(name)
            if not review or any(data.get(k) != v for k, v in review.items()):
                raise Changed("This checkpoint changed. Review it again.")
            key = (name, review["id"])
            if self.approving.get(key) == "pending":
                raise Failed("Approval already submitted. Check the run.")
            with (entry / "approval.log").open("ab") as log:
                proc = subprocess.Popen([self.config["simon"], "approve", entry / "run",
                                         "--expected-approval", review["id"], "--expected-commit", review["commit"],
                                         "--expected-digest", review["digest"]], cwd=entry, stdin=subprocess.DEVNULL,
                                        env=workspace.child_env(self.config, request["template"]),
                                        stdout=log, stderr=log, start_new_session=True)
            self.reviewed.pop(name)
            self.approving[key] = "pending"

        def finish():
            code = proc.wait()
            with self.lock:
                if code:
                    self.approving[key] = "failed"
                else:
                    self.approving.pop(key, None)

        threading.Thread(target=finish, daemon=True).start()
        return {"submitted": True}

    def attempt(self):
        with self.lock:
            key = "panel-" + secrets.token_hex(16)
            self.issued[key] = True
            while len(self.issued) > 64:
                del self.issued[next(iter(self.issued))]
        return key

    def start(self, attempt, key, task, choice=None, focus=None, fanout=None):
        if attempt not in self.issued:
            raise workspace.Refused(2, "invalid", "Unknown start attempt. Reload the panel and try again.")
        if key not in self.flows:
            raise workspace.Refused(2, "invalid", "That workflow is not configured for this folder.")
        generation, current, _ = self.focus
        if generation != focus:
            raise workspace.Refused(2, "invalid", "The active chat changed. Check the destination and try again.")
        if choice is not None and (self.threads is None or (choice == "current" and not current) or choice not in ("new", "current")):
            raise workspace.Refused(2, "invalid", "Choose an available chat.")
        destination = current if choice == "current" else choice
        return self.finish(attempt, key, task, 20.0, destination, fanout)

    def check(self, name):
        entry, request, _ = self.require_record(name)
        task = workspace.verified_task(entry, request)
        if task is None:
            raise workspace.Refused(4, "uncertain", "Cannot verify the saved task against its launch receipt.")
        return self.finish(request["id"], request["workflow"], task.encode(), 5.0, request.get("destination"), request.get("fanout"))

    def finish(self, idem, key, task, wait, destination, fanout=None):
        """Run workspace.start unchanged and describe every outcome. Never picks a new ID."""
        try:
            got = workspace.start(self.config, idem, key, task, wait, destination=destination, fanout=fanout)
            return {"result": "started", "replayed": got["replayed"], "launch": got["launch"]}
        except workspace.Refused as refusal:
            out = {"result": refusal.result, "error": clean(str(refusal), 500, multiline=True)}
            if refusal.recovery:
                out["recovery"] = clean(refusal.recovery, 500)
            if refusal.result != "invalid":
                out["launch"] = workspace.launch_id(idem)
            return out
        except OSError:
            return {"result": "uncertain", "launch": workspace.launch_id(idem),
                    "error": "Storage could not be read or written.",
                    "recovery": "Check the same request again before any new run."}
