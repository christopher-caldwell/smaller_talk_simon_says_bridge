"""Offline checks for the panel's projection of Simon's trace and frozen workflow."""
import json
from pathlib import Path
import tempfile
import tomllib
import unittest

from progress import preview_steps, run_steps, topology


EXAMPLES = Path(__file__).resolve().parent / "fixtures"
PLAN = (EXAMPLES / "clarification/workflow.toml").read_text()
AUDIT = (EXAMPLES / "data-dispatch/workflow.toml").read_text()


def action(i, stage="plan", gate="worker", status="ready", transition=None):
    return dict(id=f"action-{i}", stage=stage, gate=gate, role=gate,
                applied=dict(status=status, transition=transition))


class ProgressTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.run_dir = Path(temp.name)
        self.snapshot = self.run_dir / "snapshot.json"
        self.snapshot.write_text(json.dumps(dict(sha256="test", template=PLAN)))

    def project(self, actions, status, stage="plan", gate="worker", **extra):
        state = dict(stage=stage, gate=gate, status=status, **extra)
        steps = run_steps(self.run_dir, {"state": state}, actions, "test")
        self.assertEqual(sum(s["state"] == "current" for s in steps), 1)
        return steps

    def test_question_resume_then_approval(self):
        actions = [action(0, status="awaiting_clarification")]
        actions[0]["role"] = "planner"
        steps = self.project(actions, "awaiting_clarification")
        self.assertEqual([s["label"] for s in steps], ["plan", "Review", "Approval", "finish", "Complete"])
        self.assertEqual(steps[0]["state"], "current")
        self.assertEqual(steps[1]["role"], "checker")
        self.assertEqual([s["kind"] for s in steps], ["command", "command", "gate", "command", "gate"])
        actions.extend([action(1), action(2, gate="reviewer", status="awaiting_approval")])
        steps = self.project(actions, "awaiting_approval", gate="reviewer")
        self.assertEqual(steps[0]["actions"], ["action-0", "action-1"])
        self.assertEqual(steps[2]["state"], "current")
        self.assertEqual(steps[3]["state"], "future")
        steps = self.project(actions + [action(3, "finish")], "complete", "finish")
        self.assertEqual(steps[-1]["gate"], "complete")
        self.assertEqual([s["state"] for s in steps], ["past"] * 4 + ["current"])

    def test_branch_and_second_visit(self):
        self.assertEqual([s["label"] for s in preview_steps(tomllib.loads(AUDIT))], ["audit", "Review"])
        actions = [action(0, "audit"), action(1, "audit", "reviewer", transition={"route": "needs_cleanup"}),
                   action(2, "normalize"), action(3, "normalize", "reviewer", transition={"to": "audit"})]
        self.snapshot.write_text(json.dumps(dict(sha256="test", template=AUDIT)))
        steps = self.project(actions, "ready", "audit")
        self.assertEqual([s["label"] for s in steps], ["audit", "Review", "normalize", "Review", "audit", "Review"])
        self.assertEqual(steps[1]["route"], "needs_cleanup")
        self.assertEqual(steps[4]["state"], "current")
        self.assertEqual(steps[4]["role"], "auditor")

    def test_topology_keeps_declared_routes_and_one_node_per_repeated_gate(self):
        definition = tomllib.loads(AUDIT)
        nodes = topology(definition, [])
        links = {(e["source"], e["target"]): e["labels"] for e in nodes["links"]}
        self.assertEqual(links["audit/reviewer", "normalize/worker"], ["needs_cleanup"])
        self.assertEqual(links["audit/reviewer", "end"], ["done"])
        self.assertEqual(links["normalize/reviewer", "audit/worker"], [])
        self.assertNotIn("argv", json.dumps(nodes))
        self.assertIsNone(topology({}, []))
        self.assertIsNone(topology({"start": "a", "stages": {"a": {"routes": []}}}, []))

    def test_self_transition_is_a_new_visit(self):
        steps = self.project([action(0, transition={"to": "plan"})], "ready")
        self.assertEqual([s["state"] for s in steps[:2]], ["past", "current"])

    def test_missing_or_wrong_snapshot_omits_future(self):
        for raw in ("{}", "{", json.dumps(dict(sha256="test", template=5)),
                    json.dumps(dict(sha256="other", template=PLAN))):
            self.snapshot.write_text(raw)
            self.assertEqual(len(self.project([action(0)], "running")), 1)

    def test_stopped_and_unblocker_do_not_predict_success(self):
        self.assertEqual(len(self.project([action(0)], "stopped")), 1)
        steps = self.project([action(0)], "ready", gate="unblocker")
        self.assertEqual(steps[-1]["gate"], "unblocker")

    def test_unknown_or_cyclic_definition_is_bounded(self):
        self.assertEqual(preview_steps({"start": [], "stages": 1}), [])
        spec = {"start": "a", "stages": {"a": {"worker": "agent", "on_pass": "a"}}}
        self.assertEqual(len(preview_steps(spec)), 1)


if __name__ == "__main__":
    unittest.main()
