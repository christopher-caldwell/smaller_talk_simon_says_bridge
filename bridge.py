"""Optional local chat adapter. The CLI owns every workflow decision."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import select
import subprocess
import sys
import time

import simon_ui
import workspace


def emit(**message):
    print(json.dumps(message, ensure_ascii=False), flush=True)


def display(text):
    return "".join(c if c.isprintable() or c in "\n\t" else " " for c in text)


def thread_title(entry, request):
    # Only use the first line of the original task for the chat list.
    task = workspace.verified_task(entry, request) or ""
    for line in task.splitlines():
        title = " ".join(display(line).split())[:80].strip()
        if title:
            return title
    return f'{request["workflow"]} · #{entry.name[:8]}'


class Run:
    def __init__(self, simon, label, directory, strict=True, env=None):
        self.simon = simon
        self.env = env
        self.label = label
        self.path = Path(directory).resolve(strict=strict)
        self.prefix = workspace.request_prefix(self.path)
        self.last = None
        self.child = None
        self.routing = {}
        self.noun = "Run"

    def status(self):
        data = subprocess.check_output([self.simon, "status", self.path],
                                       stdin=subprocess.DEVNULL, timeout=10, env=self.env)
        return json.loads(data)

    def event(self, key, text):
        emit(type="request", id=self.prefix + key, kind="event",
             author="Simon · " + self.label, text=text, **self.routing)

    def refresh(self):
        if self.child and self.child.poll() is not None:
            if self.child.returncode:
                self.event(self.last_resume + ".failed",
                           "Resume exited with an error. Inspect the run before continuing.")
            self.child = None
        record = self.status()
        state = record["state"]
        status = state["status"]
        question = state.get("pending_clarification")
        key = (status, record["next_action"], question and question["request_id"])
        if key == self.last:
            return
        self.last = key
        if status == "awaiting_clarification":
            role = display(question["role"]).splitlines()[0]
            emit(type="request", kind="question", id=self.prefix + question["request_id"],
                 author=(self.label + " · " + role)[:80],
                 text=display(question["question"]), **self.routing)
        elif status == "awaiting_approval" and self.routing:
            # Give the conversation the decision boundary, never the patch or an approval control.
            pending = state["pending_approval"]
            effect = "Approval saves the checkpoint and resumes execution."
            if sys.version_info >= (3, 11):
                simon_ui.load(self.simon)
                from progress import approval_effect
                effect = approval_effect(self.path, record["snapshot_digest"], state)
            self.event(f'{record["next_action"]}.awaiting_approval',
                       f'{display(pending["stage"])} passed review. Waiting for separate approval in Simon. {effect}')
        elif status in ("complete", "awaiting_approval", "stopped"):
            text = {"complete": f"{self.noun} complete.", "stopped": f"{self.noun} stopped. Inspect the run.",
                    "awaiting_approval": "Waiting for separate approval in Simon."}[status]
            self.event(f'{record["next_action"]}.{status}', text)

    def recorded(self, request, text):
        # Simon drops answers from active state on stage advance. The audit receipt
        # can confirm an old delivery, but never authorizes another dispatch.
        digest = hashlib.sha256(text.encode()).hexdigest()
        with (self.path / "events.jsonl").open("rb") as events:
            for line in events:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if (event.get("event") == "clarification_answered"
                        and event.get("request_id") == request
                        and event.get("answer_sha256") == digest):
                    return True
        return False

    def answer(self, message):
        request = message["id"].removeprefix(self.prefix)
        if not re.fullmatch(r"clr-[0-9a-f]{32}", request):
            return
        text = message["text"]
        record = self.status()
        state = record["state"]
        pending = state.get("pending_clarification") or {}
        if pending.get("request_id") == request:
            result = subprocess.run([self.simon, "answer", self.path, "--request", request,
                                     "--stdin"], input=text.encode(), stdout=subprocess.DEVNULL, env=self.env)
            if result.returncode:
                self.event(request + ".refused",
                           "Simon refused the reply. Inspect the run and reconnect to retry.")
                return
        else:
            # A reconnect can fall between saving an answer and starting resume.
            answers = state.get("clarifications", [])
            last = answers[-1] if answers else {}
            if not (last.get("request_id") == request and last["answer"] == text
                    and state["status"] == "ready"
                    and last["action_id"] == f'action-{record["next_action"] - 1}'):
                if self.recorded(request, text):
                    emit(type="ack", id=message["id"])
                else:
                    self.event(request + ".stale", "Reply does not match a pending question.")
                return
        if not self.child or self.child.poll() is not None:
            # The CLI checks the request again under its run lock. A closed chat
            # must not kill the controller or leave its output attached to our pipe.
            self.last_resume = request
            self.child = subprocess.Popen(
                [self.simon, "resume", self.path, "--after-answer", request],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, start_new_session=True, env=self.env)
        emit(type="ack", id=message["id"])


class Launched(Run):
    """A run registered by workspace.start. Identity is its canonical run path, as for --run;
    one unreadable run is reported once and retried, never fatal to the others."""

    def __init__(self, simon, entry, request, env=None):
        label = f'{request["workflow"]}:{request["id"]}'[:60]
        if re.fullmatch(r"panel-[0-9a-f]{32}", request["id"]):
            label = f'{request["workflow"]} · #{entry.name[:8]}'
        super().__init__(simon, label, entry / "run", strict=False, env=env)
        if "destination" in request:
            self.routing = dict(thread=entry.name, destination=request["destination"],
                                thread_title=thread_title(entry, request))
        self.entry = entry
        self.workflow = request["workflow"]
        self.announced = False
        self.done = False
        self.failures = 0
        self.reported = None
        self.retry_at = 0
        self.registry = None  # the main loop's run table; fan-out workers are added to it
        self.kids = {}
        self.groups = {}

    def refresh(self):
        if time.time() < self.retry_at:
            return
        if self.done:
            # A stopped parent can still have workers waiting for an answer; summarize once they end.
            if self.kids and any(not g["summary"] for g in self.groups.values()):
                try:
                    self.follow_fanout()
                except Exception:
                    self.retry_at = time.time() + 30
            return
        try:
            self.observe()
            self.failures, self.reported = 0, None
        except Exception as error:
            self.failures += 1
            if self.failures >= 3:
                self.retry_at = time.time() + 30
                if self.reported != str(error):
                    self.reported = str(error)
                    self.event("error", "Cannot read this run's status. Inspect the run directory.")

    def observe(self):
        if not (self.path / "state.json").exists():
            launch = workspace.read_json(self.entry / "launch.json") or {}
            if launch.get("state") == "failed":
                self.event("start.failed", "Simon did not start this run. Check its launch log.")
                self.done = True
            return
        if not self.announced:
            title = self.routing.get("thread_title")
            self.event("started", f"Started · {title}" if title else "Started workflow " + self.workflow + ".")
            self.announced = True
        super().refresh()
        self.follow_fanout()
        if self.last and self.last[0] in ("complete", "stopped"):
            self.done = True

    def follow_fanout(self):
        """Register each verified fan-out worker run so its questions reach the same conversation.
        Only provenance-checked children of this run's own groups are followed; no bodies are relayed."""
        root = self.path / "groups"
        if self.registry is None or root.is_symlink() or not root.is_dir():
            return
        simon_ui.load(self.simon)
        import fanout_view
        for gid in sorted(e.name for e in os.scandir(root) if fanout_view.GROUP.fullmatch(e.name)
                          and e.is_dir(follow_symlinks=False))[:fanout_view.MAX_GROUPS]:
            group = workspace.read_json(root / gid / "group.json")
            if not (isinstance(group, dict) and group.get("id") == gid and type(group.get("workers")) is int
                    and isinstance(group.get("members"), list)):
                continue
            group_name = "The team" if self.workflow == workspace.EXAMPLE else gid
            if gid not in self.groups:
                self.groups[gid] = {"summary": False}
                count = group["workers"]
                self.event(gid + ".fanout", f'{group_name} has {count} {"worker" if count == 1 else "workers"}. '
                           f'Peer messages are {"on" if group.get("peers") else "off"}.')
            ids = [m.get("id") for m in group["members"] if isinstance(m, dict)]
            for member in ids:
                path = root / gid / "children" / str(member)
                if not (isinstance(member, str) and fanout_view.MEMBER.fullmatch(member)) or path in self.kids \
                        or path.is_symlink() or not (path / "state.json").is_file():
                    continue
                record = workspace.read_json(path / "state.json")
                tree = record.get("worktree") if isinstance(record, dict) else None
                if not (isinstance(tree, dict) and tree.get("run_dir") == str(path)
                        and tree.get("source") == str(self.path / "worktree")):
                    continue
                kid = Worker(self.simon, path, f"{self.label} · {member}", member, self.routing, self.env,
                             root / gid)
                self.kids[path] = kid
                self.registry[kid.prefix] = kid
            state = self.groups[gid]
            if not state["summary"] and ids and all(self.kids.get(root / gid / "children" / str(m)) is not None
                                                    and self.kids[root / gid / "children" / str(m)].done for m in ids):
                state["summary"] = True
                ledger = workspace.read_json(fanout_view.ledger_path(root / gid)) or {}
                rows = [e for e in ledger.get("exchanges", []) if isinstance(e, dict)] if isinstance(ledger, dict) else []
                asked = sum(e.get("kind") == "question" for e in rows)
                answered = sum(e.get("kind") in ("answer", "unresolved") for e in rows)
                questions = "question" if asked == 1 else "questions"
                replies = "reply" if answered == 1 else "replies"
                self.event(gid + ".summary", f"{group_name} finished with {asked} {questions} and {answered} {replies}.")

    def answer(self, message):
        try:
            super().answer(message)
        except Exception:
            self.event("answer.error", "Could not deliver the reply. Inspect the run and retry.")


