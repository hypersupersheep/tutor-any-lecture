# Grok Build (formerly Cursor)

The workflow is SKILL.md's; this page only maps it onto Grok Build.

## Install

Since 30 November 2026 [Cursor is called Grok Build](https://grok.com/news/cursor-is-now-grok-build): a desktop app, whose main window is the Agents Window, and a terminal app, `grok`. The folder names below keep `.cursor`.

It [loads skills](https://docs.grok.com/build/agents-window/skills) from `~/.agents/skills/` and `~/.cursor/skills/` for the learner, and from `.agents/skills/` and `.cursor/skills/` in a project. It also reads `~/.claude/skills/` and `~/.codex/skills/`, so a copy the installer made for Claude Code or Codex is found too. Prefer `~/.agents/skills/`: the terminal app (`grok`) reads that one as well. To put the skill there, use one of:
- `npx skills add hypersupersheep/tutor-any-lecture -g` (without `-g` it goes into the current project only);
- the installer, in a checkout of the repository: `bash install.sh --yes --agents agents` on macOS or Linux, `powershell -NoProfile -ExecutionPolicy Bypass -File install.ps1 -Yes -Agents agents` on Windows.

The command itself is installed as SKILL.md, Step 0 says, with `--cli-only` because the skill is already in place. On Windows the installer is `powershell -NoProfile -ExecutionPolicy Bypass -File "<skill folder>\scripts\install.ps1"` with its flags (`-Yes -CliOnly`, as in Step 0); `bash install.sh` is not for Windows.

## Running the command

The agent [runs shell commands](https://docs.grok.com/build/agents-window/agent/overview) in the first terminal profile the app finds; the learner can choose another with "Terminal: Select Default Profile". Its public documentation does not say whether that is PowerShell on Windows: find out before you quote. Pass each call as an argument list when the tool takes one. Otherwise, in a shell such as bash or zsh, put every path in single quotes, and write a single quote inside a path as `'\''`: `it's week 4.mp4` becomes `'it'\''s week 4.mp4'`. Then no file name can run as shell code. In PowerShell, write a single quote inside a single-quoted path or text as `''` instead, and double the curly ones too (‘ ’ ‚ ‛), which PowerShell also reads as single quotes: `Bayes’ rule.pdf` becomes `'Bayes’’ rule.pdf'`. In `--answer`, write “ ” there in place of straight double quotes, which older PowerShell versions drop. If the command is not on PATH, read its absolute path from `cli-path` (Step 0 says where that file is) and use that, quoted the same way; PowerShell runs a quoted path only with `&` in front of it.

The installer, `acquire local`, `transcribe`, `keyframes`, and `acquire url` when it transcribes audio can run for many minutes: use the longest timeout the tool allows, or run them in the background. Its public documentation does not say whether a command is stopped after a set time.

The [run mode](https://docs.grok.com/build/agents-window/agent/security/run-modes) decides which commands wait for the learner and which run in a sandbox. The sandbox writes only inside the open project and temporary folders, and blocks the network except for a list of addresses, by default those of common package managers and language tools. So the installer, a workspace outside the project, `acquire url`, the first transcription and the first `map render`, `sheet render` or `handout render` may need to run outside it: when one fails that way, ask the learner to allow that command, and run it again. The learner answers the agent's approval prompts; never change the agent's permission settings to skip them.

## Second reading

The second reader is a subagent with a context of its own, started with the task tool; in the terminal leave its type out, which gives `general-purpose`. Go on when its report is there.

## Browser tools

The app has a [browser of its own](https://docs.grok.com/build/agents-window/agent/tools/browser), with nothing to install. It keeps sign-ins between sessions, separately for each project, so the learner signs in there once. Once it holds the learner's sign-in, follow [panopto](../adapters/panopto.md), [moodle](../adapters/moodle.md) and the platform adapters with it: navigate and read the page. Its public documentation does not say whether the agent can run a page script there, which the Panopto transcript needs; if it cannot, or in a session without the browser, ask for the files as [generic](generic.md#no-browser-tools) says. The learner can also add a browser as an [MCP server](https://docs.grok.com/build/agents-window/mcp).

Stop at any sign-in page and ask the learner to sign in. Where the school or the platform allows it, suggest that the learner ticks the option to stay signed in when they sign in, so the agent stops at sign-in pages less often. If the agent is connected to a password manager that asks the learner to confirm each item it fills, the learner may let it fill the sign-in; the agent never sees, types or stores the password. Never ask for a password or a cookie to make up for a missing browser.

## Sources

Written from public documentation read on 2026-12-24; not yet run end to end:
- [Agent skills](https://docs.grok.com/build/agents-window/skills)
- [Skills, plugins & marketplaces](https://docs.grok.com/build/features/skills-plugins-marketplaces)
- [Grok Build agent](https://docs.grok.com/build/agents-window/agent/overview)
- [Run modes](https://docs.grok.com/build/agents-window/agent/security/run-modes)
- [Subagents in the agents window](https://docs.grok.com/build/agents-window/subagents)
- [Subagents](https://docs.grok.com/build/features/subagents)
- [Browser](https://docs.grok.com/build/agents-window/agent/tools/browser)
- [Model context protocol (MCP)](https://docs.grok.com/build/agents-window/mcp)
- [Cursor is now Grok Build](https://grok.com/news/cursor-is-now-grok-build)
- [Supported agents](https://github.com/vercel-labs/skills/blob/main/docs/agents.md)
