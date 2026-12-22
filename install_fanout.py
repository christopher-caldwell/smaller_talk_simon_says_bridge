"""Opt a local test workspace into the offline fan-out example (deterministic scripts, no provider)."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess

import workspace


def install(config, project, key="fanout"):
    data = workspace.read_json(config)
    if key in data["workflows"]:
        raise ValueError(f"Workflow {key!r} is already registered")
    source = Path(__file__).resolve().parent / "fixtures/fanout-offline"
    shutil.copytree(source, project, ignore=shutil.ignore_patterns("README.md", "__pycache__"))
    for args in (["init", "-q"], ["add", "."],
                 ["-c", "user.name=Simon Fan-out", "-c", "user.email=fanout@example.invalid",
                  "-c", "commit.gpgsign=false", "commit", "-qm", "Offline fan-out example"]):
        subprocess.run(["git", *args], cwd=project, check=True)
    data["workflows"][key] = dict(project=str(project), template=str(project / "workflow.toml"))
    tmp = config.with_suffix(".fanout.tmp")
    with tmp.open("x") as f:
        tmp.chmod(0o600)
        json.dump(data, f, indent=2)
    try:
        workspace.load_config(tmp)
        tmp.replace(config)
    finally:
        tmp.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("project", type=Path, help="New directory under the panel project root")
    args = parser.parse_args()
    workspace.load_config(args.workspace)
    install(args.workspace.resolve(), args.project.resolve())
