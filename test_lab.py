"""Launch each scripted scenario via the same HTTP panel used in Smaller Talk."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from install_lab import install
from test_panel import CHAT, Panel, settle, start, write_config


def checkout(panel):
    _, result = start(panel, "checkout-lab", "Duplicate orders on retry")
    launch = result["launch"]
    d = settle(panel, launch, "awaiting_approval", tries=350)
    assert [c["name"] for c in d["children"]] == ["browser", "orders"]
    assert [a["outcome"] for a in d["actions"] if a["role"] == "reviewer"] == ["changes_required", "pass"]
    query = {"launch": launch, "id": d["decision"]["review"]}
    code, patch = panel.post("/api/review", query)
    assert code == 200 and "previous?.cartId === cartId" in patch["patch"]
    query.update({key: patch[key] for key in ("commit", "base", "digest", "patch_id")})
    assert panel.post("/api/approve", query)[0] == 202
    settle(panel, launch, "complete")
    print("checkout passed", flush=True)


def check(panel, case):
    task = case + "\nCultivate or Kodama’s Reach?"
    attempt, result = start(panel, "magic-lab", task)
    launch = result["launch"]
    assert start(panel, "magic-lab", task, attempt)[1]["launch"] == launch
    stopped = case == "persistent"
    d = settle(panel, launch, "stopped" if stopped else "complete", tries=350)
    actions = d["actions"]
    roles = [a["role"] for a in actions]
    assert roles.count("rebuild") == {"persistent": 3, "rerun": 1}.get(case, 0), roles
    assert roles.count("simulation") == roles.count("rebuild") + 1
    assert d["steps"][0]["mock"]
    root = Path(d["run_dir"]) / "worktree"
    assert (root / "research.md").exists() == (not stopped)
    if stopped:
        assert "analyzer" not in roles and "coordinator" not in roles
        assert actions[-1]["outcome"] == "blocked", actions[-1]
    elif case in ("parallel", "boundary", "failure"):
        assert {c["name"]: c["status"] for c in d["children"]} == {
            "answer": "complete", "maintenance": "stopped" if case == "failure" else "complete"}
        assert json.loads((root / "maintenance.json").read_text())["verified"] == (case != "failure")
    else:
        assert roles[-2:] == ["analyzer", "reporter"] and not d["children"]
    print(case, "passed", flush=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        config = base / "workspace.json"
        write_config(config, Path(sys.argv[1]).resolve(), base / "runs", CHAT, {})
        project = base / "fixture"
        install(config, project, delay=0)
        panel = Panel(config, base, options=("--review-checkpoints",))
        try:
            for scenario in sys.argv[2:] or ("checkout", "persistent", "parallel", "failure", "rerun", "clean", "boundary"):
                if scenario == "checkout":
                    checkout(panel)
                else:
                    check(panel, scenario)
            assert not subprocess.check_output(["git", "status", "--porcelain"], cwd=project)
        finally:
            panel.close()
