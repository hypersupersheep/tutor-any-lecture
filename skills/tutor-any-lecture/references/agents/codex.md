# Codex

The workflow is SKILL.md's; this page only maps it onto Codex.

## Install

The installer copies the three skills, `tutor-any-lecture`, `handwritten-notes-pdf` and `excalidraw-concept-map`, to `~/.codex/skills/` when `~/.codex` exists (or with `--agents codex`). The command itself is installed as SKILL.md, Step 0 says, with `--cli-only` because the skill is already in place. On Windows the installer is `powershell -NoProfile -ExecutionPolicy Bypass -File "<skill folder>\scripts\install.ps1"` with its flags (`-Yes -CliOnly`, as in Step 0); it works in Windows PowerShell 5.1 and in PowerShell 7, and from Git Bash. `bash install.sh` is not for Windows.

## Calling the command

Run each `tutor-any-lecture …` call as an argument list when the tool takes one. Otherwise run it as a shell command: put every path in single quotes, and write a single quote inside a path as `'\''`: `it's week 4.mp4` becomes `'it'\''s week 4.mp4'`. Then no file name can run as shell code. In PowerShell, write a single quote inside a single-quoted path or text as `''` instead, and double the curly ones too (‘ ’ ‚ ‛), which PowerShell also reads as single quotes: `Bayes’ rule.pdf` becomes `'Bayes’’ rule.pdf'`. In `--answer`, write “ ” there in place of straight double quotes, which older PowerShell versions drop. If the command is not on PATH, read its absolute path from `${XDG_CONFIG_HOME:-$HOME/.config}/tutor-any-lecture/cli-path` (or `%APPDATA%\tutor-any-lecture\cli-path` on Windows) and use that, quoted the same way; PowerShell runs a quoted path only with `&` in front of it.

A sandbox that blocks network access stops the commands that need it: the installer (packages from PyPI, and the source from GitHub when the skill folder is not inside a checkout), `acquire url` (the video site), the first local transcription (the speech model download), and `map render` without `--no-png`, `sheet render` and `handout render`. Each of these three fetches its pinned library, and the last two the fonts the text needs, every file once: the first render needs the network and later ones do not, except that a text in another script may need one more font. When a command fails that way, ask the learner to allow network access for that command, and run it again; every other command works offline. The installer, transcription and `keyframes` can run for many minutes: give them the longest timeout the sandbox allows, or run them in the background.

The sandbox also stops writes outside the open folder. The configuration folder lies there, so doctor's `config_dir` check fails on a sound install and `profile set` cannot save; so do the default workspace `~/TutorAnyLecture` and the browser that `map render`, `sheet render` and `handout render` start. When a command fails with "Operation not permitted", "Permission denied" or "Read-only file system", ask the learner to allow that command outside the sandbox, and run it again only when they do. Do not point XDG_CONFIG_HOME or the workspace somewhere else to get round it: the recorded path, the settings and the quiz log would stay behind.

## Second reading

This skill asks you to delegate the second reading to one subagent. Start it with `spawn_agent`, and where the tool has the field `fork_turns`, set it to `none`: otherwise the subagent takes this conversation along and is no fresh reader.

## Without browser tools

Panopto, Moodle and the platform adapters' pages are out of reach without a browser that holds the learner's login. Then:
- ask the learner for the files instead: the slide PDF, and a transcript or caption export (SRT, VTT or TXT; see [import](../adapters/import.md)), or the recording itself when the platform offers a download (see [local](../adapters/local.md));
- public video links still work through `acquire url` (see [url](../adapters/url.md)), because the command fetches captions itself;
- never ask for a password or a cookie to get around the missing browser.

If browser tools are connected, follow [panopto](../adapters/panopto.md), [moodle](../adapters/moodle.md) or the platform's own adapter with them: navigate, read the page, run page scripts, and save a large script result to a file before passing it to `acquire panopto --extract`. Stop at a sign-in page and ask the learner to sign in. Where the school or the platform allows it, suggest that the learner ticks the option to stay signed in when they sign in, so the agent stops at sign-in pages less often. If the agent is connected to a password manager that asks the learner to confirm each item it fills, the learner may let it fill the sign-in; the agent never sees, types or stores the password.
