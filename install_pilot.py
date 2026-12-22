"""Create an isolated, provider-free Magic pilot: private storage, project copies and workspace config.

    python3.13 install_pilot.py ROOT --simon /abs/simon-says --tools /abs/dir-with-magic-offline \\
        --projects /abs/handoff/projects --cases clean,low,post_failure [--chat ID] [--data-dir PROFILE]

ROOT must not exist. Each case project is copied (with its Git history) into ROOT/projects/CASE after
checking that it is a clean Git checkout with workflow.toml, so the originals are never used as run
sources. Workflow keys are `magic-CASE`. With --data-dir the bridge and panel manifests are written
for that disposable profile through configure.py. Nothing is started and no provider is contacted.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import configure
import workspace

CASE = workspace.KEY


def git_clean(project):
    status = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=project,
                            capture_output=True, text=True, check=True).stdout
    if status.strip():
        raise ValueError(f"{project} is not a clean Git checkout")


def install(root, simon, tools, projects, cases, chat, data_dir=None, review=True):
    root, simon, tools, projects = Path(root), Path(simon).resolve(strict=True), Path(tools).resolve(strict=True), Path(projects).resolve(strict=True)
    if not root.is_absolute() or root.exists():
        raise ValueError("ROOT must be a new absolute path")
    if not (tools / "magic-offline").is_file() or not os.access(tools / "magic-offline", os.X_OK):
        raise ValueError(f"{tools} must contain the executable magic-offline")
    if not cases or any(not CASE.fullmatch(c) for c in cases):
        raise ValueError("Give at least one case name")
    for case in cases:
        if not (projects / case / "workflow.toml").is_file():
            raise ValueError(f"{projects / case} has no workflow.toml")
        git_clean(projects / case)
    root.mkdir(parents=True, mode=0o700)
    flows = {}
    for case in cases:
        target = root / "projects" / case
        shutil.copytree(projects / case, target)
        git_clean(target)
        flows["magic-" + case] = dict(template=str(target / "workflow.toml"), project=str(target))
    config = root / "workspace.json"
    fd = os.open(config, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as file:
        json.dump(dict(schema=1, chat=chat, simon=str(simon), storage=str(root / "storage" / "runs"),
                       path=list(dict.fromkeys([str(tools), str(simon.parent)])), workflows=flows), file, indent=2)
    workspace.load_config(config)  # validates ownership, paths and the trusted tool directory
    if data_dir:
        configure.configure(config, root / "projects", Path(data_dir), "Magic pilot", review)
    return config


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("root", type=Path)
    parser.add_argument("--simon", type=Path, required=True)
    parser.add_argument("--tools", type=Path, required=True)
    parser.add_argument("--projects", type=Path, required=True)
    parser.add_argument("--cases", required=True)
    parser.add_argument("--chat", default="6f1d6c0e-0000-0000-0000-000000000000")
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--no-review-checkpoints", action="store_true")
    args = parser.parse_args()
    if sys.version_info < (3, 13):
        parser.error("Use Python 3.13 or newer.")
    try:
        path = install(args.root, args.simon, args.tools, args.projects, args.cases.split(","), args.chat,
                       args.data_dir, not args.no_review_checkpoints)
    except (OSError, ValueError, subprocess.SubprocessError, workspace.Refused) as error:
        parser.error(str(error))
    print(json.dumps({"workspace": str(path), "projects": str(args.root / "projects")}))