class Worker(Run):
    """One fan-out worker's own run. It reports decisions and its end state to the parent's conversation."""

    def __init__(self, simon, path, label, member, routing, env, group_dir):
        # A worker resumed after a question needs the same identity its supervisor gave it, or its
        # coordination helper cannot tell who it is.
        env = dict(os.environ if env is None else env)
        env.update(SIMON_COORD_DIR=str(group_dir), SIMON_COORD_MEMBER=member, SIMON_BIN=str(simon))
        super().__init__(simon, label, path, strict=False, env=env)
        self.routing = routing
        self.noun = f"Worker {member}"
        self.done = False
        self.failures = 0
        self.retry_at = 0

    def refresh(self):
        if self.done or time.time() < self.retry_at:
            return
        try:
            super().refresh()
            self.failures = 0
            if self.last and self.last[0] in ("complete", "stopped"):
                self.done = True
        except Exception:
            self.failures += 1
            if self.failures >= 3:
                self.retry_at = time.time() + 30

    def answer(self, message):
        try:
            super().answer(message)
        except Exception:
            self.event("answer.error", "Could not deliver the reply to this worker. Inspect its run and retry.")


class Workspace:
    """Follows only runs that workspace.start registered in this workspace's private storage."""

    def __init__(self, simon, config):
        self.simon, self.config = simon, config
        self.dir = config["storage"] / "launches"
        self.seen = set()

    def discover(self, runs):
        try:
            names = [e.name for e in os.scandir(self.dir) if e.is_dir(follow_symlinks=False)]
        except FileNotFoundError:
            return
        for name in names:
            if name in self.seen or not re.fullmatch(r"[0-9a-f]{32}", name):
                continue
            entry = self.dir / name
            request = workspace.read_json(entry / "request.json")
            if "inventory" in self.config and isinstance(request, dict) and "chat" not in request:
                # Browser launches do not opt in to chat delivery.
                self.seen.add(name)
                continue
            if not (isinstance(request, dict) and all(isinstance(request.get(k), str)
                                                      for k in ("id", "workflow", "chat"))
                    and ("destination" not in request or workspace.valid_destination(request["destination"]))):
                if (entry / "request.json").exists():  # present but unreadable or malformed: say so once
                    self.seen.add(name)
                    emit(type="request", id=name[:24] + ".unreadable", kind="event", author="Simon",
                         text="A registered launch record is unreadable and is ignored.")
                continue  # still being created
            self.seen.add(name)
            if request["chat"] != self.config["chat"] or workspace.launch_id(request["id"]) != name:
                continue
            flow = self.config["workflows"].get(request["workflow"])
            if not flow and "automatic" in self.config:
                # A workflow may have been added since the background helper started.
                flows = workspace.project_flows(self.config["automatic"], self.config["storage"].parent / "example")
                flow = flows.get(request["workflow"])
            if (not flow or entry.joinpath("run").is_symlink() or not workspace.ID.fullmatch(request["id"])
                    or any(request.get(key) != flow[key] for key in ("template", "project"))):
                continue
            run = Launched(self.simon, entry, request, workspace.child_env(self.config, flow["template"]))
            if "automatic" in self.config:
                run.label = workspace.workflow_title(request["workflow"], request["project"])
            run.registry = runs
            runs[run.prefix] = run


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--simon", type=Path, help="required unless --workspace supplies it")
    parser.add_argument("--run", nargs=2, action="append", default=[],
                        metavar=("LABEL", "DIRECTORY"))
    parser.add_argument("--data", type=Path, help="private extension data folder")
    parser.add_argument("--workspace", help="workspace config; follows runs started with workspace.py")
    parser.add_argument("--chat", help="chat ID of this binding; must match the workspace config")
    parser.add_argument("--project-root", type=Path,
                        help="with --workspace and --chat, require every workflow project inside this folder")
    args = parser.parse_args()
    if args.project_root and not (args.workspace or args.data):
        parser.error("--project-root needs --workspace or --data")
    if not args.run and not args.workspace and not args.data:
        parser.error("give --workspace and/or --run")
    follow = None
    if args.workspace or args.data:
        try:
            if args.workspace:
                config = workspace.load_config(args.workspace)
                if args.project_root:
                    workspace.check_binding(config, args.chat, args.project_root)
                if args.data:
                    args.simon = config["simon"]  # Preserve the original custom installation.
            else:
                config = workspace.automatic_config(args.project_root, args.chat, args.data, args.simon)
        except workspace.Refused as refusal:
            parser.error(str(refusal))
        if args.chat != config["chat"]:
            parser.error("--chat must equal the workspace config's chat")
        args.simon = args.simon or config["simon"]
        follow = Workspace(args.simon.resolve(strict=True), config)
    if not args.simon:
        parser.error("--simon is required with --run")
    runs = {}
    for label, path in args.run:
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,40}", label):
            parser.error("use a short, distinct label for each run")
        run = Run(args.simon.resolve(strict=True), label, path)
        if run.prefix in runs or any(r.label == label for r in runs.values()):
            parser.error("duplicate run or label")
        runs[run.prefix] = run

    # Unbuffered reads keep a hello and several replayed answers in one pipe
    # write from getting stranded behind select().
    with os.fdopen(0, "rb", buffering=0, closefd=False) as pipe:
        if json.loads(pipe.readline()) != {"type": "hello", "protocol": 1}:
            raise SystemExit("unsupported chat protocol")
        while True:
            if follow:
                follow.discover(runs)
            for run in list(runs.values()):
                run.refresh()
            if select.select([pipe], [], [], 2)[0]:
                line = pipe.readline()
                if not line:
                    return
                message = json.loads(line)
                if message["type"] == "answer":
                    prefix, _, _ = message["id"].partition(".")
                    if run := runs.get(prefix + "."):
                        run.answer(message)


if __name__ == "__main__":
    main()
