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
import math
import os
import pwd
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

FANOUT_ARGV = ["simon-says", "fanout", "run", "--config"]
FANOUT_CONFIG = re.compile(r"[A-Za-z0-9._-][A-Za-z0-9._/-]{0,199}")
MAX_FANOUT_WORKERS = 64
FANOUT_ARGV_TEXT = re.compile(r'argv\s*=\s*\[\s*"simon-says"\s*,\s*"fanout"\s*,\s*"run"\s*,\s*"--config"\s*,\s*"([^"\\]+)"\s*\]')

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


def fanout_config_name(text):
    """Config file named by a role that runs exactly `simon-says fanout run --config NAME`, else None.
    With tomllib the role must be a command role used as a stage worker; without it a
    comment-stripped textual match of the same argv is used (read-only, no authority)."""
    def good(name):
        parts = name.split("/") if isinstance(name, str) else []
        return (isinstance(name, str) and FANOUT_CONFIG.fullmatch(name) and not name.startswith("/")
                and all(part not in ("", ".", "..") for part in parts))
    try:
        import tomllib
    except ImportError:
        tomllib = None
    if tomllib is None:
        plain = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
        found = FANOUT_ARGV_TEXT.search(plain)
        return found.group(1) if found and good(found.group(1)) else None
    try:
        data = tomllib.loads(text)
    except ValueError:
        return None
    roles, stages = data.get("roles"), data.get("stages")
    if not isinstance(roles, dict) or not isinstance(stages, dict):
        return None
    used = {s.get("worker") for s in stages.values() if isinstance(s, dict)}
    for name, role in roles.items():
        argv = role.get("argv") if isinstance(role, dict) else None
        if (name in used and role.get("kind") == "command" and isinstance(argv, list) and len(argv) == 5
                and argv[:4] == FANOUT_ARGV and good(argv[4])):
            return argv[4]
    return None


def read_text(path, limit):
    """Bounded UTF-8 text of a regular, non-symlink file, or None."""
    try:
        if path.is_symlink() or not path.is_file():
            return None
        with path.open("rb") as stream:
            raw = stream.read(limit + 1)
        return raw.decode("utf-8") if len(raw) <= limit else None
    except (OSError, UnicodeError):
        return None


def fanout_info(template, project):
    """Fan-out launch limits from the trusted template and the project's own config.
    None: not a fan-out workflow. {"error": ...}: it is, but its settings cannot be read."""
    text = read_text(Path(template), 1 << 20)
    name = fanout_config_name(text) if text else None
    if not name:
        return None
    info = {"config": name}
    try:
        import tomllib
        project = Path(project)
        path = (project / name)
        if not _inside(Path(os.path.realpath(path)), project):
            raise ValueError("config path leaves the project")
        cfg_text = read_text(path, 64 * 1024)
        if cfg_text is None:
            raise ValueError("config is missing, not a regular file or too large")
        cfg = tomllib.loads(cfg_text)
        top = cfg.get("max_workers", 8)
        if type(top) is not int or not 1 <= top <= MAX_FANOUT_WORKERS:
            raise ValueError(f"max_workers must be 1 to {MAX_FANOUT_WORKERS}")
        info["max_workers"] = top
        defaults = {"workers": min(2, top), "peers": True}
        source = cfg.get("input", "fanout-input.json")
        saved = None
        if isinstance(source, str) and FANOUT_CONFIG.fullmatch(source) and ".." not in source.split("/"):
            body = read_text(project / source, 4096)
            try:
                saved = json.loads(body) if body else None
            except ValueError:
                saved = None
        if isinstance(saved, dict) and type(saved.get("workers")) is int and 1 <= saved["workers"] <= top:
            defaults["workers"] = saved["workers"]
            if isinstance(saved.get("peers"), bool):
                defaults["peers"] = saved["peers"]
        info.update(defaults=defaults)
    except ImportError:
        info["error"] = "Fan-out settings need Python 3.11 or newer."
    except (OSError, ValueError) as error:
        info["error"] = f"Fan-out settings unavailable: {error}"
    return info


def check_fanout(choice, info):
    """The user's frozen worker count and peer switch, validated against the project's limit."""
    if not info or info.get("error") or "max_workers" not in info:
        raise Refused(2, "invalid", (info or {}).get("error") or "This workflow does not offer fan-out settings.")
    if not isinstance(choice, dict) or set(choice) != {"workers", "peers"}:
        raise Refused(2, "invalid", "Fan-out settings are workers and peers.")
    workers, peers = choice["workers"], choice["peers"]
    if type(workers) is not int or not 1 <= workers <= info["max_workers"]:
        raise Refused(2, "invalid", f"Choose 1 to {info['max_workers']} workers.")
    if type(peers) is not bool:
        raise Refused(2, "invalid", "Peers must be on or off.")
    return {"workers": workers, "peers": peers}


