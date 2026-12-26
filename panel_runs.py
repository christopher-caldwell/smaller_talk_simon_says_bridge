"""Workspace operations for the local run viewer. No HTTP or desktop lifecycle code."""
import hashlib
import json
import os
from pathlib import Path
import re
import fanout_view
import workspace
from progress import frozen_template
from viewer import Changed, Failed, Gone, clean
from workspace_view import WorkspacePanel
import launches

MAX_DRAFT_BYTES = 8192

def truncate_bytes(text, limit, marker="\n[truncated]"):
    data = text.encode("utf-8")
    if len(data) <= limit:
        return text
    return data[: max(limit - len(marker.encode()), 0)].decode("utf-8", "ignore") + marker


class Panel(WorkspacePanel):
    def __init__(self, config, root, config_path):
        super().__init__(config, root, config_path)
        self.chat = config["chat"]
        self.flows = {k: f for k, f in config["workflows"].items() if workspace._inside(Path(f["project"]), root)
                      or (config.get("automatic") == root and k == workspace.EXAMPLE)}
        self.inbox = ""
        self.focus = (None, "", "")
        self.threads = None
        self.selected_thread = ""
        self.allow_review = False

    def set_focus(self, msg):
        chat = msg.get("chat")
        saved = isinstance(chat, str) and workspace.CHAT.fullmatch(chat)
        self.focus = (msg.get("focus"), chat if saved else "", clean(msg.get("chat_title"), 80) if saved else "")

    def focus_info(self):
        generation, chat, title = self.focus
        return {"focus": generation, "saved": bool(chat), "current_title": title}

    # ---- static view ----
    def info(self):
        flows = self.workflows()
        if self.config.get("automatic"):
            for flow in flows:
                key = flow["key"]
                if key == workspace.EXAMPLE:
                    flow.update(example=True, label="Three-worker example", steps=[])
                else:
                    flow["label"] = workspace.workflow_title(key, flow["project"])
            flows.sort(key=lambda f: (bool(f.get("example")), f["label"].casefold()))
        return {"automatic": "automatic" in self.config or "inventory" in self.config, "workspace": self.config.get("label", self.root.name or str(self.root)), "root": str(self.root),
                "config": os.path.basename(self.config_path), "chat": self.chat, "workflows": flows,
                "inbox": self.inbox, "can_route": self.threads is not None, **self.focus_info(),
                "threads": self.threads, "selected_thread": self.selected_thread, "max_task": workspace.MAX_TASK}

    def accepts(self, request):
        if self.direct_answer(request):
            return "destination" not in request
        return request.get("chat") == self.chat and (
            "destination" not in request or workspace.valid_destination(request["destination"]))

    def direct_answer(self, request):
        return "inventory" in self.config and "chat" not in request

    def summary(self, name, entry, request, created):
        row = super().summary(name, entry, request, created)
        if self.config.get("automatic"):
            row["workflow"] = workspace.workflow_title(request["workflow"], request["project"])
        return row

    def detail(self, name):
        out = super().detail(name)
        if not out.get("readonly"):
            out["routed"] = bool(self.require_record(name)[1].get("destination"))
        return out

    def finish(self, idem, key, task, wait, binding, fanout=None):
        if "automatic" in self.config:
            try:
                workspace.prepare_automatic(self.config, key)
            except workspace.Refused as error:
                raise launches.Refused(error.code, error.result, str(error)) from error
        return super().finish(idem, key, task, wait, binding, fanout)

    def binding(self, choice, focus):
        generation, current, _ = self.focus
        if generation != focus:
            raise launches.Refused(2, "invalid", "The active chat changed. Check the destination and try again.")
        if choice is not None and (self.threads is None or (choice == "current" and not current) or choice not in ("new", "current")):
            raise launches.Refused(2, "invalid", "Choose an available chat.")
        destination = current if choice == "current" else choice
        return {"chat": self.chat, **({"destination": destination} if destination else {})}

    def question(self, name, request_id):
        entry, request, _ = self.require_record(name)
        if self.direct_answer(request):
            raise Gone()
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
