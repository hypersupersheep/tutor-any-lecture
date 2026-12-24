#!/usr/bin/env bash
# Installer for tutor-any-lecture on macOS and Linux.
# It installs the command-line tool with uv (or, without uv, into a private venv),
# records the tool's full path in <config dir>/cli-path, copies this skill folder and
# the two companion skills beside it (handwritten-notes-pdf, excalidraw-concept-map)
# to your agents, runs `tutor-any-lecture doctor --json --skill <this skill>` and
# ends with the command that runs its selftest.
# A skill of the same name that is not from this project is never replaced.
# It never downloads a script to run it; uv or pip fetch the package itself.
# Runs under bash 3.2 (the macOS system bash): no arrays, no bash 4 syntax.
# On Windows (Git Bash, MSYS, Cygwin) it stops and prints the install.ps1 command.

set -u
unset CDPATH

REPO_URL="https://github.com/hypersupersheep/tutor-any-lecture"
GITHUB_SOURCE="git+$REPO_URL"

usage() {
  cat <<'EOF'
Usage: bash install.sh [--dry-run] [--yes] [--with-asr] [--cli-only]
                       [--agents LIST] [--from PATH|URL]

Installs the tutor-any-lecture command-line tool, records its full path in
<config dir>/cli-path, copies the skill and its companion skills
handwritten-notes-pdf and excalidraw-concept-map to your agents and runs doctor.
A skill of the same name that is not from this project is left alone and named.

  --dry-run         print the plan as PLAN: lines and change nothing
  --yes             never ask for confirmation
  --with-asr        also install speech recognition (the package's asr extra),
                    needed only for audio or video without captions; once it is
                    installed, an update keeps it without this option
  --cli-only        install the command and record its path, but copy no skill
                    folder (cannot be combined with --agents)
  --agents LIST     comma-separated list of claude, codex, agents, any letter case
                    (default: each of them whose home folder exists)
  --from PATH|URL   what to install, passed unchanged to uv or pip
                    (default: this checkout, else the GitHub repository at the
                    release tag v<VERSION>, VERSION being the file in the skill
                    folder, else its default branch for a development VERSION)
  -h, --help        show this text and exit

Exit codes: 0 ready, 1 failed or cancelled, 2 bad option, 3 needs action.
EOF
}

say() { printf '%s\n' "$1"; }
die() { printf '%s\n' "$1" >&2; exit "$2"; }

# ---- options ---------------------------------------------------------------
DRY_RUN=0
YES=0
WITH_ASR=0
CLI_ONLY=0
AGENTS_SET=0
AGENTS_ARG=""
FROM=""
FROM_SET=0
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1 ;;
    --yes) YES=1 ;;
    --with-asr) WITH_ASR=1 ;;
    --cli-only) CLI_ONLY=1 ;;
    --agents)
      [ $# -ge 2 ] || die "install.sh: --agents needs a value: claude, codex or agents (comma-separated)" 2
      AGENTS_ARG="$2"
      AGENTS_SET=1
      shift
      ;;
    --from)
      [ $# -ge 2 ] && [ -n "$2" ] || die "install.sh: --from needs a path or URL" 2
      FROM="$2"
      FROM_SET=1
      shift
      ;;
    -h | --help)
      usage
      exit 0
      ;;
    *) die "install.sh: unknown option: $1 (see --help)" 2 ;;
  esac
  shift
done
if [ "$CLI_ONLY" -eq 1 ] && [ "$AGENTS_SET" -eq 1 ]; then
  die "install.sh: --cli-only copies no skill folder, so it cannot be combined with --agents" 2
fi

# ---- locate this script ----------------------------------------------------
# D is this script's folder as an absolute physical path, whatever the caller's
# current folder. Every cd happens in a subshell, so the caller's folder is kept.
D="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)" || die "install.sh: cannot find its own folder" 1
SKILL_SRC="$(cd -- "$D/.." && pwd -P)" || die "install.sh: cannot find the skill folder" 1

