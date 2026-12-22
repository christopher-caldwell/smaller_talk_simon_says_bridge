"""A run's observed path and its unambiguous next steps. Never selects a route."""
import json
import re
import tomllib


def _name(value):
    return value[:80] if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]+", value) else ""


def _step(stage, gate, role="", state="future"):
    label = {"reviewer": "Review", "approval": "Approval", "unblocker": "Unblock",
             "complete": "Complete"}.get(gate, stage)
    return dict(label=label, stage=stage, gate=gate, role=role, state=state, actions=[], route="")


def _path(template, stage, gate, transitions=0, route=None):
    """Following the success path is safe only up to an undecided branch or cycle."""
    stages = template.get("stages")
    limit = template.get("max_stage_transitions")
    seen = set()
    steps = []
    while stage and stage not in seen and len(steps) < 32 and isinstance(stages, dict):
        if stage == "complete":
            steps.append(_step("", "complete"))
            break
        seen.add(stage)
        spec = stages.get(stage)
        if not isinstance(spec, dict) or not _name(spec.get("worker")):
            break
        if gate == "worker":
            steps.append(_step(stage, gate, _name(spec["worker"])))
        if gate in ("worker", "reviewer") and _name(spec.get("reviewer")):
            steps.append(_step(stage, "reviewer", _name(spec["reviewer"])))
        if spec.get("approval_required") is True:
            steps.append(_step(stage, "approval"))
        routes = spec.get("routes")
        if routes:
            if not isinstance(routes, dict):
                break
            # A pending approval already names its route. A proposal in review does not.
            if route:
                stage = _name(routes.get(route))
            elif all(target == spec.get("on_pass") for target in routes.values()):
                stage = _name(spec.get("on_pass"))
            else:
                break
        else:
            stage = _name(spec.get("on_pass"))
        transitions += 1
        if isinstance(limit, int) and transitions + (stage != "complete") > limit:
            break
        gate, route = "worker", None
    return steps


def preview_steps(template):
    return _path(template, _name(template.get("start")), "worker")


def frozen_template(run_dir, digest):
    # Simon verifies the snapshot on status/trace. Never substitute today's template
    # if the snapshot is missing, too large to preview, or belongs to another run.
    path = run_dir / "snapshot.json"
    try:
        if digest and not path.is_symlink() and path.is_file():
            with path.open("rb") as f:
                raw = f.read((8 << 20) + 1)
            if len(raw) <= 8 << 20:
                snapshot = json.loads(raw)
                if isinstance(snapshot, dict) and snapshot.get("sha256") == digest:
                    template = snapshot.get("template")
                    if isinstance(template, str):
                        return tomllib.loads(template)
    except (OSError, ValueError, RecursionError):
        pass
    return {}


def run_steps(run_dir, trace, actions, digest):
    """Project sanitized Panel.action rows. Past means visited, not approved."""
    steps = []
    state = trace["state"]
    previous_ask = False
    for action in actions:
        stage, gate = action["stage"], action["gate"]
        if not stage or not gate or "?" in (stage, gate):
            continue  # A preparing action can precede its packet.
        if not (previous_ask and steps[-1]["stage"] == stage and steps[-1]["gate"] == gate):
            steps.append(_step(stage, gate, action["role"], "past"))
        steps[-1]["actions"].append(action["id"])
        applied = action.get("applied") or {}
        transition = applied.get("transition") or {}
        steps[-1]["route"] = transition.get("route", "")
        previous_ask = applied.get("status") == "awaiting_clarification"
        if applied.get("status") == "awaiting_approval":
            steps.append(_step(stage, "approval", state="past"))

    status = state.get("status")
    template = frozen_template(run_dir, digest)
    if status == "complete":
        return _with_kinds(steps + [_step("", "complete", state="current")], template)

    stage = _name(state.get("stage"))
    gate = "approval" if status == "awaiting_approval" else _name(state.get("gate"))
    pending = state.get("pending_approval") or {}
    path = [] if gate == "unblocker" else _path(
        template, stage, gate, state.get("stage_transitions", 0), _name(pending.get("route")))
    current = path.pop(0) if path and path[0]["gate"] == gate else _step(stage, gate)
    # A self-transition begins another visit to the same worker.
    if steps and (steps[-1]["stage"], steps[-1]["gate"]) == (stage, gate) and not (
            (actions[-1].get("applied") or {}).get("transition")):
        current = steps.pop()
    current["state"] = "current"
    if status == "stopped" or (trace.get("current_action") or {}).get("failed"):
        path = []
    return _with_kinds(steps + [current] + path, template)


def _with_kinds(steps, template):
    roles = template.get("roles", {})
    for step in steps:
        role = roles.get(step["role"]) if isinstance(roles, dict) else None
        kind = role.get("kind") if isinstance(role, dict) else None
        if kind == "command" and role.get("argv") == ["python3", "-B", "adapter.py", "mock-agent"]:
            step["mock"] = True
            kind = "agent"
        step["kind"] = kind if kind in ("agent", "command") else "gate"
    return steps


def approval_effect(run, digest, state):
    pending = state.get("pending_approval") or {}
    path = _path(frozen_template(run, digest), _name(state.get("stage")), "approval",
                 state.get("stage_transitions", 0), _name(pending.get("route")))
    target = path[1] if len(path) > 1 else None
    effect = "resumes the run"
    if target:
        effect = "completes the run" if target["gate"] == "complete" else "starts " + target["stage"]
    return f"Approval saves this checkpoint and immediately {effect}. External effects may be irreversible."


def topology(template, steps):
    """Display only frozen names and declared destinations, never commands or prompts."""
    stages = template.get("stages")
    start = _name(template.get("start"))
    if not isinstance(stages, dict) or start not in stages or len(stages) > 128:
        return None  # Keep the observed path when a reliable map isn't available.
    nodes, links = [], []
    for name, spec in stages.items():
        if not _name(name) or not isinstance(spec, dict):
            return None
        gates = [_step(name, "worker", _name(spec.get("worker")))]
        if _name(spec.get("reviewer")):
            gates.append(_step(name, "reviewer", spec["reviewer"]))
        if spec.get("approval_required"):
            gates.append(_step(name, "approval"))
        routes = spec.get("routes", {})
        if not isinstance(routes, dict) or len(routes) > 64:
            return None
        destinations = {}
        for label, target in routes.items():
            if not _name(label) or not _name(target):
                return None
            destinations.setdefault(target, []).append(label)
        default = _name(spec.get("on_pass"))
        if default:
            destinations.setdefault(default, [])
        for gate in gates:
            gate["key"] = name + "/" + gate["gate"]
        for a, b in zip(gates, gates[1:]):
            links.append(dict(source=a["key"], target=b["key"], labels=[]))
        for target in sorted(destinations, key=lambda t: t != default):
            if target not in stages and target != "complete":
                return None
            links.append(dict(source=gates[-1]["key"], target="end" if target == "complete" else target + "/worker",
                              labels=destinations[target]))
        nodes.extend(gates)
    if any(edge["target"] == "end" for edge in links):
        nodes.append(dict(_step("", "complete"), key="end"))
    keys = {node["key"] for node in nodes}
    previous = None
    for step in steps:
        key = "end" if step["gate"] == "complete" else step["stage"] + "/" + step["gate"]
        if key not in keys:
            nodes.append(dict(step, key=key))
            keys.add(key)
        if previous and not any(e["source"] == previous and e["target"] == key for e in links):
            links.append(dict(source=previous, target=key, labels=[]))
        previous = key
    return dict(start=start + "/worker", nodes=_with_kinds(nodes, template), links=links)
