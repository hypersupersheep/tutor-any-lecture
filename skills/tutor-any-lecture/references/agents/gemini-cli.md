# Gemini CLI

The workflow is SKILL.md's; this page only maps it onto Gemini CLI.

## Install

Gemini CLI [loads skills](https://geminicli.com/docs/cli/skills/) from `~/.gemini/skills/` or its alias `~/.agents/skills/` for the learner, and from `.gemini/skills/` or `.agents/skills/` in a project; when both hold the same skill, the `.agents` copy is used. To put the skill there, use one of:
- `npx skills add hypersupersheep/tutor-any-lecture -g` (without `-g` it goes into the current project only);
- the installer, in a checkout of the repository: `bash install.sh --yes --agents agents` on macOS or Linux, `powershell -NoProfile -ExecutionPolicy Bypass -File install.ps1 -Yes -Agents agents` on Windows.

Skills are looked for when a session starts; `/skills reload` looks again and `/skills list` shows them. When the agent starts to use the skill, Gemini CLI asks the learner to confirm.

The command itself is installed as SKILL.md, Step 0 says, with `--cli-only` because the skill is already in place. On Windows the installer is `powershell -NoProfile -ExecutionPolicy Bypass -File "<skill folder>\scripts\install.ps1"` with its flags (`-Yes -CliOnly`, as in Step 0); `bash install.sh` is not for Windows.

## Running the command

The shell tool is [`run_shell_command`](https://geminicli.com/docs/tools/shell/). It takes one command string and runs it with bash on macOS and Linux and with Windows PowerShell on Windows. So put every path in single quotes, and write a single quote inside a path as `'\''`: `it's week 4.mp4` becomes `'it'\''s week 4.mp4'`. Then no file name can run as shell code. In PowerShell, write a single quote inside a single-quoted path or text as `''` instead, and double the curly ones too (‘ ’ ‚ ‛), which PowerShell also reads as single quotes: `Bayes’ rule.pdf` becomes `'Bayes’’ rule.pdf'`. In `--answer`, write “ ” there in place of straight double quotes, which older PowerShell versions drop. If the command is not on PATH, read its absolute path from `cli-path` (Step 0 says where that file is) and use that, quoted the same way; PowerShell runs a quoted path only with `&` in front of it.

The installer, `acquire local`, `transcribe`, `keyframes`, and `acquire url` when it transcribes audio can run for many minutes. A command that prints nothing for five minutes is stopped (the default of the [setting](https://geminicli.com/docs/reference/configuration/) `tools.shell.inactivityTimeout`), so run these with `is_background` and wait for them to finish. Shell commands [ask the learner first](https://geminicli.com/docs/reference/policy-engine/) by default. The learner answers the agent's approval prompts; never change the agent's permission settings to skip them.

## Second reading

The second reader is the built-in subagent `generalist` (tool `invoke_agent`). It stops after a number of turns or minutes. When its report is cut short, or in Plan Mode, do the reading yourself.

## Browser tools

Gemini CLI brings a [browser agent](https://geminicli.com/docs/core/subagents/) (`browser_agent`), which is off by default and needs Chrome 144 or later. Only the learner turns it on, in their `settings.json`:
- `agents.overrides.browser_agent.enabled` set to `true`;
- the addresses of the course site and the video platform added to `agents.browser.allowedDomains`, because the [default list](https://geminicli.com/docs/reference/configuration/) holds only GitHub, Google and localhost.

It keeps a browser profile of its own between sessions, so the learner signs in there once. The learner can also add a browser as an [MCP server](https://geminicli.com/docs/tools/mcp-server/). With either, follow [panopto](../adapters/panopto.md), [moodle](../adapters/moodle.md) and the platform adapters in a browser that already holds the learner's sign-in. Its public documentation does not say whether the browser agent can run the page script that the Panopto transcript needs (it names a tool `evaluate_script` without describing it); if it cannot, or in a session without a browser, ask for the files as [generic](generic.md#no-browser-tools) says.

Stop at any sign-in page and ask the learner to sign in. Where the school or the platform allows it, suggest that the learner ticks the option to stay signed in when they sign in, so the agent stops at sign-in pages less often. If the agent is connected to a password manager that asks the learner to confirm each item it fills, the learner may let it fill the sign-in; the agent never sees, types or stores the password. Never ask for a password or a cookie to make up for a missing browser.

## Sources

Written from public documentation read on 2026-12-24; not yet run end to end:
- [Agent Skills](https://geminicli.com/docs/cli/skills/)
- [Shell tool (run_shell_command)](https://geminicli.com/docs/tools/shell/)
- [Policy engine](https://geminicli.com/docs/reference/policy-engine/)
- [Subagents](https://geminicli.com/docs/core/subagents/)
- [Gemini CLI configuration](https://geminicli.com/docs/reference/configuration/)
- [MCP servers with Gemini CLI](https://geminicli.com/docs/tools/mcp-server/)
- [Supported agents](https://github.com/vercel-labs/skills/blob/main/docs/agents.md)