def simon_shim(config):
    """Private directory whose only entry is simon-says -> the configured binary.
    Role argv uses the bare name, so fan-out must resolve exactly this build."""
    try:
        config["storage"].parent.mkdir(parents=True, exist_ok=True)
        folder = private_dir(private_dir(config["storage"]) / "bin")
        link, target = folder / "simon-says", str(config["simon"])
        if not (link.is_symlink() and os.readlink(link) == target):
            temp = folder / f".simon-says.{os.getpid()}"
            temp.unlink(missing_ok=True)
            temp.symlink_to(target)
            os.replace(temp, link)
        return str(folder)
    except (OSError, Refused):
        return str(config["simon"].parent)


def child_env(config, template=None):
    """Environment for Simon children: unchanged unless the config names trusted tool directories
    or the workflow runs fan-out (then the configured simon-says leads PATH)."""
    first = []
    if template is not None:
        text = read_text(Path(template), 1 << 20)
        if text and fanout_config_name(text):
            first = [simon_shim(config)]
    path = first + list(config.get("path", []))
    if not path:
        return None
    env = dict(os.environ)
    # Smaller Talk clears USER. Claude uses it to find the macOS Keychain login.
    if sys.platform == "darwin" and not env.get("USER"):
        env["USER"] = pwd.getpwuid(os.getuid()).pw_name
    env["PATH"] = ":".join(path + [env.get("PATH") or "/usr/bin:/bin"])
    return env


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


def write_json(path, value):
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as file:
        json.dump(value, file, ensure_ascii=False, indent=1)
        file.flush()
        os.fsync(file.fileno())
    os.replace(tmp, path)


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


def initialized(entry):
    state = read_json(entry / "run" / "state.json")
    return isinstance(state, dict) and "state" in state


def result(entry, request, replayed):
    out = {"schema": 1, "result": "started", "replayed": replayed, "id": request["id"],
           "workflow": request["workflow"], "launch": entry.name, "run_dir": str(entry / "run")}
    if "fanout" in request:
        out["fanout"] = request["fanout"]
    return out


def valid_destination(value):
    return isinstance(value, str) and (value == "new" or CHAT.fullmatch(value) is not None)


