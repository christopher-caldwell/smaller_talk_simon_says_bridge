# Simon bridge for Smaller Talk

[Architecture and operator guide](guide.md) · [Experiment record](evidence.md) · [Ownership decision](README.md#ownership)

Run workflows in Smaller Talk and follow their progress in chat. Simon can ask questions along the way. You decide whether to approve a checkpoint separately.

## Open the same workspace in a browser and Smaller Talk

Version 0.4.0 bundles Simon 0.3.0. Manual installations and explicit workspace files must point to a Simon executable with the shared UI (0.3.0 or later). To test from source, run `cargo build --locked` in Simon’s checkout. Point the bridge at the resulting absolute `target/debug/simon-says` path. An existing workspace uses its own `simon` setting.

```sh
simon-says ui /path/to/workspace
simon-says ui /path/to/run
```

For shared workspace mode, put `simon.toml` in the project root and open that folder in Smaller Talk using automatic setup. Each immediate folder under `workflows/` should be a Git project containing `workflow.toml`.

```toml
[workspace]
label = "My project"
```

Set `workflows = "."` in that table for projects directly under the root. Running `simon-says ui` there opens the same workspace. The browser can start workflows, answer clarifications and approve reviewed checkpoints independently. New launches share Simon’s path-based storage. Browser launches do not automatically send notifications to chat. Open a run in the panel to attach a step, or start from the panel for chat routing. Existing explicit workspace JSON settings take precedence. Projects without a Simon marker keep their previous automatic setup.

Passing a saved run directory directly opens the read-only map. Keep the printed link private. Ctrl-C closes the viewer without stopping the run.

For chat features, open **Pane layout → Open Simon Says** in a configured project. Select a workspace launch in **Runs**. To show another saved run read-only, add `--observe` and `Label=/absolute/path/to/run` to the manual panel arguments. Observing it never authorizes a reply, attachment or approval. Connected launches retain their own routing and checkpoint checks.

## Install Simon Says

On an Apple Silicon Mac, use [Smaller Talk 0.6.0 or later](https://github.com/christopher-caldwell/smaller_talk/releases/latest). You’ll need [Python 3.13 or later](https://www.python.org/downloads/macos/) and [Git](https://git-scm.com/install/mac/) on your Mac. The signed download includes Simon Says.

1. Open a chat in a project that has a folder on your Mac. A new chat works too.
2. Paste this into the Smaller Talk message box and press Return.

```text
/extension install https://github.com/christopher-caldwell/smaller_talk_simon_says_bridge
```

3. Check the project and publisher. Choose **Install** if you trust the extension.
4. Quit Smaller Talk with **⌘Q** and reopen it. In that project, choose **Pane layout → Open Simon Says**.
5. Choose **Run example** in a project without workflows. Watch three workers share a task in a new chat. It runs offline, uses no AI credits and leaves your project files alone.

To use your own workflow, put its Git folder directly inside the project and reopen the panel. Simon looks for `workflow.toml` in the project itself and in each immediate Git subfolder. Choose **New run** to start one you trust. Workflows can run programs on your Mac.

Already installed? Use `/extension update simon`. Updates keep your existing workspace file. For a new install with an existing setup, choose that file under **Show details** in the original chat. Sharing workflow activity with your assistant is off by default.

### Ask your assistant to build a workflow

During install or update, choose **Codex**, **Claude**, both or neither under **Install assistant skill**. This requires Smaller Talk 0.8.0 or later. Each selected assistant can discover [the Simon skill](skills/simon/SKILL.md) in all projects, including outside Smaller Talk. No workflow history sharing is required.

Ask “Build a Simon Says workflow that turns my notes into a weekly summary” or select `$simon` in Smaller Talk. The skill explains how to find the bundled executable and the [matching authoring guide](https://github.com/christopher-caldwell/simon_says/blob/v0.3.0/docs/implementation/authoring-guide.md). Run `simon-says guide` for the matching offline guide.

Use `/extension update simon` to change your choices. Turning off or removing the extension disconnects its managed skills. Restart existing assistant sessions to refresh their skills.

## Ownership

This repository is the only component that knows both products. Smaller Talk launches local processes through its generic chat extension and panel interfaces. The bridge translates those messages into Simon CLI calls. Simon owns the viewer, run projection, execution, checkpoints and recovery. A separate Git project owns each workflow and its inputs. Keep new tasks and runtime data out of these source repositories.

```text
Smaller Talk   ← JSON lines over local pipes →   bridge   →   simon-says CLI
                                                   │                  │
                                             workspace.json     workflow project
                                             launch receipts    run directory
```

Use a paired Smaller Talk build with extension threads and workspace panels, Python 3.13+ and an absolute path to the Simon executable. The panel loads Simon’s versioned UI bundle from the configured executable via `ui --export-v1` into a private temporary directory. Python reads the modules and assets into memory and removes the directory before serving requests. The bridge adds host operations to Simon’s authenticated workspace server. The panel serves its view on loopback for the lifetime of the pane. The chat helper runs independently. Neither program needs access to the other product’s source checkout.

## Manual installation from a checkout

1. Open the project folder in Smaller Talk. Choose a saved conversation in the project and use **Copy chat ID** in its menu. This is the stable installation binding and fallback for unpaired launches. No dedicated inbox or running model is required.
2. Create the [workspace file](#workspace-launches) with that chat ID. Use an existing parent directory for storage. Each trusted workflow project must be in the folder you opened.
3. Run the following from the bridge checkout with Python 3.13 or newer. Substitute your paths and chat name. The data directory is the existing Smaller Talk profile folder, separate from your project.

```sh
python3.13 -B configure.py --workspace /path/workspace.json --project-root /path/project-folder --data-dir /path/to/profile --inbox-name "Workflow inbox" --review-checkpoints
```

This creates `chat-extension.json` and `panels/simon.json` using the current Python and checkout. It leaves matching files alone and refuses to replace different settings. Keep the checkout and workspace file in place. To disconnect, move these two files out of the profile and restart. Controllers already started keep running. Omit `--review-checkpoints` to keep approval exclusively in the CLI. The inbox name is a display label. Routing uses the chat ID.

## Using the panel

1. Open **Pane layout → Open Simon Says** from a project chat. Choose **New run**, select the workflow and enter a freeform task. **New chat** creates a conversation named from the first nonblank task line (up to 80 characters). To use an existing conversation, open the panel from that chat and select **This chat**. Unsaved chats offer only **New chat**. Press **Start run**. With project scope the new chat opens automatically as soon as its first event arrives. Changing chats within this project keeps the run visible. A URL is plain task text until an authorized role retrieves it.
2. Watch the highlighted step. **Reply in chat** opens the waiting question in its original conversation. By default, attach the question explicitly with **Ask assistant**. If you opted in to `--share-thread-history`, you can discuss it directly in an extension-created **New chat**. With sharing enabled, the provider gets recent run messages and direct replies from that thread, including earlier saved exchanges. If you reuse a chat originally created by the extension, the assistant also gets updates for later runs routed there. **This chat** in an ordinary conversation keeps sharing manual. Select a card to inspect it. Choose **Attach step** to add its role, position and planned work to the active draft, including a step that has not run yet. Review the chip before sending. The composer always talks to your assistant. When ready, choose **Reply** on the card and use **Send reply** to answer the workflow. An answer cannot approve a checkpoint.
3. Reopen the panel from a task conversation to return to its run. **Runs** lists recent launches across the workspace. Drag the map or select a card to pause following. Choose **Follow** to return to the current step. Drag the divider to resize the inspector. Expand **Run history** for action details. Solid arrows show recorded transitions. Dashed arrows show available routes. Select a repeated card to inspect earlier visits. **Play** and the step selector replay the recorded path locally. **Return to latest** restores the live view.

For an existing installation, use a host build with extension threads and database migration 0016. Quit the app, back up the test profile and add `"panel": "simon"` to its `chat-extension.json` alongside the existing binding. Let Smaller Talk migrate its database when it reopens. Keep the original chat ID and storage. Only new paired launches store a destination. Unpaired panels continue using the configured conversation.

## Local packages and releases

Local checkouts require a separate Simon executable. For a local install, replace the URL with the absolute path of this checkout. A manual installation reserves the same IDs. To switch from manual setup, quit the app, move both manual manifests to a backup folder outside the profile, then reopen and install from the original inbox. Keep the workspace and run data in place.

`python3.13 -B package.py OUT --simon PATH [--secret-key KEY --public-key PUB]` builds the archive. Supply both keys to sign and verify it for GitHub. Use a dedicated Minisign Ed25519 key (generate with `minisign -G -E` on Minisign 2). Keep the private key outside the output folder. Publish only the archive, its `.minisig` signature and `smaller-talk-extension.pub`. `python3.13 -B test_package.py /path/to/simon-says` checks the package offline.

## Individual runs

Start a trusted workflow externally. For a provider-free trial, use the [clarification example](fixtures/clarification/README.md) in a clean Git project containing its files at the root. Leave the planner waiting for an answer.

Follow [Smaller Talk's local extension setup](https://github.com/christopher-caldwell/smaller_talk/blob/main/docs/chat-extension.md) to configure the extension. Use **Copy chat ID** in the chat menu and put this in the app data folder as `chat-extension.json`. Replace the paths and chat ID, then restart the app.

```json
{
  "id": "simon-local",
  "chat": "6f1d6c0e-0000-0000-0000-000000000000",
  "command": "/absolute/path/to/python3",
  "args": ["/absolute/path/to/bridge.py",
           "--simon", "/absolute/path/to/simon-says",
           "--run", "Demo", "/absolute/path/to/run"]
}
```

Repeat `--run LABEL DIRECTORY` for more runs. Give each a distinct short label using ASCII letters, digits, dots, underscores or hyphens. Keep paths stable and use a fresh directory for each run. Only configure readable, trusted runs. A missing directory or failed status command interrupts this bridge until fixed. Remove the config and restart to disconnect. Already launched controllers continue independently.

**Replying authorizes execution to resume** with the recorded answer. The adapter polls every two seconds, forwards the reply over stdin and starts a guarded resume. An acknowledgment means Simon recorded the answer. Inspect Simon's status if execution fails or stalls. A replay can confirm an existing receipt without repeating work. Avoid answering the same request from another interface because the chat has no withdrawal operation.

Approval, recovery and initial launch stay in Simon. For the example, reply with `staging`, inspect the plan, then approve the exact checkpoint using Simon's trace guidance. Completion appears in the chat. Questions and answers are stored locally in both systems. The app starts extensions with a minimal environment and PATH of `/usr/bin:/bin`. Verify your workflow's tools and provider configuration are available before using automatic resume. The extension process runs with your user permissions.

Run the offline integration tests here with an external Simon binary. Each creates temporary Git projects. The first checks restart, replay and separate approval with explicit `--run`. The second checks workspace mode. Both use command roles.

```sh
python3 test_bridge.py /path/to/simon-says
python3 test_workspace.py /path/to/simon-says
python3.13 test_panel.py /path/to/simon-says   # workspace panel
python3.13 -B test_ui_workspace.py /path/to/simon-says
python3.13 -B test_restart.py /path/to/simon-says
python3.13 -B test_fanout.py /path/to/simon-says
```

## Workspace launches

A workspace lets a caller (a future chat tool, an extension action or a shell) start trusted workflows through one deterministic operation, while a bridge configured once follows every run it starts. Nothing here interprets text: the task is passed unchanged to `simon-says run --context`, and the workflow, template and project come only from the config.

Create a workspace config readable and writable only by you (mode 0600, absolute paths). `chat` is the existing Smaller Talk chat ID you bound the extension to. `storage` is a private directory for run data. Keep it outside every project and outside iCloud-synced folders; it is created with mode 0700.

```json
{"schema": 1,
 "chat": "6f1d6c0e-0000-0000-0000-000000000000",
 "simon": "/absolute/path/to/simon-says",
 "storage": "/Users/you/Library/Application Support/simon-workspace/runs",
 "workflows": {"clarify": {"template": "/absolute/path/to/project/workflow.toml",
                            "project": "/absolute/path/to/project"}}}
```

Optional `"path": ["/abs/tool/dir"]` (1-8 directories you own, not group/world writable) is prepended to `PATH` for every Simon process this workspace starts or resumes: launch, the bridge's answer-driven resume and the panel's approval. Use it when a workflow uses bare command names, because the app gives helpers only `PATH=/usr/bin:/bin`. Without it nothing changes. It is not part of a launch's identity: changing it never alters a frozen run, and it must contain only trusted executables.

Start a run. Each caller uses this operation and receives one JSON object on stdout.

```sh
printf '%s' "Free-form task text" | python3 workspace.py start \
  --config /path/workspace.json --id my-unique-id --workflow clarify
```

Success (exit 0): `{"result":"started","replayed":false,"launch":…,"run_dir":…}`. Simon runs detached in its own session with no inherited pipes; its output goes to `launch.log` in the launch directory. Replaying the same ID with the same task, workflow and config returns the same run with `"replayed":true`. Racing callers and restarts serialize on a per-ID file lock, so exactly one Simon is started.

| Exit | `result` | Meaning |
|---|---|---|
| 2 | `invalid` | Bad ID, task (not UTF-8, blank, over 32 KiB), unknown workflow or config. Nothing was started. |
| 3 | `conflict` | The ID was used with a different task, workflow or config. Use a new ID. |
| 4 | `failed` | Simon exited before initializing the run. Repeats on replay. Fix the cause and use a **new** ID. |
| 4 | `uncertain` | A launch was recorded but its outcome is unknown (still starting, or a crash left no process record). Nothing is retried automatically. Retry the same command: it confirms from the run's own state. The same result is returned for an unreadable or inconsistent launch record or a missing run. Never delete the launch directory: inspect it, confirm no `simon-says run` process uses it, then use a new ID. |

Point the bridge at the workspace. Add `--workspace` and the same `--chat` to the extension args instead of `--run` (`--simon` is optional here; the config supplies it). Restart the app once.

The workspace chat ID and `--chat` must match. The host checks the project and persists each thread mapping under the extension ID and original binding. The panel accepts only `new` or `current` from the page. Only the paired host supplies a saved chat ID. A retry must name the same destination. A deleted target cannot redirect replies to the fallback chat. Treat both the manifest and the launch storage as trusted local configuration.

```json
"args": [".../bridge.py", "--workspace", "/path/workspace.json", "--chat", "6f1d6c0e-0000-0000-0000-000000000000"]
```

The bridge follows only receipts matching this workspace’s chat, workflow key, template path and project in `storage`, so it finds runs started before it launched, while it was offline or while it runs, with no restart or config edit. It never scans projects. The run’s canonical path distinguishes launches with the same caller ID in separate storage directories. Keep paths stable. Events: `Started workflow …` once Simon has created the run, each question, `Waiting for separate approval in Simon.`, and `Run complete.` or `Run stopped.`. Once a run is `complete` or `stopped` the bridge stops polling it until the bridge restarts. No marker is written, so every bridge start rebuilds each run's current state and re-emits it with the same message ID (a run that stopped and was recovered is followed again). Replies to old questions are still routed. A run whose status cannot be read is reported once and retried every 30 seconds without affecting others. `--run` still works alongside `--workspace`.

Replies keep the existing behavior: targeted by question ID, authorizing a guarded `resume` only. Nothing approves; approval, recovery and reset stay in Simon.

Limits:

- Local single-user trust. Anyone who can write the config or storage can launch or redirect runs. Run directories contain the task and answers.
- Changing the config does not alter existing runs; changing the configured template or project **path** for that ID causes a `conflict`. In-place edits do not change a frozen run.
- Events are replayed on every bridge start with the same message IDs, so a start or terminal event the app missed is not lost. Each start re-reads every registered launch once, so a very long history makes startup slower.
- Runs for one project share its Git repository; Simon rejects unsafe overlap itself.
- `start` waits up to 30 seconds (`--wait`) for the run to initialize and inherits the caller's environment. The app starts the bridge, and so its resumes, with only `PATH=/usr/bin:/bin`, so a workflow whose tools or provider credentials need more may start fine from your shell and fail on resume. Check the workflow under that environment first. Both Python 3.11+ and the Simon binary must be reachable by absolute path.
- Storage grows by one launch directory per run (task, run state, worktree). This tool never deletes them and reuses no ID; any cleanup is yours, after the run is finished and its evidence is no longer needed.

### Isolated Magic pilot

This optional cross-repository test takes externally prepared case projects, the directory containing the domain executable and the project’s report checker. The normal bridge needs none of them. To reproduce it, put the standalone CLI on PATH, build the Magic adapter using its own instructions and use fresh absolute paths.

```sh
python3.13 -B /path/to/simon_magic/examples/magic-offline/prepare_projects.py /tmp/new-cases clean low post_failure recover persistent
python3.13 -B test_pilot.py /path/to/simon-says /path/to/simon_magic/target/debug /tmp/new-cases/projects /path/to/simon_magic/examples/magic-offline/research.py
```


`install_pilot.py ROOT --simon … --tools DIR --projects DIR --cases clean,low,post_failure` copies clean Git case projects into a new private root, writes a 0600 workspace with the trusted tool path and, with `--data-dir`, the bridge and panel manifests for a disposable profile. `test_pilot.py SIMON TOOLS PROJECTS /path/to/magic-offline/research.py [KEEP_ROOT]` then launches the offline Magic cases through the real panel and bridge (clean, 2% with branches, repair retry, stop after three repairs, cancelled maintenance with a visible answer report, CLI recovery and bridge restart). It uses no provider. The bridge reports a stopped run once and polls it again only after it restarts.

## Fan-out workflows

A workflow whose role argv is exactly `["simon-says", "fanout", "run", "--config", "fanout.toml"]` and that a stage uses as its worker is offered fan-out settings. The panel reads the template you configured and the project's own config file; nothing is discovered. See agent coordination (Simon’s `docs/design/agent-coordination.md`), the [offline example](fixtures/fanout-offline/README.md) and the live team brief (Simon’s `examples/team-brief/README.md`) for the engine side.

**Launching.** In **New run**, choose the workflow, write the task, then set **Workers** (1 to the project's `max_workers`, default 8) and **Workers may message each other**. The coordinator is extra and not counted. The task you type stays plain in the run list and chat. The choice is frozen with the launch: `request.json` gets `"fanout": {"workers": N, "peers": bool}` as part of its identity, so duplicate clicks, **Retry same request**, **Check same request** and reconnecting replay the identical launch, and the same ID with a different choice is a `conflict`. The run receives `--context context.json`, whose content is exactly `{"simon_fanout":{"workers":N,"peers":true},"task":"…"}`; `task.txt` keeps the plain text. Without a choice (the CLI without `--workers`, or a non-fan-out workflow) nothing changes: `task.txt` is the context and the project's committed `fanout-input.json` applies. From a shell:

```sh
printf '%s' "Free-form task" | python3 workspace.py start \
  --config /path/workspace.json --id my-id --workflow fan --workers 3 --peers off
```

**Seeing it.** The run's map shows each worker as a child card under the parent's fan-out step. **Fan-out** in the inspector lists, per group: provenance (run, stage and visit, parent action, baseline, plan digest, and whether the group was matched to this run), each worker with its assignment, state and any question or approval it is waiting on, a communication summary (messages, questions answered, open, escalated, coordinator calls, stale) with the latest messages, the combined result once collected, the parent's last blocked report, and **Recovery steps**. Message text is shown only in this inspector, bounded and as plain text; chat events carry counts and decisions, never message bodies. The list marks a run **A worker needs you** when a worker run records a question or approval. Everything is recorded state: no process is probed.

**Chat.** The bridge follows each verified worker run of a launched fan-out run. A worker's question appears in the same conversation (author `workflow · worker · role`); your reply is answered and resumed on that worker only, with its coordination identity restored. Approval, reset and recovery stay in Simon. A group start, each worker's end and a group summary appear as short events. A stopped parent keeps being followed while a worker still waits for you.

**PATH.** Roles say `simon-says` by bare name, and the host supplies a minimal search path. For fan-out workflows the workspace creates a private `STORAGE/bin/simon-says` symlink to the configured binary and puts that directory first on `PATH` for launch, the bridge's resume and the panel's approval, so the same build is always the one a run uses. On macOS the adapter restores a missing `USER` from the local account for fan-out or configured tool paths so Claude can locate its Keychain login. It does not read the credentials. A model worker's own shell must still be able to run `simon-says coord`: the supervisor passes `SIMON_BIN` (absolute path), `SIMON_COORD_DIR` and `SIMON_COORD_MEMBER`.

**Set up.**
1. Commit the fan-out project (workflow, `fanout.toml`, child workflow, coordinator role and scripts) in a folder under your panel's project root; the workspace config lists its `template` and `project` as for any workflow. Give the project's `fanout.toml` a `max_workers` you accept.
2. Build the Simon binary that has `fanout` and the `simon_fanout` context, point `simon` in the workspace file at it, and use Python 3.13 for the panel (3.11+ for the bridge and `workspace.py`).
3. Restart the chat bridge and reopen the panel. Existing runs, workflows and settings keep working; no data migration is needed. To remove the feature, remove the fan-out workflow from the workspace file. Runs already launched keep their stored settings and continue.

**Try it in the host** (isolated profile, offline fixtures, no provider): run `python3.13 -B install_fanout.py /path/to/test/workspace.json /path/to/test/projects/fanout-lab` (a new directory under the panel's project root; it copies `examples/fanout-offline`, commits it and registers the workflow key `fanout`), restart the bridge, open the panel and choose **Fanout** with 2 workers and peers off, then 3 workers and peers on. Expect: children `w1`..`wN`, a Fan-out section with the plan, a coordinator-answered question when peers are off and a worker-to-worker answer when on, and a combined result. The fixtures read `scenario.json` (committed in the example, `behavior: normal`).

**Check it** (real binary, temporary projects, no provider): `python3.13 -B test_fanout.py /path/to/simon-says`.

Limits: the panel never answers worker questions, approves worker checkpoints or resets anything; it shows the exact commands. A worker answered outside the bridge must be resumed with `SIMON_COORD_DIR`, `SIMON_COORD_MEMBER` and `SIMON_BIN` set (the recovery text includes them). After a worker is answered, the stopped parent still needs `reset --acknowledge-external-effects` and `resume`. Delivery between agents is pull-based. No live provider or host verification of this panel has been done.

## Workspace panel

A responsive panel for Smaller Talk that starts a configured workflow with one freeform task and follows the runs this workspace launched. It needs Python 3.13 (standard library only) and the [workspace config](#workspace-launches) above. Use `panel.example.json` as the manifest in the app's `panels/` folder, set absolute paths and restart the app.

- The map uses the run’s frozen workflow. If the snapshot is unavailable or exceeds the map limits, the panel shows the recorded path. The inspector distinguishes available routes from recorded results. A card’s icon reflects the configured executor, so a scripted mock appears as code.
- For saved runs outside the launch list, append `"--observe", "Label=/absolute/path/to/run"` to the panel manifest’s `args` for each trusted directory (up to 16). Anyone who can open this project panel can read the selected traces. These entries cannot submit approvals, start a retry or attach data to chat. Remove the argument pair to remove the entry.
- A **Research report** appears when an accepted Git checkpoint contains `research.md`: the run's own accepted commit once complete, or a completed child branch whose baseline is the parent's accepted commit and whose commit descends from it. The text is read from Git objects (never the mutable worktree), reports whether the published copy matches, and lists sibling branches such as a stopped maintenance run. A sibling's failure or a stopped parent never hides it. The report must differ from the run's initial checkpoint (a `research.md` already in the project is never shown), and its publication check uses only the publishing branch's own file, read as a bounded regular file (symlinks and FIFOs are refused). A branch whose own checkpoint records a failed repair (`repair.json`) is shown with that error, not as finished. Child action IDs repeat in every run, so the inspector shows them as `branches/NAME/action-N`. A stopped run shows Simon's stop reason, its last feedback and its own recovery command.
- The map groups up to eight immediate child runs under `RUN_DIR/branches/` when their worktree source and baseline match the parent. Replay shows the parallel launch together. It does not reconstruct exact branch timing. Child actions have their own run identity and are inspection-only.
- `--project-root` is the folder you open in Smaller Talk. It may contain several independent Git projects. The host sends its folder when the panel opens, and the panel refuses to run unless both canonical paths are equal. Only workflows whose configured `project` is inside that folder are offered. The panel never discovers executable config, templates or projects from the folder.
- **Attach to chat** targets the open chat. **Reply in chat** targets the original conversation even after changing chats. The panel checks that the question on screen is still pending before asking the host to switch.
- The optional `--share-thread-history` flag enables `"share_thread_history": true` on a paired host supporting that flag. Existing installations can add it to `chat-extension.json` and restart. Omit it for manual sharing only. The model sees a bounded recent history, including the task title, questions, submitted answers and reported outcomes. Arbitrary files, logs and diffs require separate selection. The bridge cannot read your chat.
- **Start run** is the only way to launch. It calls `workspace.start` with a panel-issued ID. Duplicate clicks and retries replay the same ID. If a result is lost or `uncertain` the panel keeps the attempt, locks the task and offers **Retry same request**. A new ID needs an explicit confirmed click. A `failed` launch shows Simon's recorded error and the log tail.
- Runs lists launches in this workspace's storage whose record matches this config's chat, workflow key, template and project. Anything else (other chats, edited config, malformed or linked records) is skipped. The detail view reads `simon-says status` and `trace --json`: current stage, decision needed, and each recorded action with its **recorded outcome** shown separately from the **applied transition**. Selecting an action pins it by action ID across refreshes; **Return to latest** unpins.
- **Attach to chat** sends a titled, bounded (8 KiB) snapshot of the displayed action: identity, outcome, applied transition, commits, failure and report excerpt. It excludes the task, logs and raw output. If the action changed since it was displayed, the panel refuses. Nothing is sent to the chat.
- With checkpoint review enabled, opening an approval compares the reviewer's baseline and the accepted commit. Inspect the inline changes or expand **Full Git diff**. **Explain diff in chat** rechecks the displayed patch and attaches it to the active assistant draft. An empty composer gets an editable question. Changes over the 8 KiB attachment budget are labeled as excerpts. Nothing is sent or approved. Check the patch, then choose **Decide later** or **Approve and continue**. Approval runs the frozen continuation immediately. Simon rechecks the approval ID, workflow digest and commit under its lock. The patch covers Git changes only. Check any external effects separately. For binary, unreadable or larger than 128 KiB changes use the CLI and review the original files.
- Closing the viewer leaves detached controllers running. If you close before receiving confirmation, reopen the run and check its state. Approval diagnostics are in `approval.log` beside the run folder. Use the recovery guide (Simon’s `docs/design/recovery.md`) for cancellation, resets and uncertain side effects. The panel cannot answer a chat question or reset work.

Limits: the panel and the controllers it starts inherit the panel's minimal environment (`HOME`, `PATH=/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin`), so check that your workflow's tools work there. The per-session secret protects the API from web pages, not from other processes running as you. Closing the pane during a start can leave an `uncertain` receipt; reopen and use **Check same request**. At most the 60 newest launches are listed, and `trace` shows at most 200 actions.

## Isolated UI workflows

Use a dedicated Smaller Talk test profile and its existing workspace. From this directory, run the installer once with a **new** directory under the panel’s project root. It initializes a small Git repository there and adds two workflows to the workspace. Reopen the panel and restart the test profile’s chat bridge to load the updated configuration.

```bash
python3.13 -B install_lab.py /path/to/test/workspace.json /path/to/test/projects/ui-lab
```

Choose **New run** and select a workflow. Leave the question blank to accept the example. Simon creates a separate run directory and Git worktree for every launch. Model roles are local command adapters with no provider fallback. The games, repairs, findings and review are scripted. Checkpoints, child controllers, routing, review identity and approval are real. Runs and chat events remain in the configured workspace.

- **Magic lab** uses the first line of run context as a scenario key. The remaining text is the question. The six choices cover clean results, simultaneous analysis and repair at 2% and 5%, a 15% round followed by a clean rerun, three failed repairs, and a failed maintenance branch with a preserved answer.
- **Checkout lab** runs two investigations from one commit, requests a revision and waits for approval. With `--review-checkpoints`, inspect the diff and approve the handoff in the panel. No changes are deployed.

An adapter can atomically replace `subtitle.txt` beside its own `SIMON_PACKET`. The panel reads up to 1 KiB while that action is current and displays up to 240 characters. This text cannot approve a change, select a route or replace the recorded outcome. Replay uses saved steps and reports, without re-executing commands or retaining every subtitle update.

To run the fixtures without the demonstration pauses, supply a built Simon executable. The test uses temporary repositories and a simulated panel host.

```bash
python3.13 -B test_lab.py /path/to/simon-says
```
