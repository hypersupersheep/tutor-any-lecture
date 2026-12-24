# Other agents

The workflow is SKILL.md's. This page covers agents without a note of their own, agents without browser tools, Claude.ai uploads, and the Cowork mode of the Claude desktop app.

## Install

For agents that read `~/.agents/skills`, the installer copies the three skills, `tutor-any-lecture`, `handwritten-notes-pdf` and `excalidraw-concept-map`, to `~/.agents/skills/` when `~/.agents` exists (or with `--agents agents`). The agents whose documentation says they read `~/.agents/skills`: [grok-build](grok-build.md), [gemini-cli](gemini-cli.md), [opencode](opencode.md) and [copilot-cli](copilot-cli.md). Each of these notes names the folders its agent reads. For any other agent, copy those three folders into that agent's skills folder by hand. The command itself is installed as SKILL.md, Step 0 says, with `--cli-only` because the skills are already in place; any agent that can run shell commands can use it. On Windows the installer is `powershell -NoProfile -ExecutionPolicy Bypass -File "<skill folder>\scripts\install.ps1"` with its flags (`-Yes -CliOnly`, as in Step 0); it works in Windows PowerShell 5.1 and in PowerShell 7, and from Git Bash. `bash install.sh` is not for Windows.

## Running the command

Pass each `tutor-any-lecture …` call as an argument list when your tool takes one. Otherwise run it as a shell command: put every path in single quotes, and write a single quote inside a path as `'\''`: `it's week 4.mp4` becomes `'it'\''s week 4.mp4'`. Then no file name can run as shell code. In PowerShell, write a single quote inside a single-quoted path or text as `''` instead, and double the curly ones too (‘ ’ ‚ ‛), which PowerShell also reads as single quotes: `Bayes’ rule.pdf` becomes `'Bayes’’ rule.pdf'`. In `--answer`, write “ ” there in place of straight double quotes, which older PowerShell versions drop. PowerShell runs a quoted command path only with `&` in front of it. The installer, `acquire local`, `transcribe`, `keyframes`, and `acquire url` when it transcribes audio can run for many minutes: use the longest timeout your shell tool allows, or run them in the background.

## Second reading

Where your agent can start another one with a context of its own, let that one do the second reading; otherwise do it yourself, as second-reading says.

## No browser tools

Panopto, Moodle and the platform adapters' pages are out of reach: they need a browser that already holds the learner's login. Ask for files instead:
- the slide PDF (see [moodle](../adapters/moodle.md) for where it usually is);
- a transcript or caption export, SRT, VTT or TXT (see [import](../adapters/import.md));
- or the recording itself when the platform offers a download (see [local](../adapters/local.md)).

Public video links still work through `acquire url` (see [url](../adapters/url.md)). Never ask for passwords or cookies to make up for the missing browser.

With browser tools, use the browser's existing login and stop at a sign-in page. Where the school or the platform allows it, suggest that the learner ticks the option to stay signed in when they sign in, so the agent stops at sign-in pages less often. If the agent is connected to a password manager that asks the learner to confirm each item it fills, the learner may let it fill the sign-in; the agent never sees, types or stores the password. If the page only asks which account to use, and just one is signed in, pick it; with several, ask the learner which.

## Claude.ai upload

Zip the folder `tutor-any-lecture` and upload it as a skill. Claude.ai cannot reach files on the learner's computer and cannot process large videos, so this route works from slides, captions and transcripts only: no local media and no local speech recognition. Step 0 still applies in Claude.ai's own environment; if doctor cannot become ready there, the gate cannot run: tell the learner, and suggest an agent on their own computer.

## Cowork (Claude desktop)

The workflow, the writing contract and the guardrails are the same; only the differences below apply. This path has not been run end to end; when the environment behaves differently from this page, follow what you see and tell the learner.

- **Connect folders first.** Cowork cannot see the learner's files until they are connected: request the workspace folder (and the Obsidian vault, if the target is obsidian) with the folder-request tool, for example `mcp__cowork__request_cowork_directory`; skip folders already connected.
- **Two path views.** Read, Write and Edit use the host's paths. The shell runs in a Linux virtual machine where connected folders appear under other paths (usually `/sessions/<session>/mnt/<folder>/`): run `ls` to find them before using them.
- **Set the workspace, in every session.** The virtual machine's own home, where the command puts the workspace and its settings, is gone in the next session. So, once the command is installed and before any other step, run `tutor-any-lecture profile set workspace '<the connected folder, as the shell sees it>'`; units and the quiz log then stay in the learner's folder.
- **Tool mapping.**

  | SKILL.md says | in Cowork |
  |---|---|
  | run a command | the VM shell tool (`mcp__workspace__bash`; older versions call it `Bash`) |
  | install the command | inside the VM, per Step 0; this changes nothing on the host |
  | deliver files | `mcp__cowork__present_files`, for files in the outputs or uploads folder or a connected folder |
  | browser tools, page scripts | the built-in browser tools (`mcp__Claude_Browser__*`), sharing the desktop app's sign-ins |
  | scratch and working files | the outputs folder |

- **Network.** The VM's network allows only package registries and code hosts (PyPI, npm, GitHub, the Ubuntu archive) and Anthropic. Moodle and Panopto are reachable only through the browser tools, and video sites usually not at all.
- **Scripts.** Script paths start from the Base directory shown when the skill loads. If the shell cannot read that path, read the script with Read, write it to the outputs folder and run it from there. `scripts/panopto_extract.js` is pasted into the page-script tool and never goes through the shell.
- **Large script results.** A page-script result over about 50 KB is saved to a tool-results file. If the shell cannot read that file, fetch the result in pieces: let the script store its result in `window.__panopto`, then read `JSON.stringify(window.__panopto).slice(i, i + 40000)` for i = 0, 40000, …; write each piece with Write to the outputs folder, join them, check that the total length matches the page's, and pass the joined file to `tutor-any-lecture acquire panopto --extract`.
- **Not possible in the VM; do it back on the learner's computer** (for example in Claude Code):
  - the audio lesson: `scripts/tts_synthesize.py` needs macOS on Apple Silicon (the script for it can be written here);
  - the map's PNG: the VM has no browser. Run `tutor-any-lecture map render --unit DIR --no-png` there for the editable file;
  - the review sheet (`tutor-any-lecture sheet render`) and the handout (`tutor-any-lecture handout render`): each needs a local Chrome, Chromium or Edge;
  - local speech recognition when there is no transcript: the speech model cannot be downloaded through the VM's network. Ask the learner first, as always.

  Say clearly at delivery what was not done, so the learner can ask for it in an agent on their computer.
