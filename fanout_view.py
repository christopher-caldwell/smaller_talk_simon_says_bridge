"""Read-only view of fan-out groups: provenance, workers, communication, results and recovery text.

Everything is read from the parent run directory (`groups/GROUP/…`) and from `simon-says trace`.
Nothing here writes, signals a process or decides a route. Message text is untrusted: it is
bounded and control-stripped, and the page renders it with textContent only. Python 3.11+.
"""
import json
import os
from pathlib import Path
import re
import shlex

import workspace

GROUP = re.compile(r"[A-Za-z0-9_-]{1,100}-v[0-9]{1,6}(?:-correction-[0-9]{1,4})?")
MEMBER = re.compile(r"[a-z][a-z0-9_-]{0,31}")
ACTION = re.compile(r"action-[0-9]{1,9}")
SHOWN = 40
MAX_GROUPS = 8
MAX_MEMBERS = 64
KINDS = {"note", "question", "answer", "unresolved"}
LIVE = {"running", "preparing", "initializing", "approval_checking", "adoption_checking"}
CACHEABLE = {"complete", "stopped", "awaiting_clarification", "awaiting_approval"}


def _clean(value, limit, multiline=False):
    from panel_runs import clean  # imported late: panel_runs imports this module
    return clean(value, limit, multiline)


def _json(path, limit):
    text = workspace.read_text(path, limit)
    if text is None:
        return None
    try:
        value = json.loads(text)
    except (ValueError, RecursionError):
        return None
    return value if isinstance(value, dict) else None


def _text(value, limit):
    return value if isinstance(value, str) and len(value) <= limit else None


def read_group(path, name):
    """The frozen group identity, or None when missing or malformed."""
    raw = _json(path / "group.json", 256 * 1024)
    if not raw or raw.get("schema") not in (1, 2) or raw.get("id") != name:
        return None
    members = raw.get("members")
    ok = (all(_text(raw.get(k), 200) for k in ("run_id", "stage", "origin_action", "baseline", "plan_sha256"))
          and type(raw.get("workers")) is int and 1 <= raw["workers"] <= MAX_MEMBERS
          and type(raw.get("visit")) is int and type(raw.get("peers")) is bool
          and isinstance(members, list) and 1 <= len(members) <= MAX_MEMBERS
          and ACTION.fullmatch(raw["origin_action"]))
    if not ok:
        return None
    clean_members = []
    for m in members:
        if not (isinstance(m, dict) and isinstance(m.get("id"), str) and MEMBER.fullmatch(m["id"])):
            return None
        owns = m.get("owns") if isinstance(m.get("owns"), list) else []
        excludes = m.get("excludes") if isinstance(m.get("excludes"), list) else []
        clean_members.append({
            "id": m["id"], "purpose": _clean(m.get("purpose"), 300), "result": _clean(m.get("result"), 300),
            "interface": _clean(m.get("interface"), 400),
            "owns": [_clean(x, 200) for x in owns[:20]], "excludes": [_clean(x, 200) for x in excludes[:20]]})
    if len({m["id"] for m in clean_members}) != len(clean_members):
        return None
    return {"id": name, "run_id": raw["run_id"], "stage": _clean(raw["stage"], 80), "visit": raw["visit"],
            "origin_action": raw["origin_action"], "baseline": _clean(raw["baseline"], 64),
            "workers": raw["workers"], "peers": raw["peers"], "plan": _clean(raw["plan_sha256"], 64)[:12],
            "members": clean_members}


def disposition(exchange, rows):
    if exchange.get("stale"):
        return "stale"
    if exchange.get("abandoned"):
        return "abandoned"
    if exchange.get("kind") == "question" and any(r.get("reply_to") == exchange.get("id") for r in rows):
        return "answered"
    return "delivered" if exchange.get("delivered") else "recorded"


def ledger_path(path):
    mailbox = path / "mailbox"
    if mailbox.is_dir() and not mailbox.is_symlink():
        return mailbox / "ledger.json"
    return path / "ledger.json"


