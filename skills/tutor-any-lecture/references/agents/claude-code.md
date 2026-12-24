# Claude Code

The workflow is SKILL.md's; this page only maps it onto Claude Code's tools. Read one reference in a call with the Read tool.

## Install

The installer copies the three skills, `tutor-any-lecture`, `handwritten-notes-pdf` and `excalidraw-concept-map`, to `~/.claude/skills/` when `~/.claude` exists (or with `--agents claude`); Claude Code then lists them among its skills. The command itself is installed as SKILL.md, Step 0 says, with `--cli-only` because the skill is already in place. On Windows the installer is `powershell -NoProfile -ExecutionPolicy Bypass -File "<skill folder>\scripts\install.ps1"` with its flags (`-Yes -CliOnly`, as in Step 0); it works in Windows PowerShell 5.1 and in PowerShell 7, and from Git Bash. `bash install.sh` is not for Windows.

**Plugin route.** With `/plugin marketplace add hypersupersheep/tutor-any-lecture` and then `/plugin install tutor-any-lecture@tutor-any-lecture`, Claude Code keeps its own copy of the repository, in the folder [its plugin documentation](https://code.claude.com/docs/en/plugins/loading) names, and loads the skill from it. Step 0's installer, run from that copy with `--cli-only`, finds the project's `pyproject.toml` two folders above the skill folder and installs the command from that copy, without git or a release tag. After a plugin update, doctor's `skill_version` check says whether to run it again. This route has not yet been run end to end.

## Running the command

Run every `tutor-any-lecture …` call with the Bash tool (on Windows it runs Git Bash, so the same quoting applies). Put every path in single quotes, and write a single quote inside a path as `'\''`: `it's week 4.mp4` becomes `'it'\''s week 4.mp4'`. Then no file name can run as shell code. If the command is not on PATH, use the absolute path stored in `cli-path`, quoted the same way. A long unit path may stand in a variable, within one call: `D='<unit folder>'; tutor-any-lecture verify --unit "$D"`.

The installer, `acquire local`, `transcribe`, `keyframes`, and `acquire url` when it transcribes audio can run for many minutes: give the Bash call its maximum timeout (10 minutes), or run it in the background and wait for it to finish. A stopped command cleans up after itself; run it again.

## Second reading

The second reader is a subagent of the type `general-purpose`, started with the `Agent` tool (`Task` in older versions). Never use `fork`: it takes this conversation along. The report may arrive later; go on when it is there.

## Browser tools

Panopto, Moodle and the platform adapters' pages need a browser that already holds the learner's login. Claude Code can use either:
- **Claude in Chrome**, the browser extension that acts in the learner's own Chrome (tools named `mcp__claude-in-chrome__*`, with `javascript_tool` for page scripts);
- **the built-in browser** of the Claude desktop app (tools named `mcp__Claude_Browser__*`, with its own `javascript_tool`), whose sign-ins persist across sessions.

Use whichever is connected; load its tools before the first step. Navigate, read the page as text, and run page scripts with `javascript_tool`: the activity listing and `scripts/panopto_extract.js` from [panopto](../adapters/panopto.md) are pasted as the script's code (read the file with the Read tool first). Never click Download, Edit, Share or similar controls, and stop at any sign-in or "Verify you are human" page and ask the learner.

Where the school or the platform allows it, suggest that the learner ticks the option to stay signed in when they sign in, so the agent stops at sign-in pages less often. If the agent is connected to a password manager that asks the learner to confirm each item it fills, the learner may let it fill the sign-in; the agent never sees, types or stores the password.

## Large script results

A `javascript_tool` result larger than about 50 KB is not placed in the conversation: Claude Code saves it to a file and shows its path, like `…/tool-results/toolu_….json`. That file holds a list `[{"type": "text", "text": "<json>"}]`, which `acquire panopto` reads as it is. Pass the path straight on:

```
tutor-any-lecture acquire panopto --extract <path shown in the tool result> --unit DIR
```

A smaller result appears inline: write it unchanged to a file with the Write tool, then pass that file. Never retype or summarise the transcript.

## Delivering

Send the delivered files to the learner with the session's file-sharing tool when one exists; otherwise list their absolute paths.
