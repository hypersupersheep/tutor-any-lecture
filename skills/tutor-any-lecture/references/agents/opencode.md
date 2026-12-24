# OpenCode

The workflow is SKILL.md's; this page only maps it onto OpenCode.

## Install

OpenCode [loads skills](https://opencode.ai/docs/skills/) from `~/.config/opencode/skills/`, `~/.agents/skills/` and `~/.claude/skills/` for the learner, and from `.opencode/skills/`, `.agents/skills/` and `.claude/skills/` in a project, so a copy the installer made for Claude Code is found too. To put the skill there, use one of:
- `npx skills add hypersupersheep/tutor-any-lecture -g` (without `-g` it goes into the current project only);
- the installer, in a checkout of the repository: `bash install.sh --yes --agents agents` on macOS or Linux, `powershell -NoProfile -ExecutionPolicy Bypass -File install.ps1 -Yes -Agents agents` on Windows.

The command itself is installed as SKILL.md, Step 0 says, with `--cli-only` because the skill is already in place. On Windows the installer is `powershell -NoProfile -ExecutionPolicy Bypass -File "<skill folder>\scripts\install.ps1"` with its flags (`-Yes -CliOnly`, as in Step 0); `bash install.sh` is not for Windows.

## Running the command

The shell tool is [`shell`](https://opencode.ai/docs/tools/). It runs a command in the learner's own shell, or in the one the [`shell` setting](https://opencode.ai/docs/config/) names. Its public documentation does not say whether that is PowerShell on Windows: find out before you quote. Pass each call as an argument list when the tool takes one. Otherwise, in a shell such as bash or zsh, put every path in single quotes, and write a single quote inside a path as `'\''`: `it's week 4.mp4` becomes `'it'\''s week 4.mp4'`. Then no file name can run as shell code. In PowerShell, write a single quote inside a single-quoted path or text as `''` instead, and double the curly ones too (‘ ’ ‚ ‛), which PowerShell also reads as single quotes: `Bayes’ rule.pdf` becomes `'Bayes’’ rule.pdf'`. In `--answer`, write “ ” there in place of straight double quotes, which older PowerShell versions drop. If the command is not on PATH, read its absolute path from `cli-path` (Step 0 says where that file is) and use that, quoted the same way; PowerShell runs a quoted path only with `&` in front of it.

The installer, `acquire local`, `transcribe`, `keyframes`, and `acquire url` when it transcribes audio can run for many minutes. A command is stopped after two minutes unless you give a longer `timeout` (in milliseconds); or set `background`, which has no time limit and reports when the command ends ([tools page](https://opencode.ai/docs/tools/)).

By default OpenCode [runs commands without asking](https://opencode.ai/docs/permissions/), so ask in the chat wherever SKILL.md wants the learner's agreement, such as before installing. The learner answers the agent's approval prompts; never change the agent's permission settings to skip them.

## Second reading

The second reader is the built-in agent `general`, started with the tool `subagent` (`task` in version 1). It runs in the background; go on when its report is there.

## Browser tools

The OpenCode desktop app has a browser that the agent controls through the [`browser` tools](https://opencode.ai/docs/tools/). Its public documentation does not say whether that browser keeps sign-ins between sessions, or whether the agent can run a page script there, which the Panopto transcript needs. Outside the desktop app, the learner can add a browser as an [MCP server](https://opencode.ai/docs/mcp-servers/).

With either, follow [panopto](../adapters/panopto.md), [moodle](../adapters/moodle.md) and the platform adapters in a browser that already holds the learner's sign-in. The desktop app's browser tools do not ask before each step, so keep to the adapters' read-only steps. Without a browser, or when page scripts do not run, ask for the files as [generic](generic.md#no-browser-tools) says.

Stop at any sign-in page and ask the learner to sign in. Where the school or the platform allows it, suggest that the learner ticks the option to stay signed in when they sign in, so the agent stops at sign-in pages less often. If the agent is connected to a password manager that asks the learner to confirm each item it fills, the learner may let it fill the sign-in; the agent never sees, types or stores the password. Never ask for a password or a cookie to make up for a missing browser.

## Sources

Written from public documentation read on 2026-12-24; not yet run end to end:
- [Skills](https://opencode.ai/docs/skills/)
- [Tools](https://opencode.ai/docs/tools/)
- [Agents](https://opencode.ai/docs/agents/)
- [Config](https://opencode.ai/docs/config/)
- [Permissions](https://opencode.ai/docs/permissions/)
- [MCP servers](https://opencode.ai/docs/mcp-servers/)
- [Supported agents](https://github.com/vercel-labs/skills/blob/main/docs/agents.md)
