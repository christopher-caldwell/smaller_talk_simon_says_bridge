"""Opt a local test workspace into the isolated mock workflows."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess

import workspace


def install(config, project, delay=3):
    data = workspace.read_json(config)
    if {"magic-lab", "checkout-lab"}.intersection(data["workflows"]):
        raise ValueError("A lab workflow is already registered")
    shutil.copytree(Path(__file__).with_name("lab"), project, ignore=shutil.ignore_patterns("__pycache__"))
    (project / "settings.json").write_text(json.dumps({"simon": data["simon"], "delay": delay}))
    for args in (["init", "-q"], ["add", "."],
                 ["-c", "user.name=Simon Lab", "-c", "user.email=lab@example.invalid",
                  "-c", "commit.gpgsign=false", "commit", "-qm", "Isolated UI fixtures"]):
        subprocess.run(["git", *args], cwd=project, check=True)
    data["workflows"]["magic-lab"] = dict(project=str(project), template=str(project / "workflow.toml"))
    data["workflows"]["checkout-lab"] = dict(project=str(project), template=str(project / "checkout.toml"))
    tmp = config.with_suffix(".lab.tmp")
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