# ---- Windows shells --------------------------------------------------------
# Under Git Bash, MSYS or Cygwin this script would build a broken install, so it
# prints the matching install.ps1 command (same flags, PowerShell names) instead.
OS_NAME="$(uname -s 2>/dev/null)" || OS_NAME=""
case "$OS_NAME" in
  MINGW* | MSYS* | CYGWIN*)
    win_dir="$D"
    if command -v cygpath >/dev/null 2>&1; then
      win_dir="$(cygpath -w "$D" 2>/dev/null)" || win_dir="$D"
    fi
    ps_cmd="powershell -NoProfile -ExecutionPolicy Bypass -File \"$win_dir\\install.ps1\""
    if [ "$DRY_RUN" -eq 1 ]; then ps_cmd="$ps_cmd -DryRun"; fi
    if [ "$YES" -eq 1 ]; then ps_cmd="$ps_cmd -Yes"; fi
    if [ "$WITH_ASR" -eq 1 ]; then ps_cmd="$ps_cmd -WithAsr"; fi
    if [ "$CLI_ONLY" -eq 1 ]; then ps_cmd="$ps_cmd -CliOnly"; fi
    if [ "$AGENTS_SET" -eq 1 ]; then ps_cmd="$ps_cmd -Agents \"$AGENTS_ARG\""; fi
    if [ "$FROM_SET" -eq 1 ]; then
      win_from="$FROM"
      case "$FROM" in
        /*)
          if command -v cygpath >/dev/null 2>&1; then
            win_from="$(cygpath -w "$FROM" 2>/dev/null)" || win_from="$FROM"
          fi
          ;;
      esac
      ps_cmd="$ps_cmd -From \"$win_from\""
    fi
    printf '%s\n' "install.sh: this shell ($OS_NAME) runs on Windows, where this script would build a broken install; run the Windows installer instead:" >&2
    printf '%s\n' "$ps_cmd" >&2
    exit 3
    ;;
esac

[ -n "${HOME:-}" ] || die "install.sh: HOME is not set" 1

# ---- tools -----------------------------------------------------------------
# On macOS without the Command Line Tools, /usr/bin/python3 and /usr/bin/git are
# stubs that open a system dialog, so they are never run and count as absent.
NO_CLT=0
if [ "$OS_NAME" = "Darwin" ] && ! xcode-select -p >/dev/null 2>&1; then
  NO_CLT=1
fi

# find_tool NAME prints the full path of NAME on PATH, or fails when it is absent.
find_tool() {
  found="$(command -v "$1" 2>/dev/null)" || return 1
  [ -n "$found" ] || return 1
  if [ "$NO_CLT" -eq 1 ]; then
    case "$found" in
      /usr/bin/python3 | /usr/bin/git) return 1 ;;
    esac
  fi
  printf '%s\n' "$found"
}

# ---- what to install -------------------------------------------------------
# The skill folder's VERSION names the release tag of the GitHub fallback.
VERSION=""
if [ -f "$SKILL_SRC/VERSION" ]; then
  IFS= read -r VERSION <"$SKILL_SRC/VERSION" || true
  VERSION="${VERSION//[[:space:]]/}"
fi

# names_this_project FILE succeeds when FILE is a pyproject.toml whose [project]
# table holds name = "tutor-any-lecture". Pure bash: each line is compared with
# its spaces, tabs and a trailing CR removed; the table ends at the next "[".
TAB="$(printf '\t')"
CR="$(printf '\r')"
names_this_project() {
  local line in_project=0
  [ -f "$1" ] || return 1
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line%$CR}"
    line="${line//[ $TAB]/}"
    case "$line" in
      "[project]") in_project=1 ;;
      "["*) in_project=0 ;;
      "name=\"tutor-any-lecture\"" | "name='tutor-any-lecture'")
        if [ "$in_project" -eq 1 ]; then
          return 0
        fi
        ;;
    esac
  done <"$1"
  return 1
}

# SOURCE_KIND says where FROM came from: from (--from), checkout, tag (a release
# id in VERSION), dev (a development id, never tagged) or none (no release id).
# A number is 0 or has no leading zero, and letter case counts.
NUM='(0|[1-9][0-9]*)'
TAGGED_RE="^$NUM\\.$NUM\\.$NUM(-rc\\.$NUM)?\$"
DEV_RE="^$NUM\\.$NUM\\.$NUM-dev\\.$NUM\$"
SOURCE_KIND="from"
if [ "$FROM_SET" -eq 0 ]; then
  if names_this_project "$D/../../../pyproject.toml"; then
    FROM="$(cd -- "$D/../../.." && pwd -P)" || die "install.sh: cannot find the repository folder" 1
    SOURCE_KIND="checkout"
  elif [[ $VERSION =~ $TAGGED_RE ]]; then
    FROM="$GITHUB_SOURCE@v$VERSION"
    SOURCE_KIND="tag"
  elif [[ $VERSION =~ $DEV_RE ]]; then
    FROM="$GITHUB_SOURCE"
    SOURCE_KIND="dev"
  else
    FROM="$GITHUB_SOURCE"
    SOURCE_KIND="none"
  fi
fi

GIT=""
case "$FROM" in
  git+*)
    if ! GIT="$(find_tool git)"; then
      if [ "$OS_NAME" = "Darwin" ]; then
        how="get it with 'xcode-select --install' or 'brew install git'"
      else
        how="install it with your system package manager (for example 'sudo apt install git' or 'sudo dnf install git')"
      fi
      die "install.sh: installing from $FROM needs git, which was not found; $how, or pass --from <a checkout or an unpacked download>" 3
    fi
    ;;
esac

# ---- an earlier install ----------------------------------------------------
# An update keeps speech recognition: where an earlier install has it, everything goes
# on as if --with-asr had been given. ASR_STAYS is 1 then.
VENV="$HOME/.tutor-any-lecture/venv"

# holds_asr ENVIRONMENT: true when speech recognition is installed there. It looks for
# the folders and starts no Python: the environment's own may be gone.
holds_asr() {
  local folder
  for folder in "$1"/lib/python*/site-packages/mlx_whisper "$1"/lib/python*/site-packages/faster_whisper; do
    if [ -d "$folder" ]; then
      return 0
    fi
  done
  return 1
}

