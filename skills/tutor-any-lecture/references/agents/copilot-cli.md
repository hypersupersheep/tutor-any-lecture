# GitHub Copilot CLI

The workflow is SKILL.md's; this page only maps it onto GitHub Copilot CLI.

## Install

Copilot CLI [loads skills](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-skills) from `~/.copilot/skills/` and `~/.agents/skills/` for the learner, and from `.github/skills/`, `.agents/skills/` and `.claude/skills/` in a repository. That page does not list `~/.claude/skills/`. To put the skill there, use one of:
- `npx skills add hypersupersheep/tutor-any-lecture -g` (without `-g` it goes into the current project only);
- the installer, in a checkout of the repository: `bash install.sh --yes --agents agents` on macOS or Linux, `powershell -NoProfile -ExecutionPolicy Bypass -File install.ps1 -Yes -Agents agents` on Windows.

In a session that is already open, `/skills reload` finds the new skill, and `/skills list` shows it.

The command itself is installed as SKILL.md, Step 0 says, with `--cli-only` because the skill is already in place. On Windows the installer is `powershell -NoProfile -ExecutionPolicy Bypass -File "<skill folder>\scripts\install.ps1"` with its flags (`-Yes -CliOnly`, as in Step 0); `bash install.sh` is not for Windows.

## Running the command

The shell tool is [`bash` or `powershell`](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference). On Windows the CLI [prefers PowerShell 7](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-config-dir-reference) and otherwise uses Windows PowerShell. Pass each call as an argument list when the tool takes one. Otherwise, with `bash`, put every path in single quotes, and write a single quote inside a path as `'\''`: `it's week 4.mp4` becomes `'it'\''s week 4.mp4'`. Then no file name can run as shell code. In PowerShell, write a single quote inside a single-quoted path or text as `''` instead, and double the curly ones too (‘ ’ ‚ ‛), which PowerShell also reads as single quotes: `Bayes’ rule.pdf` becomes `'Bayes’’ rule.pdf'`. In `--answer`, write “ ” there in place of straight double quotes, which older PowerShell versions drop. If the command is not on PATH, read its absolute path from `cli-path` (Step 0 says where that file is) and use that, quoted the same way; PowerShell runs a quoted path only with `&` in front of it.

The installer, `acquire local`, `transcribe`, `keyframes`, and `acquire url` when it transcribes audio can run for many minutes: use the longest timeout the tool allows, or run them in the background and read their output with `read_bash` or `read_powershell`. Its public documentation does not say whether a command is stopped after a set time.

Copilot CLI [asks before it uses a tool](https://docs.github.com/en/copilot/concepts/copilot-surfaces/copilot-cli) that is not yet allowed. The learner answers the agent's approval prompts; never change the agent's permission settings to skip them.

## Second reading

The second reader is the built-in agent `general-purpose`, started with the tool `task`; not `explore`, whose answers are short.

## Browser tools

Copilot CLI has [browser use](https://docs.github.com/en/copilot/how-tos/copilot-cli/use-copilot-cli/browser-use), a public preview that is off by default. Only the learner turns it on: they install the GitHub Copilot extension in Chrome or Edge, enable the `browser-use` plugin under `/plugin` (it needs Node.js 22 or later) and start a new session. It [works on sites where the learner is already signed in](https://docs.github.com/en/copilot/concepts/agent-capabilities/agent-powered-workflows-and-operations/browser-use). The learner can also add a browser as an [MCP server](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-mcp-servers).

With either, follow [panopto](../adapters/panopto.md), [moodle](../adapters/moodle.md) and the platform adapters in a browser that already holds the learner's sign-in. Its public documentation does not say whether browser use can run a page script, which the Panopto transcript needs; if it cannot, or in a session without browser tools, ask for the files as [generic](generic.md#no-browser-tools) says.

Stop at any sign-in page and ask the learner to sign in. Where the school or the platform allows it, suggest that the learner ticks the option to stay signed in when they sign in, so the agent stops at sign-in pages less often. If the agent is connected to a password manager that asks the learner to confirm each item it fills, the learner may let it fill the sign-in; the agent never sees, types or stores the password. Never ask for a password or a cookie to make up for a missing browser.

## Sources

Written from public documentation read on 2026-12-24; not yet run end to end:
- [Adding agent skills for GitHub Copilot CLI](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-skills)
- [GitHub Copilot CLI command reference](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference)
- [GitHub Copilot CLI configuration directory](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-config-dir-reference)
- [GitHub Copilot CLI](https://docs.github.com/en/copilot/concepts/copilot-surfaces/copilot-cli)
- [Using GitHub Copilot CLI to interact with your browser](https://docs.github.com/en/copilot/how-tos/copilot-cli/use-copilot-cli/browser-use)
- [About browser use in GitHub Copilot](https://docs.github.com/en/copilot/concepts/agent-capabilities/agent-powered-workflows-and-operations/browser-use)
- [Adding MCP servers for GitHub Copilot CLI](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-mcp-servers)
- [Supported agents](https://github.com/vercel-labs/skills/blob/main/docs/agents.md)
