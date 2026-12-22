"""Run with python3 test_bridge.py /absolute/path/to/simon-says."""
import json
from pathlib import Path
import select
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent


def check(simon, root):
    repo = root / "project"
    shutil.copytree(HERE / "fixtures/clarification", repo)
    for args in (["init", "-q"], ["add", "."], ["-c", "user.name=Fixture", "-c",
                 "user.email=fixture@example.invalid", "commit", "-qm", "baseline"]):
        subprocess.run(["git", *args], cwd=repo, check=True)
    run = root / "demo"
    subprocess.run([simon, "run", repo / "workflow.toml", "--project", repo,
                    "--run-dir", run], check=True, stdout=subprocess.DEVNULL)
    command = [sys.executable, HERE / "bridge.py", "--simon", simon, "--run", "Demo", run]

    def receive():
        if not select.select([child.stdout], [], [], 20)[0]:
            raise TimeoutError("no bridge message")
        return json.loads(child.stdout.readline())

    hello = b'{"type":"hello","protocol":1}\n'
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0) as child:
        child.stdin.write(hello)
        question = receive()
        assert question["kind"] == "question"
        child.stdin.close()
        assert child.wait(timeout=5) == 0

    answer = json.dumps(dict(type="answer", id=question["id"], text="staging")).encode() + b"\n"
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0) as child:
        child.stdin.write(hello + answer)
        assert receive() == question
        ack = dict(type="ack", id=question["id"])
        assert receive() == ack
        assert "separate approval" in receive()["text"]
        child.stdin.write(answer)
        assert receive() == ack
        child.stdin.close()
        assert child.wait(timeout=5) == 0
    record = json.loads((run / "state.json").read_text())
    assert record["state"]["status"] == "awaiting_approval"
    assert record["next_action"] == 3
    assert json.loads((run / "worktree/plan.json").read_text()) == {"environment": "staging"}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        check(Path(sys.argv[1]).resolve(strict=True), Path(temp).resolve())
    print("Restart, targeted answer, replay and approval boundary passed.")