# asr_is_installed looks in the tool's own environment and, when uv is found, in the
# tool's folder below "uv tool dir", whichever of the two is used now.
asr_is_installed() {
  local tools
  if holds_asr "$VENV"; then
    return 0
  fi
  find_tool uv >/dev/null || return 1
  tools="$(uv tool dir 2>/dev/null)" || return 1
  [ -n "$tools" ] || return 1
  holds_asr "$tools/tutor-any-lecture"
}

ASR_STAYS=0
if [ "$WITH_ASR" -eq 0 ] && asr_is_installed; then
  ASR_STAYS=1
  WITH_ASR=1
fi

# file_url PATH prints the file:// URL of an absolute path, every byte outside
# A-Z a-z 0-9 / . _ ~ - percent-encoded (spaces and CJK names included).
file_url() {
  local LC_ALL=C
  local s="$1" out="" i=0 c n hex
  while [ "$i" -lt "${#s}" ]; do
    c="${s:$i:1}"
    case "$c" in
      [A-Za-z0-9/._~-]) out="$out$c" ;;
      *)
        printf -v n '%d' "'$c"
        [ "$n" -ge 0 ] || n=$((n + 256))
        printf -v hex '%%%02X' "$n"
        out="$out$hex"
        ;;
    esac
    i=$((i + 1))
  done
  printf 'file://%s\n' "$out"
}