def start(config, idem, key, task, wait=30.0, *, destination=None, fanout=None):
    if not math.isfinite(wait) or wait < 0:
        raise Refused(2, "invalid", "wait must be finite and nonnegative")
    if not ID.fullmatch(idem):
        raise Refused(2, "invalid", "id must be 1-128 of letters, digits . _ : -")
    if key not in config["workflows"]:
        raise Refused(2, "invalid", "unknown workflow key; configured: " + ", ".join(sorted(config["workflows"])))
    try:
        text = task.decode("utf-8")
    except UnicodeDecodeError:
        raise Refused(2, "invalid", "task must be UTF-8")
    if not text.strip() or len(task) > MAX_TASK or "\0" in text:
        raise Refused(2, "invalid", f"task must be nonblank, contain no NUL and be at most {MAX_TASK} bytes")
    if "automatic" in config:
        prepare_automatic(config, key)
    flow = config["workflows"][key]
    request = {"schema": 1, "id": idem, "workflow": key, "chat": config["chat"], **flow,
               "task_sha256": hashlib.sha256(task).hexdigest(), "task_bytes": len(task)}
    context = None
    if fanout is not None:
        # The plain task stays the user-visible record. Frozen choices travel in a separate
        # context file and in the request, so replay, retry and reconnect see the same launch.
        request["fanout"] = check_fanout(fanout, fanout_info(flow["template"], flow["project"]))
        context = json.dumps({"simon_fanout": request["fanout"], "task": text}, ensure_ascii=False).encode("utf-8")
        if len(context) > MAX_TASK:
            raise Refused(2, "invalid", f"task is too long once fan-out settings are added (limit {MAX_TASK} bytes)")
    # Preserve the transport binding. A per-run conversation is an additional
    # part of launch identity, never a replacement for the workspace owner.
    if destination is not None:
        if not valid_destination(destination):
            raise Refused(2, "invalid", "Choose a new chat or a saved chat for this task.")
        request["destination"] = destination
    config["storage"].parent.mkdir(parents=True, exist_ok=True)
    storage = private_dir(config["storage"])
    entry = private_dir(private_dir(storage / "launches") / launch_id(idem))
    with open(entry / "lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # serializes racing callers and restarts
        recorded = read_json(entry / "request.json")
        if recorded is not None:
            if recorded != request:
                raise Refused(3, "conflict", "this ID was already used with a different task, workflow, chat or configuration",
                              "Use a new ID for new input, or restore the original input to replay.")
            return resume_launch(entry, recorded, wait)
        if any((entry / name).exists() for name in ("request.json", "task.txt", "context.json", "launch.json", "launch.log", "run")):
            raise Refused(4, "uncertain", "launch directory has leftovers but no request record",
                          f"Inspect {entry} but do not delete it. Once you have confirmed no simon-says process uses it, retry with a NEW ID.")
        fd = os.open(entry / "task.txt", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as file:
            file.write(task)
            file.flush()
            os.fsync(file.fileno())
        if context is not None:
            fd = os.open(entry / "context.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as file:
                file.write(context)
                file.flush()
                os.fsync(file.fileno())
        write_json(entry / "request.json", request)
        return launch(config, entry, request, wait)


def resume_launch(entry, request, wait):
    state = read_json(entry / "launch.json")
    keep = f"Inspect {entry} but do not delete it. Once you have confirmed no simon-says process uses it, retry with a NEW ID."
    # Once a request exists, a missing intent could also mean lost evidence.
    # Only the first caller may spawn. A replay must never guess.
    if not isinstance(state, dict) or state.get("state") not in ("launching", "started", "failed"):
        raise Refused(4, "uncertain", "launch record is missing or invalid", keep)
    pid = state.get("pid")
    if pid is not None and (type(pid) is not int or not 0 < pid < 2**31):
        raise Refused(4, "uncertain", "invalid launch process id", keep)
    if state["state"] == "failed":
        raise Refused(4, "failed", state.get("error", "launch failed"), "Fix the cause, then retry with a NEW ID. Evidence: " + str(entry))
    if state["state"] == "started" and not initialized(entry):
        raise Refused(4, "uncertain", "launch was recorded as started but its run state is missing or unreadable", keep)
    if state["state"] == "started" or initialized(entry):
        if state["state"] != "started":
            write_json(entry / "launch.json", {**state, "state": "started"})
        return result(entry, request, True)
    return pending(entry, request, state, wait)


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def pending(entry, request, state, wait, replayed=True, proc=None):
    """A launch was spawned but Simon has not produced a run state yet."""
    pid = state.get("pid")
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if initialized(entry):
            write_json(entry / "launch.json", {**state, "state": "started"})
            return result(entry, request, replayed)
        # A child we just spawned stays a zombie until polled, which kill(0) cannot see.
        exited = proc.poll() is not None if proc else pid and not alive(pid)
        if exited:
            break
        time.sleep(0.2)
    else:
        raise Refused(4, "uncertain", "Simon was started but has not initialized the run yet",
                      "Retry the same command later; it will confirm from the run's own state.")
    if initialized(entry):
        write_json(entry / "launch.json", {**state, "state": "started"})
        return result(entry, request, replayed)
    error = "Simon exited before initializing the run; see " + str(entry / "launch.log")
    write_json(entry / "launch.json", {**state, "state": "failed", "error": error})
    raise Refused(4, "failed", error, "Fix the cause, then retry with a NEW ID. Evidence: " + str(entry))


def launch(config, entry, request, wait):
    state = {"state": "launching", "at": time.time()}
    write_json(entry / "launch.json", state)  # intent first: a crash after this is "uncertain"
    log = os.open(entry / "launch.log", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        proc = subprocess.Popen(
            [config["simon"], "run", request["template"], "--project", request["project"],
             "--run-dir", entry / "run", "--context",
             entry / ("context.json" if "fanout" in request else "task.txt")],
            stdin=subprocess.DEVNULL, stdout=log, stderr=log, cwd=entry, env=child_env(config, request["template"]),
            close_fds=True, start_new_session=True)
    except OSError as error:
        message = f"could not execute simon-says: {error}"
        write_json(entry / "launch.json", {**state, "state": "failed", "error": message})
        raise Refused(4, "failed", message, "Fix the cause, then retry with a NEW ID.")
    finally:
        os.close(log)
    state["pid"] = proc.pid
    write_json(entry / "launch.json", state)
    return pending(entry, request, state, wait, False, proc)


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
