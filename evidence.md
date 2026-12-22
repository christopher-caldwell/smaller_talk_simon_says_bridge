# What the extension experiments established

Historical observations through 2026-12-19. Use the [handoff](guide.md) for the current design, [setup](README.md) to run the adapter and [ADR-0007](README.md#ownership) for the architectural boundary. The linked PRs are the durable implementation record. Test counts describe separate revisions and must not be summed. Temporary app bundles, screenshots, one-use links and test profiles are disposable.

## Why this order

The interrupted Magic study exposed the cost of following a long run without understanding its transitions. A syntactically valid repair route could terminate instead of rechecking the result. The same problem appears in a bug workflow if a build can skip review. Check the declared behavior before paying for a model and compare it against recorded behavior later.

| Simon change | Consequence for a future viewer |
| --- | --- |
| [#3 via PR 8](https://github.com/christopher-caldwell/simon_says/pull/8) | `validate --report` describes the definition. Scenarios (Simon’s `docs/implementation/authoring-guide.md`) exercise production routing with scripted outcomes. Label these simulations. They do not run providers, verify artifacts or model clarification |
| [#4 via PR 9](https://github.com/christopher-caldwell/simon_says/pull/9) | Trace and watch distinguish recorded results from applied transitions. A recorded failure can coexist with stale running state. Publishing an action-bound cancellation request does not prove the controller honored it |
| [#6 via PR 10](https://github.com/christopher-caldwell/simon_says/pull/10) | Continuation (Simon’s `docs/design/continuation.md`) creates a distinct successor from verified work. Preserve the parent, preview again after changes and show lineage. The successor starts at its own first stage and must meet its own gates |
| [PR 11](https://github.com/christopher-caldwell/simon_says/pull/11) | Durable questions and the optional adapter passed a real chat restart, targeted reply, independent approval and completion with command roles |
| [PR 12](https://github.com/christopher-caldwell/simon_says/pull/12) | Workspace launch passed concurrent callers, damaged records, reconnect and duplicate replies. One run completed while another remained pending. The discussion draft survived |

## Graph and interaction research

The early drafts explored a full inspector and then a compact layout. Preserve the interaction findings independently of the look. The initial single-workflow assumption was wrong. The intended scope is a workspace with several reusable workflows. Keep one selected workflow in focus and reveal details on demand. A graph is a consumer of the same evidence available to chat. The visual style of the proofs was not accepted.

| View | Source and interaction | Common mistake |
| --- | --- | --- |
| Blueprint | Definition, declared routes, limits and roles. Allow drill-down from workflow to stage, gate and action detail | Drawing future or simulated edges as completed |
| Live | Match the frozen definition to the selected run. Follow recorded progress until the user pins a selection. Keep layout stable and provide Follow current | Moving a pinned question to a later visit when the controller advances |
| Replay | Step through actual action identities in order. Show evidence and disposition at the selected point. Indicate missing history | Inferring a transition from a proposed route or assuming an absent edge was never taken |

Use labels as well as color. Distinguish current, accepted, awaiting input, stopped or uncertain, and available but untaken. Keep pan, zoom, selection and playback position when closing an inspector. Give explicit retry loops visible visit numbers. Keep terminal, stale and disconnected states distinct. A viewer ending on approval or clarification may need to reconnect after resume.

**Reproduction target.** Run the command-only expense audit (Simon’s `examples/data-dispatch/README.md`) with the normalization case. In the observed six actions, the first audit reviewer (`action-1`) chose `needs_cleanup → normalize`. A later reviewer (`action-5`) chose `done → complete`. Pin the first while work advances. Inspect the outgoing context after the second. Only the first selected review should be described. Use actual recorded IDs for a new run. Do not label the current action as selected merely because it is latest.

The local browser proof matched a frozen definition and run, followed live changes and used native Annotate. Local playback received the selected route, action and screenshot only after explicit send. The address field could retain the pasted launch URL. The experiment exchanged a single-use launch code for an in-memory page key and removed the fragment before capture. It exposed only a limited view and needed a fresh link on reload. In that prototype the trace window covered at most 200 recent actions. Do not assume a complete history. The untracked design drafts and temporary test paths are not shipped dependencies.

A web renderer inside a native GPUI shell remains the preferred experiment. LikeC4 inspired zoom and walkthroughs. React Flow and ELK are candidates, not dependencies or decisions. Use the same graph data and renderer outside a host if a standalone UI is added. Host actions such as attaching context should be optional. The current native menu composition works for the Pane layout menu and backdrop only. See [the host change and measurements](https://github.com/christopher-caldwell/smaller_talk/pull/75).

## Why test two unrelated panels first

One panel could accidentally encode a domain-specific assumption. A second one tested the same contract with a different source of truth, layout and selection identity. A generic task runner had little independent value. A form tool would have mixed the experiment with deployment and database authority. A live debugger would have introduced runtime instrumentation and pause semantics. A read-only issue list and a static code walkthrough tested the boundary with low impact.

The example repositories below are local, separate Git histories. The short hashes identify the reviewed versions. They were not published with Simon. If unavailable on another machine, the host's synthetic fixture still exercises the protocol.

| Example | Inputs and output | What the trial proved |
| --- | --- | --- |
| `smaller_talk_github` at `a8ce5b6` | Authenticated `gh` reads the project's issues. Select one, review details, attach a bounded snapshot of the displayed title, URL, state and description. Comments stay in the panel | Re-fetching on attach risks silently changing evidence. Keep the displayed selection. A pasted 5,772-character draft demonstrated why an inspectable chip works better |
| `smaller_talk_code_explorer` at `35d5201` | Python 3.13 AST analysis of a limited FastAPI subset. Select route and step. Attach method, handler, exact file and line, code, guards and resolution limits | The host needs no understanding of Python, routes or analysis. Static possibilities must never be presented as observed runtime execution |

The local schema registry's Python project yielded eight routes across 70 parsed files. For `GET /orders`, step 6 entered `from_order` from `src/api/order/get_handlers.py:51`. Step 9 showed `validator.validate` at `src/api/order/mapper.py:49`. A declaration in `src/application/schema/commands/port.py` did not establish the concrete injected implementation. The selected chip stayed on step 9 after movement. These numbers describe that checkout only. For a portable exercise use the explorer's `fixtures/mini_service`.

**Independent host verification.** The two-panel app executable was byte-identical to the one used for the first attachment test. Both menu entries loaded. Closing one helper preserved its chip while the other opened. The same project had no open issues, so a second project chat exercised a real issue. Removing each manifest separately and restarting left the other working. A saved chip was still readable after its originating panel was removed. Switching chats did not transfer draft content. No model was needed. This established independent installation and draft scoping, not process sandboxing, dynamic chat binding or simultaneous panels. Close the current panel before opening another.

### Host changes worth keeping in mind

- [PR 77](https://github.com/christopher-caldwell/smaller_talk/pull/77) added the opt-in chat process, persisted request identity and replay. A pending question must survive more than 50 newer updates. Bind all reads, writes and acknowledgments to the same extension and chat.
- [PR 78](https://github.com/christopher-caldwell/smaller_talk/pull/78) made discussion explicit. Adding a question quote leaves any unsent direct answer alone. Sending a direct reply leaves the normal draft alone.
- [PR 79](https://github.com/christopher-caldwell/smaller_talk/pull/79) added opt-in local panels. Real quit uncovered a shutdown path polling a Tokio timer outside its runtime. Ending the panel twice could retain a dead address. Exercise app quit with a live helper and reopening an ordinary browser, not only the close button.
- [PR 80](https://github.com/christopher-caldwell/smaller_talk/pull/80) added titled snapshots. Inspect, remove, duplicate clicks, persistence across restart and quotation on enqueue were checked. The host workspace reported 569 passed and 11 ignored. The two example suites reported 17 and 23 passing tests respectively. A failed enqueue keeps the attachment. An untitled draft and a question quote remain editable text.

## Engine research that still matters

These are historical local observations, not performance guarantees. They do not justify a new scheduler, a cost claim or a provider choice.

**[Issue 5 — parallel stages](https://github.com/christopher-caldwell/simon_says/issues/5).** Thirteen of 22 example workflows could be validated directly. Others needed prepared project files. Five paired local trials reduced median validation time from 57 ms to 33 ms with two-way execution and identical output. A separate worker Git hashing exercise reported a 46% reduction. Neither measured parallel model discovery. The 24 ms validation saving alone does not justify multiple active gates, conflicting checkpoint ownership, cancellation, recovery and scratch growth. A deterministic command role can own independent internal work today. Revisit after measuring a real multi-discovery ticket and defining how independent results, failures and retries reconcile.

**[Issue 7 — context reuse](https://github.com/christopher-caldwell/simon_says/issues/7).** Duplicate example schemas justified trying shared versioned files, which existing frozen references supported. Nine Luna Low calls covered three initial turns, three fresh corrections and three resumed corrections. All six corrections succeeded. The resumed CLI summary included the initial turn. Comparing individual correction turns changed the conclusion.

| Across the three corrections per mode | Fresh | Resumed |
| --- | ---: | ---: |
| Median latency | 4.8 s | 4.7 s |
| Input tokens | 61,820 | 62,077 |
| Cached input tokens | 23,808 | 61,454 |
| Output tokens | 74 | 74 |

The input difference was about 0.4%. Cache use differed substantially. The sample does not establish monetary savings or a quality advantage. A separate earlier experiment (Simon’s `docs/implementation/evidence.md`) reported 132,079 vs 180,018 input tokens in a different workload. Do not pool those samples. Keep continuation opt-in and treat durable workflow evidence as independent of provider session continuity.

## How to repeat the checks

Use [the adapter commands](README.md#individual-runs) against a compatible Simon binary. [test_bridge.py](test_bridge.py) exercises targeted answers and replay. [test_workspace.py](test_workspace.py) adds concurrent starts, failure and uncertainty, late launches, separate approval, restart and unchanged inputs. Rust CLI tests (Simon’s `tests/clarification.rs`) cover runtime authority. Each test has its own scope. None drives an integrated launch button.

In each example repository run `python3.13 -B -m unittest discover -s tests` from its root. Use the example manifest with absolute local paths and a separate host profile. Verify actual in-window behavior as above. Never depend on an old temporary launcher, an active personal profile or live model credentials. Record revision, project, branch of the test case, expected destination, observed selection and cleanup. Keep private data out of published examples.

### Rebuild a hands-on trial without an old launcher

Use a macOS Smaller Talk source checkout with the [development dependencies](https://github.com/christopher-caldwell/smaller_talk/blob/7413f4bac4c2b1ff26e39480f1ce61a3268a4717/docs/development.md) prepared. In a new shell, create a dedicated profile before any setup. These commands are for a **new test profile only**. Keep its path for every restart. The provider paths disable local provider launches for the trial. They do not isolate a helper from the user account or disable the GitHub CLI.

```sh
export SMALLER_TALK_DATA_DIR="$(mktemp -d)"
export SMALLER_TALK_CODEX_BIN=/nonexistent SMALLER_TALK_CLAUDE_BIN=/nonexistent
mkdir -p "$SMALLER_TALK_DATA_DIR/panels"
printf '%s\n' "$SMALLER_TALK_DATA_DIR"
just db-setup
```

1. Follow the [saved fixture chat example](https://github.com/christopher-caldwell/smaller_talk/blob/7413f4bac4c2b1ff26e39480f1ce61a3268a4717/docs/chat-extension.md#try-it-with-the-test-fixture) for an empty saved chat. Reuse the directory and database above. Skip the fixture program when using the real adapter. Never run fixture SQL on a personal profile. In the app, associate saved chats with the intended project folders. For panel-only testing, an existing isolated profile with saved project chats also works.
2. With the example repositories available, copy each reviewed manifest from its own checkout into the profile's `panels/` folder. Keep the filenames `code-explorer.json` and `github-issues.json`. Set `command` to an absolute Python 3.13 executable and `args[0]` to that checkout's absolute `panel.py`. Keep the web assets alongside the program. Use a Git project with a supported remote and an authenticated `gh` for the issue test. That read is online. The source explorer needs neither a network nor a running API.
3. Run `just run` in the host checkout. Use **Pane layout** in each saved project chat. Choose a step or issue and use **Add to draft**. Advance the selection, inspect the original chip, close the pane, change chats, restart and remove the chip. Repeat with one manifest removed at a time. Keep an ordinary draft in each chat to catch accidental replacement. The expected result is no message and no model invocation.
4. To test chat delivery separately, prepare the [clarification example](fixtures/clarification/README.md) as the root of a fresh Git project. Copy the whole example, initialize Git and commit the baseline before starting. Use a real chat ID from the isolated profile for the host file, workspace config and bridge arguments. Use the [workspace recipe](README.md#workspace-launches), with private storage outside the project. Restart the host after configuring its chat program. Initial launch is from the shell.
5. Expect “Which environment should the plan target?” Quit before replying. Restart with the same directory, confirm the card returns, click **Add to draft**, then **Reply** with `staging`. Inspect the resulting `plan.json` in the run worktree. The planner, fresh planner and checker should leave the run at `awaiting_approval`. Check the recorded plan and exact pending identity using `trace`. Only if accepting that checkpoint, follow the approval procedure (Simon’s `docs/design/recovery.md`). The finisher writes `final.json` and a completion event follows. A normal composer send is unnecessary.
6. Quit the test app. Check helper exit and any independent controllers. Retain receipts, active worktrees and run evidence until reconciled. Remove only disposable test files you own. Close the test shell before returning to a personal profile.

This exercises two independent panel manifests and a separate chat configuration. It does not install a combined extension or require another visual prototype.