# INSTALL_SPEC is what uv or pip installs: the source itself, or with --with-asr the
# requirement "tutor-any-lecture[asr] @ <the source as a URL>".
INSTALL_SPEC="$FROM"
if [ "$WITH_ASR" -eq 1 ]; then
  if [ -d "$FROM" ]; then
    abs="$(cd -- "$FROM" && pwd -P)" || die "install.sh: cannot find the folder $FROM" 1
    src_url="$(file_url "$abs")"
  elif [ -f "$FROM" ]; then
    abs="$(cd -- "$(dirname -- "$FROM")" && pwd -P)" || die "install.sh: cannot find the file $FROM" 1
    src_url="$(file_url "$abs/$(basename -- "$FROM")")"
  else
    src_url="$FROM"
  fi
  INSTALL_SPEC="tutor-any-lecture[asr] @ $src_url"
fi

# ---- agents ----------------------------------------------------------------
# AGENT_NAMES is a space-separated list of fixed words (no arrays, so an empty
# list is safe under set -u in bash 3.2). With --cli-only it stays empty.
AGENT_NAMES=""
add_agent() {
  case " $AGENT_NAMES " in
    *" $1 "*) ;;
    *) AGENT_NAMES="${AGENT_NAMES:+$AGENT_NAMES }$1" ;;
  esac
}
if [ "$CLI_ONLY" -eq 1 ]; then
  :
elif [ "$AGENTS_SET" -eq 1 ]; then
  rest="$AGENTS_ARG,"
  while [ -n "$rest" ]; do
    name="${rest%%,*}"
    rest="${rest#*,}"
    name="${name// /}"
    case "$name" in
      [Cc][Ll][Aa][Uu][Dd][Ee]) add_agent claude ;;
      [Cc][Oo][Dd][Ee][Xx]) add_agent codex ;;
      [Aa][Gg][Ee][Nn][Tt][Ss]) add_agent agents ;;
      *) die "install.sh: unknown agent name '$name' (use claude, codex or agents)" 2 ;;
    esac
  done
else
  for name in claude codex agents; do
    if [ -d "$HOME/.$name" ]; then
      add_agent "$name"
    fi
  done
fi

# ---- the Python for speech recognition -------------------------------------
# asr_too_new prints the first Python that is too new for speech recognition on this
# computer, or nothing when none is: a package it needs (onnxruntime on Windows and
# Linux) has no ready-made files for that version yet. For 3.11 to 3.13 every computer
# has them.
# Macs: the last onnxruntime for Intel (1.23) and the last mlx for macOS before 14 (0.29)
# have files up to Python 3.13.
# Looked up on 2026-12-24; to look again, with X the version and FILE a file that holds
# the line faster-whisper (mlx-whisper for Apple Silicon):
#   uv pip compile --only-binary :all: --python-version X --python-platform windows FILE
# When uname or sw_vers fails, the answer is the lower number.
asr_too_new() {
  local machine macos
  case "$OS_NAME" in
    Darwin)
      machine="$(uname -m 2>/dev/null)" || machine=""
      macos="$(sw_vers -productVersion 2>/dev/null)" || macos=""
      macos="${macos%%.*}"
      case "$macos" in
        "" | *[!0-9]*) macos=0 ;;
      esac
      if [ "$machine" = "arm64" ] && [ "$macos" -ge 14 ]; then
        return 0
      fi
      say "3.14"
      ;;
    "") say "3.14" ;;
    *) say "3.15" ;;
  esac
}
ASR_TOO_NEW=""
if [ "$WITH_ASR" -eq 1 ]; then
  ASR_TOO_NEW="$(asr_too_new)"
fi

# The Pythons uv may take: it uses an installed one that fits, and else fetches the
# newest that fits. Empty when any will do, and when UV_PYTHON is set: somebody has
# chosen. The blank is for install.ps1, which writes the range the same way: it says why.
UV_RANGE=""
if [ -n "$ASR_TOO_NEW" ] && [ -z "${UV_PYTHON:-}" ]; then
  UV_RANGE=">=3.11, <$ASR_TOO_NEW"
