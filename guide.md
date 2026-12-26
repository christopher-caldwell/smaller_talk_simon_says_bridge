# Simon in Smaller Talk — integration handoff

Baseline on 2026-12-19: Simon [4cd8806](https://github.com/christopher-caldwell/simon_says/commit/4cd8806196c5bf35d0302da718bc0c86c3dbab02) and Smaller Talk [7413f4b](https://github.com/christopher-caldwell/smaller_talk/commit/7413f4bac4c2b1ff26e39480f1ce61a3268a4717). A source revision says nothing about the installed app version.

**Start here** · [Ownership decision](README.md#ownership) · [Setup and exact launch arguments](README.md) · [Proofs, experiments and limits](evidence.md) · Operator clarification (Simon’s `docs/design/clarification.md`)

## What someone can do today

From a project chat, open the panel to launch or monitor a run. The default **New chat** keeps the task separate. **This chat** uses the current saved conversation. The panel shows progress without a supervising model. Use **Reply in chat** only when needed. Simon owns resumption and separate checkpoint approvals.

The [workspace panel](README.md#workspace-panel) displays the recorded path on the frozen workflow graph. Repeated visits share a card with individual visit controls. The same viewer ships in Simon. Open a saved run with `simon-says ui RUN_DIR` without a paired chat. The earlier graph prototype is retired.

| Need | Use now | Boundary |
| --- | --- | --- |
| Run a workflow from a terminal | Simon CLI, or [workspace start](README.md#workspace-launches) for a discoverable launch receipt | A plain CLI run outside workspace storage needs explicit registration via `--run` |
| Check progress | `ui RUN_DIR`, `status`, `trace --json`, `watch` | A watcher observes. Its exit does not cancel a controller |
| Ask a human | Frozen role opts into clarification | One pending question per run. Multiple runs can wait |
| Discuss a question | Type in a dedicated chat, or use **Ask assistant** for manual sharing | With `--share-thread-history`, the host supplies recent local messages at turn start in extension-created chats. The discussion cannot resolve the request |
| Supply the actual answer | **Send reply** in the question card | A saved targeted answer authorizes guarded resumption. No chat model |
| Attach selected evidence | Titled panel draft event in a compatible host | Removable snapshot. Available for individual Simon actions |
| Review a checkpoint | Enable `--review-checkpoints` and open a pending checkpoint | Explicit approval is tied to the reviewed commit, approval ID and frozen digest. **Decide later** leaves it pending. |
| Reconcile or recover | Simon recovery commands (Simon’s `docs/design/recovery.md`) and continuation (Simon’s `docs/design/continuation.md`) | Explicit operator decisions. A reply grants none of these |

## Product model

One workspace contains several workflow definitions. Each definition can have zero or many runs. A run has its own frozen definition, task, evidence and execution history. One stage can be visited repeatedly, with different actions and review outcomes. A chat is a place to discuss work and receive requests. A provider session is an optional execution detail. Neither identifies a run.

For example, a workspace might contain **Bug Fix**, **Code Review** and **Research**. Select Bug Fix and supply this task once:

> Investigate ticket PROJ-1234. Check the new authentication path first. Preserve API compatibility and avoid database migrations.

The intake role, if given appropriate access, retrieves the ticket, distinguishes external content from instructions, identifies gaps and produces a brief. A URL alone grants no access. Missing credentials or incomplete information should yield a specific question or block. A structured brief can be a workflow artifact with a schema. Keep the input freeform until repeated use justifies a typed form. Do not edit the template for the next ticket.

An illustrative authored flow is intake → discovery passes → reconcile → build and review with bounded corrections → independent audit → finish. An author can place an approval gate at a decision point. Discovery passes are sequential in today's engine. A fan-out diagram would otherwise imply unsupported parallel execution. This example is a design target, not an installed ticket connector.

## Two lifetimes and one execution authority

```text
Project chat
  │
  ├─ on demand ─ local panel process ─ web view ─ selected snapshot → draft
  │                   │
  │                   └─ explicit start → workspace.py → detached Simon run
  │                                          ↑                  │
  └─ app lifetime ─ chat extension ─ bridge.py ─ launch records  │
                             │                 ↕                │
                             └─ cards / replies ↔ Simon CLI ←───┘
```

[panel.py](panel.py) handles HTTP and the host connection. [panel_runs.py](panel_runs.py) reads the run, checks selections and calls the CLI. [workspace.py](workspace.py) owns launch receipts and verifies the saved task for both the panel and the chat bridge.

A paired panel receives the current saved chat ID and title, when available, and related thread keys. With project scope, changing chats in the same project keeps the viewer open. Each change updates the focus number so a late draft cannot land in the next chat. Unpaired panels receive only the project folder and protocol version and close on chat changes.

Closing the viewer stops its helper. The chat bridge runs independently until app quit and reconnects after interruptions. Simon can continue after both helpers disappear or wait durably for a human. On restart the bridge reads the saved state through the CLI.

The host's [panel protocol](https://github.com/christopher-caldwell/smaller_talk/blob/7413f4bac4c2b1ff26e39480f1ce61a3268a4717/docs/local-panel.md) and [chat protocol](https://github.com/christopher-caldwell/smaller_talk/blob/7413f4bac4c2b1ff26e39480f1ce61a3268a4717/docs/chat-extension.md) are separate v1 protocols. The following are conceptual operations, not additional wire messages.

| Operation | Present path | What can be inferred |
| --- | --- | --- |
| Command | Caller → [workspace.py](workspace.py) → Simon CLI | A launch receipt identifies the attempt. It does not prove the run finished |
| Event | [bridge.py](bridge.py) → host request of kind `event` | Selected milestones, not every trace entry |
| Request | Simon pending clarification → bridge → host request of kind `question` | Needs a human answer for this identity |
| Response | Host `answer` → bridge → Simon `answer` and guarded `resume` → host `ack` | The answer was recorded. Check status separately for progress |
| Context | Panel `draft` → host composer | Material for the next user send. No control effect |

## Identity and replay

Use the identifier issued by the owner of each operation. A name, label, stage title, ticket number, PID or visible list position is insufficient.

1. **Installation and chat.** Smaller Talk scopes requests by extension ID, bound chat and message ID. Changing the first two does not move existing cards. A paired extension routes run messages using a durable thread key within this binding. The host validates that the destination belongs to the same project.
2. **Launch.** Choose one caller ID per deliberate start and keep it across timeout, retry and reconnect. A new task gets a new ID. One workspace's private storage and ID select a locked launch directory. Matching recorded input returns the same receipt. Conflicting input is rejected. A second storage directory can use the same ID independently.
3. **Run.** The adapter prefixes message IDs using the canonical run path. Keep paths stable and never recycle run directories. Two folders named `demo` are still distinct. A path-derived prefix is for namespacing, not authentication.
4. **Question.** Simon persists a random `clr-` UUID. The adapter nests that opaque ID under the run prefix. Simon checks the pending ID, role, gate, stage visit and clean checkpoint under its run lock. A resumed action gets a fresh action ID. A second ask gets a fresh question ID.
5. **Evidence.** A selection should carry the run identity, frozen definition identity and selected action ID. Preserve the stage visit, gate, role, disposition and checkpoint when applicable. A label such as “Audit” cannot distinguish an earlier rejected attempt from a later accepted one.

The launch record, run state and host outbox solve different failure cases. See [workspace result codes](README.md#workspace-launches). Never use a new launch ID just because the first response was lost.

## Answering without a relay model

```text
role returns clarify → Simon checks the action and persists awaiting_clarification
  → controller exits → bridge observes question → host saves card
  → human may discuss in ordinary chat any number of times
  → explicit Reply → host saves answer → adapter submits answer by stdin
  → Simon records answer, ready at same gate → adapter requests guarded resume
  → host receives ack → fresh action receives scoped answer
  → ordinary gates still apply
```

This is a causal outline. The new controller may run before the acknowledgment reaches the host. A crash can occur between any two steps. See the complete CLI contract (Simon’s `docs/design/clarification.md`) for response shape and limits.

- A valid ask neither advances nor accepts a checkpoint. The workflow must enable it before freezing. A role cannot use a question to pass an invalid worktree through a gate. Up to three answers per role, gate and stage visit are supported.
- The original task stays frozen. Only the asking role at the same gate and visit gets the answer in its next packet. To share a conclusion with downstream roles, record the appropriate reviewed report or artifact. No transcript is injected.
- The host saves a reply before sending and repeats unacknowledged answers. If the adapter restarts after recording the answer, the matching last answer and action position can permit a guarded resume. Simon rechecks `--after-answer` under lock. A matching historical receipt can justify acknowledging an old duplicate without restarting it.
- Acknowledgment is not completion. A refused answer, mismatched replay or failed resume needs inspection. Avoid answering through two interfaces. The chat protocol has no withdrawal operation for a question answered elsewhere.

## Operations and failure handling

Use [the setup guide](README.md) for config files. Prefer a private test profile, absolute executable paths and a disposable clean project for first use. A workflow can run arbitrary code with local permissions. Test both launch and resume environments. Panel helpers receive a minimal HOME, PATH and locale. Chat extensions receive a narrower PATH and cannot rely on shell startup files. A command that starts successfully can fail on resume.

| Symptom | First check | Safe response |
| --- | --- | --- |
| Panel absent | Manifest name, absolute command, restart, saved project chat and folder | Close any open browser or other panel. Check the host build includes panel support |
| No card | Host binding, extension ID, workspace chat, launch storage and `status` | Compare config paths and IDs. A panel opening says nothing about the delivery process |
| Start timed out | Original ID, launch receipt, `launch.log`, run status and live controller | Repeat the identical request to inspect its result. Resolve uncertainty before any fresh launch |
| Reply waiting for confirmation | Pending ID, run lock, checkpoint cleanliness, adapter state | Restore connectivity and inspect the refusal. Preserve the saved answer and original ID |
| Answered but idle | Trace the last answer, subsequent actions and approval state | Check the guarded resume result. Never turn an acknowledgment into approval |
| One workspace run unreadable | That launch's path, permissions and state | Other valid launches can still progress. The bridge retries an unreadable run. Explicit `--run` mode is less tolerant |
| Viewer stopped updating | Distinguish terminal, waiting, recorded failure and disconnected states | Reread trace. Reconnect observation after a resume. A stale running record does not prove process health |
| External write may have occurred | Provider logs and external system of record | Reconcile first. Git reset cannot reverse a deployment, ticket update or database mutation |

Launch storage contains task text, logs, receipts and run directories. Keep it private and outside project and synced folders. Inspect active and resumable runs before cleanup. Protect the host database, saved draft snapshots, packets and run state as potentially sensitive. Send only selected, bounded evidence. Text copied into a normal conversation may reach a provider on **Send**. No amount of quoting makes external content trusted.

## Returning to work

The host pairs the chat adapter with the named panel. The page chooses a new conversation or the current saved conversation. The helper records that choice with the launch ID. The bridge supplies the launch key on every related event, and the host maps it to a conversation on first delivery. The first nonblank task line can appear in the sidebar and start event. Avoid sensitive task titles.

A fresh project chat opens the start form. Reopening from a related chat prioritizes the selected run, then a related waiting run. If multiple conversations share a project, a directory alone never identifies a recipient. An explicit reply uses the exact pending question ID. Until the first event is delivered the host may ask you to try again. The progress panel stays independent of chat and uses recorded state, not a process heartbeat.

## Earlier single-chat experiment

**Acceptance for the first integrated panel**

1. Configure a workspace with two trusted workflow keys. Choose one in a saved project chat. Show the configured destination and project, accept one freeform task and start explicitly. A duplicate click or lost receipt must not create a second run.
2. Close the panel. Verify execution continues. Let the command-only planner ask which environment to target. Quit and reopen Smaller Talk with the question pending.
3. Use **Ask assistant**. Confirm no answer or resume occurred. Click **Reply**, type `staging` in the card and choose **Send reply**. Verify the fresh planner action received the answer. A second run and a different chat must remain untouched.
4. Reconnect and replay the saved answer. Confirm no duplicate work. Stop at the exact approval checkpoint, approve separately using Simon's supplied guidance, then see completion in chat.
5. Open the viewer again and inspect the earlier action. Verify its identity and evidence have not drifted. Remove the panel and demonstrate that the CLI and configured chat path still work.

In a separate macOS profile, two saved chats shared one folder. Launching the command-only clarification from the second chat placed its question in the configured inbox. The selected action chip stayed in the second draft. After restart, adding the pending question to the inbox draft left it unanswered. A direct reply of `staging` advanced the planner and checker to a separate approval. The expense audit ran through normalization and re-audit while that approval waited. Selecting its first reviewer attached the earlier `needs_cleanup` decision. Separate CLI approval of the reviewed plan produced the expected final file. No chat message or live model was needed. Duplicate requests, uncertain outcomes and controller survival on close have separate automated coverage in [the panel suite](test_panel.py).

Use [the evidence record](evidence.md) for the earlier independent experiments. Defer natural-language vs direct initiation, confirmation UX, one chat per run vs shared chat, automatic panel opening, progress verbosity and graph styling. Revisit them with a real ticket. No general SDK, marketplace, chatbot or engine change is a prerequisite.


### Integrated review follow-up

In the isolated macOS profile, two further clarification runs exercised checkpoint review. The task title and short launch reference identified each run. Reopening the viewer returned to the pending plan. The patch showed only the expected staging plan. Deferring and reopening the review kept the same commit. In an early trial, closing during a second diff calculation interrupted submission and left the checkpoint pending. The panel now hands the displayed identity directly to the CLI after an explicit approval. Repeating the immediate close completed the run with one approval. The latest completion appeared in the chat without a viewer or a scroll. History expanded the older updates. This exercise used deterministic command roles and an isolated test profile. It did not exercise provider authentication or a real ticket service.

## Fan-out workflows

Fan-out is an ordinary workflow to the host: a launch option and a richer read-only view, not a second authority. Simon's engine plans, runs the workers, relays their questions among themselves and combines accepted results. The adapter (1) validates and freezes the worker count and peer switch in the launch identity, (2) passes them as `--context` JSON while keeping the plain task as the user-visible record, (3) shows groups, workers, communication and recovery text from `RUN/groups/GROUP/` and `trace`, matching each group to its run, stage visit and parent action before trusting it, and (4) follows verified worker runs so their questions reach the same conversation. Message bodies appear only in the panel inspector; chat events carry counts. Replies target one worker run by its own path-derived ID and can never approve, reset or change a route. A worker resumed by the bridge receives the same coordination identity as the supervisor gave it. See [README](README.md#fan-out-workflows) for setup, upgrade and verification.
