"""Deterministic workspace launch operation. Used by the chat bridge's callers.

    python3 workspace.py start --config workspace.json --id IDEMPOTENCY_ID --workflow KEY < task.txt

Prints one JSON object. Exit 0: started or replayed. 2: invalid input or config.
3: the ID was used with different input. 4: failed or uncertain launch (see "recovery").
The task is freeform UTF-8 on stdin and is passed only as Simon's --context file.
"""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

import simon_ui

ID = re.compile(r"[A-Za-z0-9._:-]{1,128}")
KEY = re.compile(r"[A-Za-z0-9._-]{1,40}")
CHAT = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
MAX_TASK = 32 * 1024  # Simon's own --context limit
FIELDS = {"schema", "chat", "simon", "storage", "workflows"}
OPTIONAL = {"path"}


class Refused(Exception):
    def __init__(self, code, result, error, recovery=None):
        super().__init__(error)
        self.code, self.result, self.recovery = code, result, recovery


def _abs(value, what):
    if not isinstance(value, str) or not os.path.isabs(value):
        raise Refused(2, "invalid", f"{what} must be an absolute path")
    return Path(os.path.realpath(value))


def _inside(a, b):
    return a == b or b in a.parents


def load_config(path):
    """Read the trusted workspace config. Only its owner may be able to change it."""
    path = Path(path)
    try:
        info = path.stat()
        if info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise Refused(2, "invalid", "config must be owned by you and not group/world writable")
        raw = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError) as error:
        raise Refused(2, "invalid", f"cannot read config: {error}")
    if not isinstance(raw, dict) or not FIELDS <= set(raw) <= FIELDS | OPTIONAL or raw.get("schema") != 1:
        raise Refused(2, "invalid", "config needs exactly: " + ", ".join(sorted(FIELDS)) + " (schema 1), and optionally path")
    if not isinstance(raw["chat"], str) or not CHAT.fullmatch(raw["chat"]):
        raise Refused(2, "invalid", "chat must be the existing Smaller Talk chat ID")
    simon = _abs(raw["simon"], "simon")
    if not (simon.is_file() and os.access(simon, os.X_OK)):
        raise Refused(2, "invalid", "simon must be an executable file")
    storage = _abs(raw["storage"], "storage")
    workflows = {}
    if not isinstance(raw["workflows"], dict) or not raw["workflows"]:
        raise Refused(2, "invalid", "workflows must map keys to template and project")
    for key, item in raw["workflows"].items():
        if not KEY.fullmatch(key) or not isinstance(item, dict) or set(item) != {"template", "project"}:
            raise Refused(2, "invalid", f"workflow {key!r} needs exactly template and project")
        template, project = _abs(item["template"], key + " template"), _abs(item["project"], key + " project")
        if not template.is_file() or not project.is_dir():
            raise Refused(2, "invalid", f"workflow {key!r}: template must be a file and project a directory")
        if _inside(storage, project) or _inside(project, storage) or _inside(template, storage):
            raise Refused(2, "invalid", f"storage must be outside workflow {key!r} project and template")
        workflows[key] = {"template": str(template), "project": str(project)}
    config = {"chat": raw["chat"], "simon": simon, "storage": storage, "workflows": workflows}
    if "path" in raw:
        config["path"] = trusted_path(raw["path"])
    return config


def check_binding(config, chat, root):
    """A helper installed for one chat and folder refuses a workspace configured for others."""
    if chat != config["chat"]:
        raise Refused(2, "invalid", f"This was installed for chat {chat}. Choose the workspace for that chat "
                                    "or reinstall from the workspace's own inbox.")
    root = Path(os.path.realpath(root))
    if not root.is_dir() or not all(_inside(Path(f["project"]), root) for f in config["workflows"].values()):
        raise Refused(2, "invalid", f"Every workflow project must be inside {root}.")


# Automatic installs only look for workflow definitions. Never load a program,
# a tool search path or a workspace configuration from the user's project.
EXAMPLE = "three-workers-example"


def project_flows(root, example):
    flows = {}
    try:
        children = sorted(root.iterdir())
    except OSError:
        children = []
    for folder in [root, *children]:
        if folder != root and (folder.name.startswith(".") or folder.is_symlink() or not folder.is_dir()):
            continue
        template = folder / "workflow.toml"
        git = folder / ".git"
        if template.is_symlink() or not template.is_file() or git.is_symlink() or not git.exists():
            continue
        # Key by the relative location, so adding or renaming a sibling never remaps an existing run.
        key = "project" if folder == root else "folder-" + launch_id(folder.name)
        flows[key] = {"template": str(template), "project": str(folder)}
    if not flows or example.is_dir():
        flows[EXAMPLE] = {"template": str(example / "workflow.toml"), "project": str(example)}
    return flows


def workflow_title(key, project):
    if key == EXAMPLE:
        return "Three workers"
    return " ".join(Path(project).name.split())[:40]


def automatic_config(root, chat, data, simon):
    if not chat or not CHAT.fullmatch(chat) or not root or not data or not simon:
        raise Refused(2, "invalid", "Open Simon Says from the project you installed it in.")
    root = _abs(str(root), "project")
    data = _abs(str(data), "settings")
    simon = _abs(str(simon), "Simon Says")
    if not root.is_dir() or _inside(data, root) or _inside(root, data):
        raise Refused(2, "invalid", "Choose a project folder separate from your app data.")
    if not simon.is_file() or not os.access(simon, os.X_OK):
        raise Refused(2, "invalid", "Choose the Simon Says program on your Mac.")
    if (root / "simon.toml").exists():
        engine = simon_ui.load(simon).launches
        try:
            config = engine.discover(root, simon)
            config.pop("previous")  # Never expose unrelated legacy chat records in a paired host.
            return {**config, "chat": chat}
        except engine.Refused as error:
            raise Refused(error.code, error.result, str(error)) from error
    base = data / launch_id(chat + "/" + str(root))
    flows = project_flows(root, base / "example")
    return {"chat": chat, "simon": simon, "storage": base / "runs", "workflows": flows,
            "automatic": root, "path": [str(base / "tools")]}