fi

# ---- install method --------------------------------------------------------
# python_meets EXE CONDITION: true when EXE starts and its version meets CONDITION.
python_meets() {
  "$1" -c "import sys; raise SystemExit(0 if $2 else 1)" >/dev/null 2>&1
}

# python_version EXE prints its version as 3.13, or fails when EXE does not start.
python_version() {
  "$1" -c "import sys; print(sys.version_info[0], sys.version_info[1], sep='.')" 2>/dev/null
}

# Without uv, the first Python in the list below that is new enough. The order is the
# same with and without --with-asr, so that adding speech recognition later finds the
# same Python. NEW_PY is the first one found that is too new for speech recognition.
METHOD=""
PY=""
NEW_PY=""
if find_tool uv >/dev/null; then
  METHOD="uv"
else
  for candidate in python3.13 python3.12 python3.14 python3.11 python3 python; do
    found="$(find_tool "$candidate")" || continue
    python_meets "$found" "sys.version_info >= (3, 11)" || continue
    if [ -n "$ASR_TOO_NEW" ] && ! python_meets "$found" "sys.version_info < (${ASR_TOO_NEW/./, })"; then
      NEW_PY="${NEW_PY:-$found}"
      continue
    fi
    PY="$found"
    METHOD="venv"
    break
  done
fi
if [ -z "$METHOD" ] && [ -n "$NEW_PY" ]; then
  die "install.sh: speech recognition has no packages for Python $(python_version "$NEW_PY") on this computer yet, and $NEW_PY is the only Python found; install uv (https://docs.astral.sh/uv/getting-started/installation/), which brings a Python that fits, or install Python 3.13, then run this installer again" 3
fi
if [ -z "$METHOD" ]; then
  cat >&2 <<'EOF'
tutor-any-lecture needs uv or Python 3.11 or newer, and found neither on PATH.
Install uv with one of these commands:
  brew install uv
  pipx install uv
  winget install astral-sh.uv   (Windows)
or follow https://docs.astral.sh/uv/getting-started/installation/
Then run this installer again.
EOF
  exit 3
fi

# ---- the venv module -------------------------------------------------------
# A Debian or Ubuntu Python can lack its venv module (the python3-venv package);
# probed here, in the dry run too, so it never ends in "could not create the venv".
check_venv_module() {
  [ "$METHOD" = "venv" ] || return 0
  if ! "$PY" -c "import ensurepip, venv" >/dev/null 2>&1; then
    die "install.sh: $PY has no working venv module (ensurepip is missing); on Debian or Ubuntu run 'sudo apt install python3-venv', or install uv (https://docs.astral.sh/uv/getting-started/installation/), then run this installer again" 3
  fi
}
check_venv_module

# ---- the release tag -------------------------------------------------------
# A release tag that cannot be fetched ends the script here, in the dry run too,
# before any plan line. GitHub answers 401 for a missing repository; the empty
# credential.helper drops every configured helper, and the two variables turn off
# git's terminal prompt and any Credential Manager prompt, so nothing asks to sign in.
check_release_tag() {
  [ "$SOURCE_KIND" = "tag" ] || return 0
  if ! GIT_TERMINAL_PROMPT=0 GCM_INTERACTIVE=never "$GIT" -c credential.helper= \
    ls-remote --exit-code --tags "$REPO_URL" "refs/tags/v$VERSION" >/dev/null 2>&1; then
    die "install.sh: the release tag v$VERSION could not be fetched from $REPO_URL (it is missing, or GitHub cannot be reached); check the network and run this installer again, or pass --from <a checkout or an unpacked download>" 3
  fi
}
check_release_tag

