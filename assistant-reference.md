Simon Says runs reusable workflows with roles, handoffs, checks and Git checkpoints. In Smaller Talk, Pane layout → Open Simon Says shows workflows and runs. For authoring or changing a workflow, read the matching authoring guide first (including its handoff checks):
https://raw.githubusercontent.com/christopher-caldwell/simon_says/b6f579b4c602a7a8afd47f017dcc16862cc510d0/docs/implementation/authoring-guide.md
Examples: https://github.com/christopher-caldwell/simon_says/tree/b6f579b4c602a7a8afd47f017dcc16862cc510d0/examples

The GitHub extension includes the CLI at bin/simon-says relative to installation_folder. Quote its full path in place of simon-says, e.g. "<installation_folder>/bin/simon-says" validate workflow.toml --report. No PATH setup or separate install is needed. Local source installs use the separately configured CLI.

Automatic discovery looks for workflow.toml at the root of the current Git project or in a direct child folder with its own Git repository. Reopen the panel to refresh. An explicitly configured workspace uses its own workflow list. Reuse existing templates for new questions and inputs. Authoring alone does not authorize paid runs, approvals or publication.
