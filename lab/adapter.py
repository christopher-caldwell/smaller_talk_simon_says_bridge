"""Deterministic UI fixtures. Only Simon chooses and applies transitions."""
import json
import os
from pathlib import Path
import subprocess
import time

packet = Path(os.environ["SIMON_PACKET"])
p = json.loads(packet.read_text())
settings = json.loads(Path("settings.json").read_text())
role = p["role"]


def git(*args):
    return subprocess.check_output(["git", "-c", "user.name=Simon Lab",
                                    "-c", "user.email=lab@example.invalid",
                                    "-c", "commit.gpgsign=false", *args], text=True).strip()


def reply(outcome, report, **fields):
    print(json.dumps(dict(action_id=p["action_id"], outcome=outcome, report=report, **fields)))
    raise SystemExit


def progress(*notes):
    for note in notes:
        tmp = packet.with_name("subtitle.tmp")
        tmp.write_text(note)
        tmp.replace(packet.with_name("subtitle.txt"))
        time.sleep(settings["delay"] / len(notes))


def save(report, **outputs):
    for name, value in outputs.items():
        Path(name).write_text((value if isinstance(value, str) else json.dumps(value, indent=2)) + "\n")
    git("add", "--", *outputs)
    git("commit", "-qm", role)
    reply("complete", report, candidate_commit=git("rev-parse", "HEAD"))


def parallel(names):
    root = packet.parents[2] / "branches"
    root.mkdir(exist_ok=True)
    jobs = []
    simon = settings["simon"]
    for name in names:
        path = root / name
        if not path.exists():
            with (root / (name + ".log")).open("w") as log:
                jobs.append(subprocess.Popen(
                    [simon, "run", name + ".toml", "--project", ".", "--run-dir", path],
                    stdin=subprocess.DEVNULL, stdout=log, stderr=log))
    for job in jobs:
        job.wait()
    results = {}
    for name in names:
        path = root / name
        record = json.loads((path / "state.json").read_text())
        state = json.loads(subprocess.check_output([simon, "trace", path, "--json"]))["state"]
        if record["worktree"]["baseline"] != p["baseline_commit"] or state["status"] not in ("complete", "stopped"):
            reply("blocked", "Inspect the interrupted child run.")
        results[name] = state
    return results


def collect_answer():
    results = parallel(("answer", "maintenance"))
    if results["answer"]["status"] != "complete":
        reply("blocked", "The answer is unavailable.")
    answer = git("show", results["answer"]["accepted_commit"] + ":research.md")
    passed = results["maintenance"]["status"] == "complete"
    save("Report ready. " + ("Repair verified." if passed else "Repair failed. Answer preserved."),
         **{"research.md": answer, "maintenance.json": {"verified": passed}})


def read(name):
    return json.loads(Path(name + ".json").read_text())


if role == "triage":
    progress("Checking the guest checkout retry")
    save("Duplicate orders on retry", **{"ticket.json": {"task": p["run_context"]}})
if role in ("browser", "orders"):
    progress("Comparing two requests" if role == "browser" else "Checking order records")
    finding = "New key on retry" if role == "browser" else "Two orders for one cart"
    save(finding, **{"finding.json": {"finding": finding}})
if role == "discovery":
    results = parallel(("browser", "orders"))
    if any(r["status"] != "complete" for r in results.values()):
        reply("blocked", "Both investigations must finish.")
    evidence = {name: json.loads(git("show", state["accepted_commit"] + ":finding.json"))
                for name, state in results.items()}
    save("Both traces point to the retry key", **{"evidence.json": evidence})
if role == "worker":
    revision = bool(p["feedback"])
    progress("Handling cart changes" if revision else "Reusing the original order key")
    condition = "previous?.cartId === cartId" if revision else "previous"
    patch = ("type Order = { cartId: string, key: string };\n"
             "export function orderKey(cartId: string, previous?: Order) {\n"
             f"  return {condition} ? previous.key : crypto.randomUUID();\n"
             "}\n")
    save("New key when the cart changes" if revision else "Reuse key on retry", **{"guest-checkout.ts": patch})
if role == "reviewer":
    progress("Checking retry and changed-cart behavior")
    head = git("rev-parse", "HEAD")
    if "previous?.cartId === cartId" not in Path("guest-checkout.ts").read_text():
        reply("changes_required", "Issue a new key when the cart changes.", inspected_commit=head)
    reply("pass", "Scripted review accepted the revised patch.", inspected_commit=head)
if role == "handoff":
    progress("Recording the approved revision")
    save("Handoff saved. Nothing deployed.", **{"handoff.md": "Approved mock checkout patch."})

if role == "researcher":
    case, _, question = (p["run_context"] or "").partition("\n")
    rates = {"clean": [0], "parallel": [2], "boundary": [5], "rerun": [15, 0],
             "persistent": [15, 12, 9, 6], "failure": [2]}
    if case not in rates:
        reply("blocked", "Select a supported lab scenario.")
    progress("Preparing paired seeds", "Checking the game schedule")
    save("200 paired games scheduled", **{"plan.json": dict(case=case, question=question,
                                                            rates=rates[case], seed=418)})
plan = read("plan")
if role == "simulation":
    n = read("engine")["build"]
    progress(f"Round {n} · 50 of 200 games", f"Round {n} · 150 of 200 games")
    save(f"Round {n} · 200 games", **{"games.json": dict(round=n, errors=2*plan["rates"][n-1],
                                                       total=200, seed=plan["seed"])})
games = read("games")
errors, n = games["errors"], games["round"]
if role == "gate":
    progress(f"Round {n} · checking the 5% limit")
    bps = errors * 10000 // games["total"]
    if bps > 500 and n >= 4:
        reply("blocked", "Still above 5% after three repairs. Analysis skipped.", inspected_commit=git("rev-parse", "HEAD"))
    route = "excessive" if bps > 500 else "maintain" if errors else "accepted"
    reply("pass", f"{bps} bps", inspected_commit=git("rev-parse", "HEAD"), route=route)
if role == "coordinator":
    collect_answer()
if role == "fixer":
    progress(f"Replaying {errors} failed games", "Preparing a patch for the first invalid move")
    save(f"Patch {n} prepared", **{"patch.json": {"round": n}})
if role == "rebuild":
    progress("Checking the patch", "Building a fresh engine")
    save(f"Build {n+1} ready", **{"engine.json": {"build": read("patch")["round"]+1}})
if role == "verify":
    progress("Replaying failed seeds", "Checking repaired outcomes")
    if plan["case"] == "failure":
        reply("blocked", "Repair failed verification.")
    save("Failed seeds passed", **{"maintenance.json": {"verified": True}})
if role == "analyzer":
    valid = games["total"] - errors
    progress(f"Comparing {valid} valid games", "Checking paired outcomes")
    save(f"{valid} valid games", **{"analysis.json": {"valid": valid, "excluded": errors}})
if role == "reporter":
    progress("Preparing the mock report")
    save("Mock report ready", **{"research.md": f"# Scripted example\n{plan['question']}\n\n{read('analysis')['valid']} valid games. No live analysis."})
raise ValueError("Unknown mock role")