# ---- paths (joined from the environment, never resolved) -------------------
CFG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/tutor-any-lecture"
CLI_PATH_FILE="$CFG_DIR/cli-path"
VENV_PY="$VENV/bin/python"
VENV_CLI="$VENV/bin/tutor-any-lecture"
CLI=""

# The tool's own environment may stand from an earlier install, on another Python or on
# one that is gone, and "python -m venv" would keep that one's bin/python. Then the
# environment is made anew with --clear, which empties $VENV and nothing else.
VENV_CLEAR=""
if [ "$METHOD" = "venv" ] && [ -d "$VENV" ]; then
  venv_version="$(python_version "$VENV_PY")" || venv_version=""
  if [ -z "$venv_version" ] || [ "$venv_version" != "$(python_version "$PY")" ]; then
    VENV_CLEAR="--clear"
  fi
fi

# ---- steps: each takes "plan" (print a PLAN: line) or "run" (do it) ---------
# The dry run, the confirmation prompt and the real run all go through these
# functions, so the printed plan and the real run cannot drift apart.

# The real run's first line when speech recognition stays; the plan says it below.
asr_note() {
  if [ "$ASR_STAYS" -eq 1 ]; then
    say "Speech recognition is installed already, and stays."
  fi
}

# Where a skill copy installs from when that is the default branch: the plan's
# first line, and the real run's next line.
source_note() {
  case "$SOURCE_KIND" in
    dev)
      if [ "$1" = "plan" ]; then
        say "PLAN: install from the default branch (VERSION $VERSION is a development version, which is never tagged)"
      else
        say "Installing from the default branch: VERSION $VERSION is a development version, which is never tagged."
      fi
      ;;
    none)
      if [ "$1" = "plan" ]; then
        say "PLAN: install from the default branch (the skill folder has no release id in VERSION)"
      else
        say "Installing from the default branch: the skill folder has no release id in VERSION."
      fi
      ;;
  esac
}

# The two optional flags, as the plan's next lines.
plan_options() {
  if [ "$ASR_STAYS" -eq 1 ]; then
    say "PLAN: --with-asr on (speech recognition is installed already, and stays)"
  elif [ "$WITH_ASR" -eq 1 ]; then
    say "PLAN: --with-asr on (speech recognition is installed)"
  else
    say "PLAN: --with-asr off (no speech recognition; add it for audio or video without captions)"
  fi
  if [ "$CLI_ONLY" -eq 1 ]; then
    say "PLAN: --cli-only on (the command only; no skill folder is copied)"
  else
    say "PLAN: --cli-only off"
  fi
}

# install_failed MESSAGE ends the script when step 1 or 2 failed. The old environment may
# be empty by then, and the next run would not find speech recognition in it: so when it
# was to be installed, the last line names the option.
install_failed() {
  if [ "$WITH_ASR" -eq 1 ]; then
    printf '%s\n' "$1" >&2
    die "run this installer again with --with-asr to get speech recognition back" 1
  fi
  die "$1" 1
}

# Steps 1 and 2: install the CLI with uv, or into a private venv. Both always
# rebuild, so a reinstall from an updated checkout never keeps the old build.
install_cli() {
  if [ "$METHOD" = "uv" ]; then
    uv_shown="uv tool install --force --reinstall${UV_RANGE:+ --python \"$UV_RANGE\"}"
    if [ "$1" = "plan" ]; then
      say "PLAN: $uv_shown \"$INSTALL_SPEC\""
      return 0
    fi
    uv tool install --force --reinstall ${UV_RANGE:+--python "$UV_RANGE"} "$INSTALL_SPEC" ||
      install_failed "install.sh: '$uv_shown $INSTALL_SPEC' failed"
    bin_dir="$(uv tool dir --bin)" || die "install.sh: 'uv tool dir --bin' failed" 1
    CLI="$bin_dir/tutor-any-lecture"
  else
    if [ "$1" = "plan" ]; then
      say "PLAN: python -m venv ${VENV_CLEAR:+$VENV_CLEAR }$VENV"
      say "PLAN: $VENV_PY -m pip install --upgrade --force-reinstall \"$INSTALL_SPEC\""
      return 0
    fi
    "$PY" -m venv ${VENV_CLEAR:+"$VENV_CLEAR"} "$VENV" ||
      install_failed "install.sh: could not create the venv at $VENV"
    "$VENV_PY" -m pip install --upgrade --force-reinstall "$INSTALL_SPEC" ||
      install_failed "install.sh: 'pip install --upgrade --force-reinstall $INSTALL_SPEC' failed"
    CLI="$VENV_CLI"
  fi
}