def prepare_automatic(config, key):
    """Prepare only on Start. Nothing in a user's project is created or committed here."""
    root = config["automatic"]
    base = config["storage"].parent
    if key != EXAMPLE and project_flows(root, base / "example").get(key) != config["workflows"][key]:
        raise Refused(2, "invalid", "This workflow moved. Reopen the panel to refresh the list.")
    base.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    private_dir(base)
    python = private_dir(base / "tools") / "python3"
    with open(base / ".setup", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not python.is_symlink() or os.readlink(python) != sys.executable:
            tmp = python.with_name(".python3")
            tmp.unlink(missing_ok=True)
            tmp.symlink_to(sys.executable)
            os.replace(tmp, python)
        example = base / "example"
        if key != EXAMPLE or example.is_dir():
            return
        # Create the example in isolation. Publish only a complete Git baseline.
        with tempfile.TemporaryDirectory(dir=base) as temp:
            repo = Path(temp) / "example"
            shutil.copytree(Path(__file__).parent / "fixtures/fanout-offline", repo)
            try:
                for args in (["init", "-q"], ["add", "."], ["-c", "user.name=Simon Says",
                        "-c", "user.email=example@example.invalid", "-c", "commit.gpgSign=false",
                        "commit", "-qm", "Three-worker example"]):
                    subprocess.run(["/usr/bin/git", "-c", "core.hooksPath=/dev/null", *args],
                                   cwd=repo, check=True, capture_output=True, timeout=10)
            except (OSError, subprocess.SubprocessError):
                raise Refused(2, "invalid", "Simon needs Git to run this example. Install Git and try again.")
            repo.rename(example)


def trusted_path(value):
    """Absolute tool directories a workflow's commands may resolve, owned by you and not shared-writable."""
    if not isinstance(value, list) or not 1 <= len(value) <= 8:
        raise Refused(2, "invalid", "path must list 1-8 absolute tool directories")
    found = []
    for item in value:
        folder = _abs(item, "path entry")
        info = folder.stat() if folder.is_dir() else None
        if info is None or info.st_uid != os.getuid() or info.st_mode & 0o022 or ":" in str(folder):
            raise Refused(2, "invalid", f"path entry {folder} must be a directory owned by you and not group/world writable")
        if str(folder) not in found:
            found.append(str(folder))
    return found


def private_dir(path):
    path.mkdir(mode=0o700, exist_ok=True)
    info = path.stat()
    if info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise Refused(2, "invalid", f"{path} must be private (owner-only, mode 0700)")
    return path


def request_prefix(run):
    return hashlib.sha256(os.fsencode(run)).hexdigest()[:24] + "."


def launch_id(idem):
    return hashlib.sha256(idem.encode()).hexdigest()[:32]


def read_json(path):
    try:
        return json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return None


def verified_task(entry, request):
    """Return the original bounded task only if it still matches the launch receipt."""
    path = entry / "task.txt"
    try:
        if path.is_symlink() or not path.is_file():
            return None
        with path.open("rb") as stream:
            raw = stream.read(MAX_TASK + 1)
        if len(raw) <= MAX_TASK and hashlib.sha256(raw).hexdigest() == request.get("task_sha256"):
            return raw.decode("utf-8")
    except (OSError, UnicodeError):
        pass
    return None


def valid_destination(value):
    return isinstance(value, str) and (value == "new" or CHAT.fullmatch(value) is not None)


def child_env(config, template=None):
    if not config:
        return None
    return simon_ui.load(config["simon"]).launches.child_env(config, template)


def start(config, idem, key, task, wait=30.0, *, destination=None, fanout=None):
    if destination is not None and not valid_destination(destination):
        raise Refused(2, "invalid", "Choose a new chat or a saved chat for this task.")
    if "automatic" in config and key in config["workflows"]:
        prepare_automatic(config, key)
    binding = {"chat": config["chat"]}
    if destination is not None:
        binding["destination"] = destination
    engine = simon_ui.load(config["simon"]).launches
    try:
        return engine.start(config, idem, key, task, wait, binding=binding, fanout=fanout)
    except engine.Refused as error:
        raise Refused(error.code, error.result, str(error), error.recovery) from error


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("start", help="start a configured workflow with the task read from stdin")
    one.add_argument("--config", required=True)
    one.add_argument("--id", required=True, help="caller-supplied idempotency ID")
    one.add_argument("--workflow", required=True)
    one.add_argument("--wait", type=float, default=30.0, help="seconds to wait for Simon to initialize")
    one.add_argument("--workers", type=int, help="fan-out workflows only: exact worker count (frozen with the launch)")
    one.add_argument("--peers", choices=("on", "off"), default="on", help="fan-out workflows only: direct peer messages")
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
        task = sys.stdin.buffer.read(MAX_TASK + 1)
        fanout = None if args.workers is None else {"workers": args.workers, "peers": args.peers == "on"}
        out = start(config, args.id, args.workflow, task, args.wait, fanout=fanout)
        code = 0
    except OSError as error:
        out = {"schema": 1, "result": "uncertain", "error": str(error),
               "recovery": "Check storage and inspect the existing run before retrying this ID."}
        code = 4
    except Refused as refusal:
        out = {"schema": 1, "result": refusal.result, "error": str(refusal)}
        if refusal.recovery:
            out["recovery"] = refusal.recovery
        code = refusal.code
    print(json.dumps(out, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