def communication(path, members):
    """Counts and the newest exchanges. Bodies are bounded excerpts for the inspector only."""
    ledger = _json(ledger_path(path), 4 << 20)
    names = {m["id"] for m in members} | {"coordinator"}
    if not ledger or not isinstance(ledger.get("exchanges"), list):
        return {"total": 0, "calls": 0, "counts": {}, "rows": [], "available": ledger is not None or ledger_path(path).exists()}
    rows = [e for e in ledger["exchanges"] if isinstance(e, dict) and e.get("kind") in KINDS
            and e.get("from") in names and e.get("to") in names][:1000]
    counts = {"notes": 0, "questions": 0, "answered": 0, "answers": 0, "unresolved": 0, "open": 0,
              "escalated": 0, "stale": 0, "abandoned": 0}
    shown = []
    for e in rows:
        state = disposition(e, rows)
        kind = e["kind"]
        counts["notes"] += kind == "note"
        counts["questions"] += kind == "question"
        counts["answers"] += kind == "answer"
        counts["unresolved"] += kind == "unresolved"
        counts["answered"] += state == "answered"
        counts["open"] += kind == "question" and state in ("recorded", "delivered")
        counts["escalated"] += bool(e.get("escalated")) and kind == "question"
        counts["stale"] += state == "stale"
        counts["abandoned"] += state == "abandoned"
    for e in rows[-SHOWN:]:
        on_behalf = e.get("on_behalf_of")
        shown.append({"seq": e.get("seq") if type(e.get("seq")) is int else 0, "id": _clean(e.get("id"), 64),
                      "from": e["from"], "to": e["to"], "kind": e["kind"], "state": disposition(e, rows),
                      "reply_to": _clean(e.get("reply_to"), 64) or None, "escalated": bool(e.get("escalated")),
                      "on_behalf_of": on_behalf if on_behalf in names else None,
                      "at": (e.get("at_ms") // 1000) if type(e.get("at_ms")) is int else 0,
                      "text": _clean(e.get("body"), 400, multiline=True)})
    calls = ledger.get("coordinator_calls")
    return {"available": True, "total": len(rows), "calls": calls if type(calls) is int else 0,
            "counts": counts, "rows": shown, "truncated": len(rows) > SHOWN}


def result_of(path):
    """What the supervisor recorded when it gathered accepted results, if it got that far."""
    raw = _json(path / "collect.json", 1 << 20)
    if not raw or not isinstance(raw.get("members"), list):
        return None
    members = []
    for m in raw["members"][:MAX_MEMBERS]:
        if not (isinstance(m, dict) and isinstance(m.get("member"), str) and MEMBER.fullmatch(m["member"])):
            continue
        changed = m.get("changed") if isinstance(m.get("changed"), list) else []
        members.append({"id": m["member"], "commit": _clean(m.get("child_commit"), 64)[:12],
                        "changed": [_clean(c.get("path") if isinstance(c, dict) else None, 200) for c in changed[:20]],
                        "changed_total": len(changed)})
    return {"members": members}


def _member_state(child):
    if not child:
        return "waiting"
    status = child["status"]
    return {"complete": "complete", "awaiting_clarification": "needs_answer", "awaiting_approval": "needs_approval",
            "stopped": "stopped", "ready": "ready"}.get(status, "working" if status in LIVE else "unreadable")


def _child_trace(panel, path):
    state_file = path / "state.json"
    key = (str(state_file), state_file.stat().st_mtime_ns, state_file.stat().st_size)
    cache = panel.__dict__.setdefault("fan_cache", {})
    if key in cache:
        return cache[key]
    trace = panel.cli("trace", str(path), "--json")
    if trace.get("run_dir") != str(path):
        raise ValueError("trace belongs to another run")
    if trace["state"].get("status") in CACHEABLE:
        if len(cache) > 64:
            cache.clear()
        cache[key] = trace
    return trace


def _read_child(panel, directory, group, member, gdir):
    path = gdir / "children" / member["id"]
    state = path / "state.json"
    if path.is_symlink() or not path.is_dir():
        return None, None
    try:
        if state.is_symlink() or not state.is_file() or state.stat().st_size > 8 << 20:
            return {"status": "unreadable", "reason": "state is not readable"}, None
        record = workspace.read_json(state)
        tree = record["worktree"]
        if (tree["run_dir"] != str(path) or tree["baseline"] != group["baseline"]
                or tree["source"] != str(directory / "worktree")):
            return {"status": "unreadable", "reason": "does not match this group's baseline or source"}, None
        trace = _child_trace(panel, path)
    except (OSError, KeyError, ValueError, TypeError, RecursionError):
        return {"status": "unreadable", "reason": "state is still initializing or cannot be read"}, None
    except Exception as error:  # Panel's Failed from the CLI
        return {"status": "unreadable", "reason": _clean(str(error), 120)}, None
    st = trace["state"]
    child = {"status": _clean(st.get("status"), 40), "stage": _clean(st.get("stage"), 80),
             "gate": _clean(st.get("gate"), 40), "stop_reason": _clean(st.get("stop_reason"), 300),
             "accepted": _clean(st.get("accepted_commit"), 64), "pending": None}
    ask = st.get("pending_clarification")
    if child["status"] == "awaiting_clarification" and isinstance(ask, dict):
        child["pending"] = {"kind": "clarification", "request": _clean(ask.get("request_id"), 80),
                            "role": _clean(ask.get("role"), 80), "text": _clean(ask.get("question"), 600, multiline=True)}
    elif child["status"] == "awaiting_approval":
        child["pending"] = {"kind": "approval", "text": "A worker checkpoint needs separate approval in Simon."}
    return child, (record, trace, path)


def groups_view(panel, directory, raw_actions, run_id):
    """Groups under RUN/groups with verified provenance, plus map-compatible child rows."""
    from progress import run_steps
    root = directory / "groups"
    if root.is_symlink() or not root.is_dir():
        return None
    parents = {a["action_id"]: a for a in raw_actions if isinstance(a, dict) and ACTION.fullmatch(str(a.get("action_id")))}
    try:
        with os.scandir(root) as entries:
            names = sorted(e.name for e in entries if GROUP.fullmatch(e.name) and e.is_dir(follow_symlinks=False))[:MAX_GROUPS]
    except OSError:
        return None
    out, map_children = [], []
    for name in names:
        gdir = root / name
        group = read_group(gdir, name)
        if not group:
            proposals = sum(1 for f in gdir.glob("plan-proposal-*.json")) if gdir.is_dir() else 0
            out.append({"id": name, "phase": "planning", "verified": False, "members": [], "plan_proposals": proposals,
                        "note": "No frozen plan yet. The coordinator is planning, or its plan was rejected: see the parent's last report."})
            continue
        origin = parents.get(group["origin_action"])
        verified = bool(origin and group["run_id"] == run_id and _clean(origin.get("stage"), 80) == group["stage"])
        group["verified"] = verified
        group["origin"] = {"run": _clean(run_id, 64)[:12], "stage": group["stage"], "visit": group["visit"],
                           "action": group["origin_action"], "role": _clean((origin or {}).get("role"), 80)}
        members = []
        for member in group["members"]:
            child, loaded = _read_child(panel, directory, group, member, gdir) if verified else (None, None)
            entry = dict(member, state=_member_state(child), child=child,
                         path=f"groups/{name}/children/{member['id']}")
            if loaded:
                record, trace, path = loaded
                rows = [panel.action(a, str(path)) for a in trace.get("actions", [])
                        if isinstance(a, dict) and ACTION.fullmatch(str(a.get("action_id")))]
                panel.subtitles(path, rows)
                for row in rows:
                    row["ref"] = f"groups/{name}/children/{member['id']}/{row['id']}"
                steps = run_steps(path, trace, rows, record["snapshot_digest"])
                map_children.append(dict(name=member["id"], owner=group["origin_action"], steps=steps, actions=rows,
                                         baseline=group["baseline"], accepted=child["accepted"],
                                         stop_reason=child["stop_reason"], status=child["status"]))
            members.append(entry)
        group["members"] = members
        group["communication"] = communication(gdir, members)
        group["result"] = result_of(gdir)
        states = [m["state"] for m in members]
        if any(s in ("needs_answer", "needs_approval", "stopped", "ready", "unreadable") for s in states):
            group["phase"] = "needs_attention"
        elif all(s == "complete" for s in states):
            group["phase"] = "collected" if group["result"] else "collecting"
        elif any(s == "working" for s in states):
            group["phase"] = "working"
        else:
            group["phase"] = "starting"
        out.append(group)
    if not out:
        return None
    return {"groups": out, "children": map_children}


def recovery(directory, groups, parent_status):
    """Exact commands as text. The panel never runs them: recovery stays in Simon."""
    q = lambda p: shlex.quote(str(p))
    ident = lambda g, m: (f"SIMON_COORD_DIR={q(directory / 'groups' / g['id'])} SIMON_COORD_MEMBER={m['id']} "
                          'SIMON_BIN="$(command -v simon-says)"')
    steps = []
    stopped_children = False
    for group in groups:
        for m in group.get("members", []):
            child = m.get("child") or {}
            path = directory / m["path"]
            if m["state"] == "needs_answer" and child.get("pending"):
                rid = child["pending"]["request"]
                steps.append({"title": f"{m['id']} asked a question",
                              "text": "Answer it in the chat that received it, or with the commands below. Resume with the worker's own "
                                      "identity variables so its coordination helper still works.",
                              "commands": [f"simon-says answer {q(path)} --request {rid} --stdin",
                                           f"{ident(group, m)} simon-says resume {q(path)} --after-answer {rid}"]})
            elif m["state"] == "needs_approval":
                steps.append({"title": f"{m['id']} needs approval",
                              "text": "Inspect the worker's checkpoint and approve only its exact commit in Simon.",
                              "commands": [f"simon-says trace {q(path)}"]})
            elif m["state"] in ("stopped", "ready", "unreadable"):
                stopped_children = True
                steps.append({"title": f"{m['id']} did not finish ({child.get('status', 'unreadable')})",
                              "text": "Read its trace first. Reset only after confirming its processes exited; Git reset does not undo external effects.",
                              "commands": [f"simon-says trace {q(path)}",
                                           f"simon-says reset {q(path)} --acknowledge-external-effects",
                                           f"{ident(group, m)} simon-says resume {q(path)}"]})
    if parent_status == "stopped":
        steps.append({"title": "Resume the fan-out stage",
                      "text": "After every worker is complete, reset and resume the parent. The frozen plan and finished workers are reused; "
                              "nothing completed is dispatched again. Provider processes started by a cancelled worker can outlive the parent: check before resetting."
                              + (" Some workers above are not complete yet." if stopped_children else ""),
                      "commands": [f"simon-says reset {q(directory)} --acknowledge-external-effects",
                                   f"simon-says resume {q(directory)}"]})
    return steps


def attention(groups):
    """Worker decisions a human can act on, for the page and for chat routing."""
    found = []
    for group in groups:
        for m in group.get("members", []):
            pending = (m.get("child") or {}).get("pending")
            if pending:
                found.append(dict(pending, member=m["id"], group=group["id"]))
    return found


def waiting_children(directory):
    """Cheap list-view check: does any worker run record a decision for a human? Reads state files only."""
    root = directory / "groups"
    if root.is_symlink() or not root.is_dir():
        return False
    try:
        for group in sorted(e.name for e in os.scandir(root) if GROUP.fullmatch(e.name) and e.is_dir(follow_symlinks=False))[:MAX_GROUPS]:
            kids = root / group / "children"
            if kids.is_symlink() or not kids.is_dir():
                continue
            for member in sorted(e.name for e in os.scandir(kids) if MEMBER.fullmatch(e.name) and e.is_dir(follow_symlinks=False))[:MAX_MEMBERS]:
                record = _json(kids / member / "state.json", 2 << 20)
                state = record.get("state") if record else None
                if isinstance(state, dict) and state.get("status") in ("awaiting_clarification", "awaiting_approval"):
                    return True
    except OSError:
        return False
    return False