# Step 4: record the CLI's full path in <config dir>/cli-path.
write_cli_path() {
  if [ "$1" = "plan" ]; then
    say "PLAN: write $CLI_PATH_FILE"
    return 0
  fi
  [ -f "$CLI" ] || die "install.sh: the command was not found at $CLI after the install" 1
  mkdir -p "$CFG_DIR" || die "install.sh: could not create $CFG_DIR" 1
  printf '%s\n' "$CLI" >"$CLI_PATH_FILE" || die "install.sh: could not write $CLI_PATH_FILE" 1
  say "Recorded $CLI in $CLI_PATH_FILE"
}

# skill_source NAME prints the physical folder NAME is copied from: this skill folder,
# or the companion of that name beside it. It fails when no companion is there whose
# SKILL.md names tutor-any-lecture: another author's skill of that name is not ours to copy.
skill_source() {
  if [ "$1" = "tutor-any-lecture" ]; then
    printf '%s\n' "$SKILL_SRC"
    return 0
  fi
  [ -f "$SKILL_SRC/../$1/SKILL.md" ] || return 1
  LC_ALL=C grep -q -F -e tutor-any-lecture -- "$SKILL_SRC/../$1/SKILL.md" 2>/dev/null || return 1
  (cd -- "$SKILL_SRC/../$1" 2>/dev/null && pwd -P)
}

# same_folder TARGET SOURCE: true when TARGET exists and is physically SOURCE.
same_folder() {
  [ -d "$1" ] || return 1
  resolved="$(cd -- "$1" 2>/dev/null && pwd -P)" || return 1
  [ "$resolved" = "$2" ]
}

# may_replace TARGET: true when nothing stands at TARGET, when it is an empty folder,
# or when it is a folder (or a link to one) whose SKILL.md names tutor-any-lecture.
# Anything else, a folder that cannot be read included, belongs to somebody else.
may_replace() {
  if [ ! -e "$1" ] && [ ! -L "$1" ]; then
    return 0
  fi
  [ -d "$1" ] || return 1
  if [ -f "$1/SKILL.md" ]; then
    LC_ALL=C grep -q -F -e tutor-any-lecture -- "$1/SKILL.md" 2>/dev/null
    return
  fi
  [ ! -L "$1" ] || return 1
  entries="$(ls -A -- "$1" 2>/dev/null)" || return 1
  [ -z "$entries" ]
}

# copy_skill MODE NAME SOURCE SKILLS_DIR copies one skill to SKILLS_DIR/NAME.
copy_skill() {
  target="$4/$2"
  if same_folder "$target" "$3"; then
    if [ "$1" = "plan" ]; then
      say "PLAN: skip $target (same folder as the skill source)"
    else
      say "skip $target (same folder as the skill source)"
    fi
    return 0
  fi
  if ! may_replace "$target"; then
    if [ "$1" = "plan" ]; then
      say "PLAN: skip $2 (another skill stands at $target)"
    else
      say "skip $2 (another skill stands at $target; rename or remove it, then run this again)"
    fi
    return 0
  fi
  if [ "$1" = "plan" ]; then
    say "PLAN: copy $3 to $target"
    return 0
  fi
  mkdir -p "$4" || die "install.sh: could not create $4" 1
  # Only a path named exactly <agent home>/skills/<one of the three names> is removed,
  # and only when may_replace said that it is ours or empty.
  # A symlink is removed as a link; what it points to is left alone.
  if [ -e "$target" ] || [ -L "$target" ]; then
    rm -rf "$target" || die "install.sh: could not remove the old copy at $target" 1
  fi
  cp -R "$3" "$target" || die "install.sh: could not copy the skill to $target" 1
  say "Copied $2 to $target"
}

