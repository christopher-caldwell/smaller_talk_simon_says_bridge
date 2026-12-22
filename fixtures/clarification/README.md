# Clarification

`planner` sets `clarification = true`, so it may return `outcome: "clarify"` with a `question`
instead of guessing. Simon stops in `awaiting_clarification` without advancing or approving.

```sh
simon-says run workflow.toml --project <git repo> --run-dir <new dir>
simon-says trace <run> --json        # .state.pending_clarification.{request_id,role,question}
printf '%s' "staging" | simon-says answer <run> --request <request_id> --stdin
simon-says resume <run>              # a fresh planner action receives the answer
```

Only the asking role (same gate, same stage visit) receives the answer, in
`packet.clarification.answers`; `run_context` is unchanged. Approval is still required before
`finish`.

See [the bridge setup](../../README.md) to answer from a chat.
