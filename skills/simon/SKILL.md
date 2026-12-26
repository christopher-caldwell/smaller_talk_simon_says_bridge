---
name: simon
description: Create, validate, troubleshoot or run Simon Says workflows, including workflow.toml, roles, reviews, fan-out and Git checkpoints. Use for Simon Says workflow questions or the Simon panel in Smaller Talk.
---

# Simon Says

Simon executes reusable workflows in isolated Git worktrees. A workflow defines roles, handoffs, checks and approval gates. Each run supplies its own question and inputs.

## Find the tools

Resolve this SKILL.md file through any symbolic links. Its real location is `<package>/skills/simon/SKILL.md`. The signed GitHub package includes `<package>/bin/simon-says`. Use the quoted absolute path in place of `simon-says` in the guide. Do not assume the executable is on PATH or ask for another install. If the extension was installed from a local source checkout without the binary, use the separately configured Simon CLI. Keep authored files outside the installed package.

## Build or change a workflow

1. Read the [workflow authoring guide](https://raw.githubusercontent.com/christopher-caldwell/simon_says/v0.3.0/docs/implementation/authoring-guide.md) for the bundled engine, including the handoff checks. See the [matching examples](https://github.com/christopher-caldwell/simon_says/tree/v0.3.0/examples). If offline, use CLI help and the packaged example in `fixtures/fanout-offline`. Report any checks you could not perform.
2. Inspect the project for existing workflows. Reuse the template for new questions or datasets. For a new workflow, start with one Worker and add stages only where the task needs them.
3. If the project has `simon.toml`, use its workspace layout. The default is `workflows/NAME/workflow.toml`. With `workflows = "."`, use `NAME/workflow.toml`. Otherwise, for automatic discovery, put `workflow.toml` in the root of the project's Git repository or in an immediate child folder with its own Git repository. A manually configured workspace uses its own workflow list.
4. Run `simon-says validate workflow.toml --report`. Check the reported routes and gates against the request and test with offline fixtures where appropriate. Authoring alone does not authorize paid runs, checkpoint approvals or publication.
5. Report where the workflow lives, what you tested and how to start it. In Smaller Talk, reopen **Pane layout → Open Simon Says** to refresh the list and choose **New run**.
