"""Offline package checks. Run with python3.13 -B test_package.py."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

import package
import workspace

HERE = Path(__file__).resolve().parent
CHAT, OTHER = "6f1d6c0e-0000-0000-0000-000000000000", "6f1d6c0e-0000-0000-0000-000000000001"


def run(argv, stdin=b""):
    return subprocess.run([sys.executable, "-B", *map(str, argv)], input=stdin, capture_output=True, timeout=30)


def check(root):
    copy = root / "installed copy"
    with tarfile.open(package.build(root / "assets")) as archive:
        archive.extractall(copy, filter="data")
    manifest = json.loads((copy / "extension.json").read_text())
    assert sorted(p.relative_to(copy).as_posix() for p in copy.rglob("*") if p.is_file()) == \
        sorted(["extension.json", *manifest["files"]])
    assert sorted(p.name for p in (HERE / "panel_web").iterdir()) == \
        sorted(f.removeprefix("panel_web/") for f in manifest["files"] if f.startswith("panel_web/"))
    with tarfile.open(package.build(root / "release", HERE / "package.py")) as archive:
        release = json.load(archive.extractfile("extension.json"))
        assert not any(s["name"] == "simon" for s in release["settings"])
        skill = archive.extractfile("skills/simon/SKILL.md").read()
        assert skill.startswith(b"---\nname: simon\ndescription: ")
        assert b"docs/implementation/authoring-guide.md" in skill and b"bin/simon-says" in skill
        assert "assistant-reference.md" not in archive.getnames()
        assert archive.getmember("bin/simon-says").mode == 0o755
        assert all("{package}/bin/simon-says" in release[k]["args"] for k in ("panel", "chat"))
        assert set(archive.getnames()) == {"extension.json", *release["files"]}
    # The listed files are enough to import both helpers.
    for helper in ("bridge.py", "panel.py"):
        done = run([copy / helper, "--help"])
        assert done.returncode == 0, done.stderr

    projects, outside = root / "projects", root / "outside"
    for folder in (projects / "one", outside):
        folder.mkdir(parents=True)
    template = root / "workflow.toml"
    template.write_text("")

    def config(project):
        path = root / "workspace.json"
        path.write_text(json.dumps(dict(schema=1, chat=CHAT, simon=sys.executable, storage=str(root / "store"),
                                        workflows={"w": dict(template=str(template), project=str(project))})))
        path.chmod(0o600)
        return path

    def bridge(path, chat, *extra):
        return run([copy / "bridge.py", "--workspace", path, "--chat", chat, *extra],
                   b'{"type":"hello","protocol":1}\n')

    def panel(path, *extra):
        opened = json.dumps(dict(type="open", protocol=1, project=str(projects))).encode() + b"\n"
        return run([copy / "panel.py", "--workspace", path, "--project-root", projects, *extra], opened)

    # Both helpers can start from the package with just the host's project and chat.
    data = root / "profile data"
    options = ("--data", data, "--simon", sys.executable)
    assert bridge("", CHAT, "--project-root", projects, *options).returncode == 0
    assert b'"ready"' in panel("", "--chat", CHAT, *options).stdout
    assert not data.exists()
    assert (copy / "fixtures/fanout-offline/workflow.toml").is_file()

    good = config(projects / "one")
    done = bridge(good, CHAT, "--project-root", projects)
    assert done.returncode == 0, done.stderr
    assert b'"ready"' in panel(good, "--chat", CHAT).stdout
    for done in (bridge(good, OTHER, "--project-root", projects), panel(good, "--chat", OTHER)):
        assert done.returncode != 0
        assert b"installed for chat " + OTHER.encode() in done.stderr, done.stderr

    # An existing setup always takes precedence and keeps its original binding.
    assert b'"ready"' in panel(good, "--chat", CHAT, *options).stdout
    assert bridge(good, OTHER, "--project-root", projects, *options).returncode != 0
    assert panel(good, "--chat", OTHER, *options).returncode != 0

    stray = config(outside)
    for done in (bridge(stray, CHAT, "--project-root", projects), panel(stray, "--chat", CHAT)):
        assert done.returncode != 0 and b"must be inside" in done.stderr, done.stderr
    # A manual setup passes neither new argument and behaves as before.
    assert bridge(stray, CHAT).returncode == 0


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        check(Path(temp).resolve())
    print("Package contents and binding checks passed.")
