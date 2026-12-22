# Offline fan-out

A minimal workflow: one parent stage runs `simon-says fanout run`. Deterministic scripts replace models, so no provider is used.

- `workflow.toml` – parent; `fanout.toml` – coordinator role name, bounds, combined-candidate check; `child.toml` – the worker workflow every member runs.
- `fanout-input.json` – per-run `workers` and `peers` (change these, not the workflow).
- `coordinator.py` plans `w1..wN` with one `area-i/` each and answers from the plan. `child_worker.py`: `w1` serves a peer question, `w2` edits locally then asks (`w1` if peers are on, else the coordinator) and writes the answer into its result, `w3` asks the coordinator who owns a shared fixture. `verify.py` checks the combined result.
- `scenario.json` selects failure fixtures used by `tests/fanout.rs`: `overlap`, `wrong_count`, `duplicate`, `authority`, `reserved`, `out_of_scope`, `fail`, `incompatible`, `hang`, `peer_blocked`.

Use [the bridge installer](../../README.md#fan-out-workflows) to register a fresh copy in a test workspace. The parent’s accepted `fanout.json` lists child commits, reports and changed paths.