# Step 5: copy the three skills to each agent (nothing with --cli-only).
copy_skills() {
  if [ "$CLI_ONLY" -eq 1 ]; then
    return 0
  fi
  if [ -z "$AGENT_NAMES" ]; then
    if [ "$1" = "plan" ]; then
      say "PLAN: skip copying skills (no agent folder found; use --agents claude,codex,agents)"
    else
      say "Note: no agent folder found (~/.claude, ~/.codex, ~/.agents), so no skill was copied; use --agents claude,codex,agents to choose."
    fi
    return 0
  fi
  for skill in tutor-any-lecture handwritten-notes-pdf excalidraw-concept-map; do
    if ! source="$(skill_source "$skill")"; then
      if [ "$1" = "plan" ]; then
        say "PLAN: skip $skill (no copy from this project beside the skill folder)"
      else
        say "skip $skill (no copy from this project beside the skill folder)"
      fi
      continue
    fi
    for agent in $AGENT_NAMES; do
      copy_skill "$1" "$skill" "$source" "$HOME/.$agent/skills"
    done
  done
}

# Step 6: doctor, asked about this skill folder (planned here; run by its full
# path below).
plan_doctor() {
  say "PLAN: run tutor-any-lecture doctor --json --skill \"$SKILL_SRC\""
}

# selftest_command CLI prints the line that runs CLI's selftest, for pasting into
# a shell: CLI in single quotes, each ' written as '\''.
selftest_command() {
  local q="'" rep="'\\''"
  printf "'%s' selftest\n" "${1//$q/$rep}"
}

# Step 8: the last line, so the command can be reached even when it is not on PATH.
# The dry run asks uv for its tool folder at the most, so the plan names uv's bin folder
# in words.
print_selftest_command() {
  if [ "$1" = "plan" ]; then
    if [ "$METHOD" = "uv" ]; then
      planned="<uv tool bin folder>/tutor-any-lecture"
    else
      planned="$VENV_CLI"
    fi
    say "PLAN: print the selftest command: $(selftest_command "$planned")"
  else
    selftest_command "$CLI"
  fi
}

print_plan() {
  source_note plan
  plan_options
  install_cli plan
  write_cli_path plan
  copy_skills plan
  plan_doctor
  print_selftest_command plan
}

# ---- dry run ---------------------------------------------------------------
if [ "$DRY_RUN" -eq 1 ]; then
  print_plan
  exit 0
fi

# ---- confirmation (only with a terminal and without --yes) -----------------
if [ "$YES" -eq 0 ] && [ -t 0 ]; then
  print_plan
  printf 'Proceed? [y/N] '
  answer=""
  read -r answer || answer=""
  case "$answer" in
    y | Y | yes | Yes | YES) ;;
    *)
      say "Nothing was changed."
      exit 1
      ;;
  esac
fi

# ---- real run --------------------------------------------------------------
asr_note
source_note run
install_cli run
write_cli_path run
copy_skills run
# Steps 6 and 7: run doctor by its full path; its JSON line is the second-to-last
# stdout line, and its exit code (0 ready, 3 not ready) is ours. A command older
# than --skill (installed with --from) exits 2 on it, so doctor runs once more
# without it.
"$CLI" doctor --json --skill "$SKILL_SRC"
code=$?
if [ "$code" -eq 2 ]; then
  "$CLI" doctor --json
  code=$?
fi
# Step 8: the selftest command, whatever doctor said.
print_selftest_command run
exit "$code"
