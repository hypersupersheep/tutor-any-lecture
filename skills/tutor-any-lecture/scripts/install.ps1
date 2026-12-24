# Installer for tutor-any-lecture on Windows.
# It installs the command-line tool with uv (or, without uv, into a private venv),
# records the tool's full path in <config dir>\cli-path, copies this skill folder and
# the two companion skills beside it (handwritten-notes-pdf, excalidraw-concept-map)
# to your agents, runs `tutor-any-lecture doctor --json --skill <this skill>` and
# ends with the command that runs its selftest.
# A skill of the same name that is not from this project is never replaced.
# It never downloads a script to run it; uv or pip fetch the package itself.
# Works in Windows PowerShell 5.1 and PowerShell 7.
#
# Usage:
#   powershell -NoProfile -ExecutionPolicy Bypass -File install.ps1 [options]
#
#   -DryRun          print the plan as PLAN: lines and change nothing
#   -Yes             never ask for confirmation
#   -WithAsr         also install speech recognition (the package's asr extra),
#                    needed only for audio or video without captions; once it is
#                    installed, an update keeps it without this option
#   -CliOnly         install the command and record its path, but copy no skill
#                    folder (cannot be combined with -Agents)
#   -Agents LIST     comma-separated list of claude, codex, agents, any letter case
#                    (default: each of them whose home folder exists)
#   -From PATH|URL   what to install, passed unchanged to uv or pip
#                    (default: this checkout, else the GitHub repository at the
#                    release tag v<VERSION>, VERSION being the file in the skill
#                    folder, else its default branch for a development VERSION)
#
# Exit codes: 0 ready, 1 failed or cancelled, 2 bad option, 3 needs action.
[CmdletBinding(PositionalBinding = $false)]
param(
    [switch]$DryRun,
    [switch]$Yes,
    [switch]$WithAsr,
    [switch]$CliOnly,
    [string[]]$Agents,
    [string]$From,
    # Anything else lands here and is refused below with exit code 2.
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$Rest
)
$ErrorActionPreference = 'Stop'
$RepoUrl = 'https://github.com/hypersupersheep/tutor-any-lecture'
$GitHubSource = 'git+' + $RepoUrl

# [Console]::Out writes in the console's code page (OEM by default), which would
# turn a CJK path into '?'. Output is UTF-8 (no BOM) from the first line on, and
# Exit-Installer, the only way out of this script, puts the earlier state back:
# under .\install.ps1 this process is the caller's session.
$script:SavedOutputEncoding = $null
$script:SavedOut = $null
try {
    $script:SavedOutputEncoding = [Console]::OutputEncoding
    $utf8 = New-Object System.Text.UTF8Encoding($false)
    [Console]::OutputEncoding = $utf8
    # A redirected [Console]::Out made before this line keeps its old encoding, so
    # it is replaced by a UTF-8 writer on the same stream for the length of the run.
    if ([Console]::IsOutputRedirected -and ([Console]::Out.Encoding.CodePage -ne 65001)) {
        $writer = New-Object System.IO.StreamWriter -ArgumentList @([Console]::OpenStandardOutput(), $utf8)
        $writer.AutoFlush = $true
        $script:SavedOut = [Console]::Out
        [Console]::SetOut($writer)
    }
} catch { }

function Exit-Installer([int]$Code) {
    if ($null -ne $script:SavedOut) {
        try {
            [Console]::Out.Flush()
            [Console]::SetOut($script:SavedOut)
        } catch { }
    }
    if ($null -ne $script:SavedOutputEncoding) {
        try { [Console]::OutputEncoding = $script:SavedOutputEncoding } catch { }
    }
    exit $Code
}

function Say([string]$Message) {
    [Console]::Out.WriteLine($Message)
}

function Fail([string]$Message, [int]$Code) {
    [Console]::Error.WriteLine($Message)
    Exit-Installer $Code
}

# Run a native command of the install with each argument passed separately; stop
# with exit 1 when it fails. Native commands never stop a script on their own, so
# the exit code is checked here. The old environment may be empty by then, and the
# next run would not find speech recognition in it: so when it was to be installed,
# the last line names the option.
function Invoke-Native([string]$What, [string]$Exe, [string[]]$Arguments) {
    $ErrorActionPreference = 'Continue'
    & $Exe @Arguments | Out-Host
    if ($LASTEXITCODE -ne 0) {
        $message = "install.ps1: $What failed (exit code $LASTEXITCODE)."
        if ($WithAsr) {
            $message += [Environment]::NewLine + 'run this installer again with -WithAsr to get speech recognition back'
        }
        Fail $message 1
    }
}

# ---- options ---------------------------------------------------------------
if ($Rest -and $Rest.Count -gt 0) {
    Fail ('install.ps1: unknown option: ' + ($Rest -join ' ') + ' (see the comments at the top of install.ps1).') 2
}
if ($CliOnly -and $PSBoundParameters.ContainsKey('Agents')) {
    Fail 'install.ps1: -CliOnly copies no skill folder, so it cannot be combined with -Agents.' 2
}

# ---- locate this script ----------------------------------------------------
# $PSScriptRoot is this script's folder as an absolute path, whatever the
# caller's current folder. The caller's current folder is never changed.
$D = $PSScriptRoot
$SkillSrc = [System.IO.Path]::GetFullPath((Join-Path $D '..'))

# ---- what to install -------------------------------------------------------
# The skill folder's VERSION names the release tag of the GitHub fallback.
$Version = ''
$VersionFile = Join-Path $SkillSrc 'VERSION'
if (Test-Path -LiteralPath $VersionFile -PathType Leaf) {
    $Version = ([System.IO.File]::ReadAllText($VersionFile, (New-Object System.Text.UTF8Encoding($false)))).Trim()
}
# True when the file is a pyproject.toml whose [project] table holds
# name = "tutor-any-lecture". It is read as UTF-8; each line is compared with its
# spaces, tabs and a trailing CR removed, and the table ends at the next '['.
function Test-NamesThisProject([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        return $false
    }
    try {
        $text = [System.IO.File]::ReadAllText($Path, (New-Object System.Text.UTF8Encoding($false)))
    } catch {
        return $false
    }
    $inProject = $false
    foreach ($raw in $text.Split("`n")) {
        $line = $raw
        if ($line.EndsWith("`r")) {
            $line = $line.Substring(0, $line.Length - 1)
        }
        $line = $line.Replace(' ', '').Replace("`t", '')
        if ($line -ceq '[project]') {
            $inProject = $true
        } elseif ($line.StartsWith('[')) {
            $inProject = $false
        } elseif ($inProject -and (($line -ceq 'name="tutor-any-lecture"') -or ($line -ceq "name='tutor-any-lecture'"))) {
            return $true
        }
    }
    return $false
}

# $SourceKind says where $From came from: from (-From), checkout, tag (a release
# id in VERSION), dev (a development id, never tagged) or none (no release id).
# A number is 0 or has no leading zero, and letter case counts (-cmatch).
$Num = '(0|[1-9][0-9]*)'
$TaggedPattern = '^' + $Num + '\.' + $Num + '\.' + $Num + '(-rc\.' + $Num + ')?$'
$DevPattern = '^' + $Num + '\.' + $Num + '\.' + $Num + '-dev\.' + $Num + '$'
$SourceKind = 'from'
if ($PSBoundParameters.ContainsKey('From')) {
    if ([string]::IsNullOrEmpty($From)) {
        Fail 'install.ps1: -From needs a path or URL.' 2
    }
} elseif (Test-NamesThisProject (Join-Path $D '../../../pyproject.toml')) {
    $From = [System.IO.Path]::GetFullPath((Join-Path $D '../../..'))
    $SourceKind = 'checkout'
} elseif ($Version -cmatch $TaggedPattern) {
    $From = $GitHubSource + '@v' + $Version
    $SourceKind = 'tag'
} elseif ($Version -cmatch $DevPattern) {
    $From = $GitHubSource
    $SourceKind = 'dev'
} else {
    $From = $GitHubSource
    $SourceKind = 'none'
}

$GitExe = ''
if ($From -like 'git+*') {
    $gitCommand = Get-Command 'git' -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $gitCommand) {
        Fail "install.ps1: installing from $From needs git, which was not found; get it with 'winget install Git.Git', or pass -From <a checkout or an unpacked download>." 3
    }
    $GitExe = $gitCommand.Path
}

if ([string]::IsNullOrEmpty($env:USERPROFILE)) {
    Fail 'install.ps1: USERPROFILE is not set.' 1
}
$HomeDir = $env:USERPROFILE

# ---- an earlier install ----------------------------------------------------
# An update keeps speech recognition: where an earlier install has it, everything goes
# on as if -WithAsr had been given. $AsrStays is true then.
$LocalAppData = $env:LOCALAPPDATA
if ([string]::IsNullOrEmpty($LocalAppData)) {
    $LocalAppData = $HomeDir + '\AppData\Local'
}
$Venv = $LocalAppData + '\tutor-any-lecture\venv'

# The folder that uv answers to 'tool dir' or 'tool dir --bin'; '' when uv fails or
# names none. uv prints UTF-8; read it as UTF-8 so a non-ASCII user folder survives.
# uv's own error text is dropped, or left on the screen with -ShowErrors.
# $LASTEXITCODE holds uv's exit code afterwards.
function Get-UvFolder([string[]]$Arguments, [switch]$ShowErrors) {
    $ErrorActionPreference = 'Continue'
    $saved = [Console]::OutputEncoding
    try {
        try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false) } catch { }
        if ($ShowErrors) {
            $answer = & uv @Arguments
        } else {
            $answer = & uv @Arguments 2>$null
        }
    } catch {
        return ''
    } finally {
        try { [Console]::OutputEncoding = $saved } catch { }
    }
    if ($LASTEXITCODE -ne 0) {
        return ''
    }
    $last = @($answer) | Select-Object -Last 1
    return "$last".Trim()  # quotes make '' of nothing; [string] makes $null of it
}

# True when speech recognition is installed in an environment. It looks for the folders
# and starts no Python: the environment's own may be gone.
function Test-HoldsAsr([string]$Environment) {
    foreach ($package in @('mlx_whisper', 'faster_whisper')) {
        try {
            if (Test-Path -LiteralPath ($Environment + '\Lib\site-packages\' + $package) -PathType Container) {
                return $true
            }
        } catch { }
    }
    return $false
}

# Looks in the tool's own environment and, when uv is found, in the tool's folder below
# 'uv tool dir', whichever of the two is used now.
function Test-AsrIsInstalled {
    if (Test-HoldsAsr $Venv) {
        return $true
    }
    if (-not (Get-Command 'uv' -CommandType Application -ErrorAction SilentlyContinue)) {
        return $false
    }
    $tools = Get-UvFolder @('tool', 'dir')
    if ($tools -eq '') {
        return $false
    }
    return (Test-HoldsAsr ($tools + '\tutor-any-lecture'))
}

$AsrStays = $false
if ((-not $WithAsr) -and (Test-AsrIsInstalled)) {
    $AsrStays = $true
    $WithAsr = $true
}

# The file:// URL of an absolute path (C:\..., \\server\share\... or /...), each
# segment percent-encoded as UTF-8 so spaces and CJK names survive.
function ConvertTo-FileUrl([string]$Path) {
    $p = $Path.Replace('\', '/')
    if ($p.StartsWith('//')) {
        $p = $p.Substring(2)
    } elseif (-not $p.StartsWith('/')) {
        $p = '/' + $p
    }
    $parts = @()
    foreach ($segment in $p.Split('/')) {
        if ($segment -match '^[A-Za-z]:$') {
            $parts += $segment
        } else {
            $parts += [System.Uri]::EscapeDataString($segment)
        }
    }
    return 'file://' + ($parts -join '/')
}

# $InstallSpec is what uv or pip installs: the source itself, or with -WithAsr the
# requirement "tutor-any-lecture[asr] @ <the source as a URL>".
$InstallSpec = $From
if ($WithAsr) {
    $SourceUrl = $From
    if (($From -notmatch '^[A-Za-z][A-Za-z0-9+.-]+://') -and (Test-Path -LiteralPath $From)) {
        $SourceUrl = ConvertTo-FileUrl ((Resolve-Path -LiteralPath $From).ProviderPath)
    }
    $InstallSpec = 'tutor-any-lecture[asr] @ ' + $SourceUrl
}

# ---- agents ----------------------------------------------------------------
# -Agents is a string array; each element is split on ',' so that both
# `-Agents claude,codex` typed in PowerShell and the single string that
# `pwsh -File` passes work.
# With -CliOnly the list stays empty.
$AgentNames = New-Object System.Collections.Generic.List[string]
if ($CliOnly) {
    # no skill folder is copied
} elseif ($PSBoundParameters.ContainsKey('Agents')) {
    foreach ($element in $Agents) {
        foreach ($part in ([string]$element).Split(',')) {
            $name = $part.Trim().ToLowerInvariant()
            if (@('claude', 'codex', 'agents') -notcontains $name) {
                Fail "install.ps1: unknown agent name '$name' (use claude, codex or agents)." 2
            }
            if (-not $AgentNames.Contains($name)) {
                $AgentNames.Add($name)
            }
        }
    }
} else {
    foreach ($name in @('claude', 'codex', 'agents')) {
        if (Test-Path -LiteralPath ($HomeDir + '\.' + $name) -PathType Container) {
            $AgentNames.Add($name)
        }
    }
}

# ---- the Python for speech recognition -------------------------------------
# The first Python that is too new for speech recognition on Windows: a package it
# needs (onnxruntime) has no ready-made files for that version yet. Looked up on
# 2026-12-24; to look again, with X the version and FILE a file that holds the line
# faster-whisper:
#   uv pip compile --only-binary :all: --python-version X --python-platform windows FILE
# (install.sh has the numbers of the other systems.)
function Get-AsrTooNew {
    return '3.15'
}

# The Pythons uv may take: it uses an installed one that fits, and else fetches the
# newest that fits. Empty when any will do, and when UV_PYTHON is set: somebody has
# chosen. The blank after the comma makes PowerShell put the range in quotation marks:
# where uv is a .cmd or .bat file, cmd would read a bare > or < as a redirection.
function Get-UvRange {
    if ($WithAsr -and [string]::IsNullOrEmpty($env:UV_PYTHON)) {
        return ('>=3.11, <' + (Get-AsrTooNew))
    }
    return ''
}

# ---- install method --------------------------------------------------------
# Put an environment variable back to a saved value; $null removes it.
# ($Value has no type, so $null stays $null instead of becoming ''.)
function Restore-EnvVar([string]$Name, $Value) {
    if ($null -eq $Value) {
        Remove-Item -LiteralPath ('Env:' + $Name) -ErrorAction SilentlyContinue
    } else {
        Set-Item -LiteralPath ('Env:' + $Name) -Value $Value
    }
}

# The last line that a Python prints for a piece of code; '' when it does not start or
# fails. The code holds no double quotes: Windows PowerShell 5.1 would lose them.
function Get-PythonAnswer([string]$Exe, [string[]]$Prefix, [string]$Code) {
    $ErrorActionPreference = 'Continue'
    try {
        $answer = & $Exe @Prefix -c $Code 2>$null
    } catch {
        return ''
    }
    if ($LASTEXITCODE -ne 0) {
        return ''
    }
    $last = @($answer) | Select-Object -Last 1
    return "$last".Trim()  # as in Get-UvFolder
}

# True when a Python starts and its version meets the condition.
function Test-Python([string]$Exe, [string[]]$Prefix, [string]$Condition) {
    $ErrorActionPreference = 'Continue'
    $probe = 'import sys; raise SystemExit(0 if ' + $Condition + ' else 1)'
    try {
        & $Exe @Prefix -c $probe *> $null
    } catch {
        return $false
    }
    return ($LASTEXITCODE -eq 0)
}

$VersionCode = "import sys; print(sys.version_info[0], sys.version_info[1], sep='.')"
$Method = ''
$PyExe = ''
$PyPrefix = @()
# The first Python found that is too new for speech recognition: its version and path.
$NewVersion = ''
$NewPath = ''
if (Get-Command 'uv' -CommandType Application -ErrorAction SilentlyContinue) {
    $Method = 'uv'
} else {
    # Python's launchers can fetch a Python that is not installed, the new one by itself
    # and the older one when PYLAUNCHER_ALLOW_INSTALL is set. A search must not, the dry
    # run's least of all. Both variables get their earlier values back.
    $savedAutomatic = [Environment]::GetEnvironmentVariable('PYTHON_MANAGER_AUTOMATIC_INSTALL')
    $savedAllow = [Environment]::GetEnvironmentVariable('PYLAUNCHER_ALLOW_INSTALL')
    try {
        $env:PYTHON_MANAGER_AUTOMATIC_INSTALL = 'false'
        Restore-EnvVar 'PYLAUNCHER_ALLOW_INSTALL' $null
        # The first one that is new enough. The order is the same with and without
        # -WithAsr, so that adding speech recognition later finds the same Python.
        foreach ($candidate in @('py -3.13', 'py -3.12', 'py -3.14', 'py -3.11', 'py -3', 'python')) {
            $words = $candidate.Split(' ')
            $exe = $words[0]
            $prefix = @($words | Select-Object -Skip 1)
            if (-not (Get-Command $exe -CommandType Application -ErrorAction SilentlyContinue)) {
                continue
            }
            if (-not (Test-Python $exe $prefix 'sys.version_info >= (3, 11)')) {
                continue
            }
            if ($WithAsr -and -not (Test-Python $exe $prefix ('sys.version_info < (' + (Get-AsrTooNew).Replace('.', ', ') + ')'))) {
                if ($NewPath -eq '') {
                    $NewVersion = Get-PythonAnswer $exe $prefix $VersionCode
                    $NewPath = Get-PythonAnswer $exe $prefix 'import sys; print(sys.executable)'
                }
                continue
            }
            $Method = 'venv'
            $PyExe = $exe
            $PyPrefix = $prefix
            break
        }
    } finally {
        Restore-EnvVar 'PYTHON_MANAGER_AUTOMATIC_INSTALL' $savedAutomatic
        Restore-EnvVar 'PYLAUNCHER_ALLOW_INSTALL' $savedAllow
    }
}
if (($Method -eq '') -and ($NewPath -ne '')) {
    Fail ('install.ps1: speech recognition has no packages for Python ' + $NewVersion + ' on this computer yet, and ' + $NewPath + ' is the only Python found; install uv (https://docs.astral.sh/uv/getting-started/installation/), which brings a Python that fits, or install Python 3.13, then run this installer again') 3
}
if ($Method -eq '') {
    [Console]::Error.WriteLine('tutor-any-lecture needs uv or Python 3.11 or newer, and found neither on PATH.')
    [Console]::Error.WriteLine('Install uv with one of these commands:')
    [Console]::Error.WriteLine('  winget install astral-sh.uv')
    [Console]::Error.WriteLine('  pipx install uv')
    [Console]::Error.WriteLine('  brew install uv   (macOS)')
    [Console]::Error.WriteLine('or follow https://docs.astral.sh/uv/getting-started/installation/')
    [Console]::Error.WriteLine('Then run this installer again.')
    # The Microsoft Store alias is a 'python' that only opens the Store.
    $alias = Get-Command 'python' -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($alias) {
        $aliasPath = [string]$alias.Path
        if (($aliasPath -like '*\Microsoft\WindowsApps\*') -or ($aliasPath -like '*/Microsoft/WindowsApps/*')) {
            [Console]::Error.WriteLine("Note: the 'python' on PATH ($aliasPath) is the Microsoft Store alias, not Python; install Python 3.11 or newer with 'winget install Python.Python.3.12', or turn the alias off under Settings, Apps, Advanced app settings, App execution aliases.")
        }
    }
    Exit-Installer 3
}

# ---- the release tag -------------------------------------------------------
# A release tag that cannot be fetched ends the script here, in the dry run too,
# before any plan line. GitHub answers 401 for a missing repository, and Git
# Credential Manager would then open a sign-in window: the empty credential.helper
# drops every configured helper, and the two variables turn off git's terminal
# prompt and any Credential Manager prompt. They are set in this process, which is
# the caller's session under .\install.ps1, so each one's earlier value is put back
# (or the variable removed) as soon as git returns.
function Test-ReleaseTag {
    if ($SourceKind -ne 'tag') {
        return
    }
    $ErrorActionPreference = 'Continue'
    $savedPrompt = [Environment]::GetEnvironmentVariable('GIT_TERMINAL_PROMPT')
    $savedGcm = [Environment]::GetEnvironmentVariable('GCM_INTERACTIVE')
    $code = 1
    try {
        $env:GIT_TERMINAL_PROMPT = '0'
        $env:GCM_INTERACTIVE = 'never'
        & $GitExe -c 'credential.helper=' ls-remote --exit-code --tags $RepoUrl ('refs/tags/v' + $Version) *> $null
        $code = $LASTEXITCODE
    } finally {
        Restore-EnvVar 'GIT_TERMINAL_PROMPT' $savedPrompt
        Restore-EnvVar 'GCM_INTERACTIVE' $savedGcm
    }
    if ($code -ne 0) {
        Fail ('install.ps1: the release tag v' + $Version + ' could not be fetched from ' + $RepoUrl + ' (it is missing, or GitHub cannot be reached); check the network and run this installer again, or pass -From <a checkout or an unpacked download>.') 3
    }
}
Test-ReleaseTag

# ---- paths (joined from the environment, never resolved) -------------------
$AppData = $env:APPDATA
if ([string]::IsNullOrEmpty($AppData)) {
    $AppData = $HomeDir + '\AppData\Roaming'
}
$CfgDir = $AppData + '\tutor-any-lecture'
$CliPathFile = $CfgDir + '\cli-path'
$VenvPy = $Venv + '\Scripts\python.exe'
$VenvCli = $Venv + '\Scripts\tutor-any-lecture.exe'
$script:Cli = ''

# The tool's own environment may stand from an earlier install, on another Python or on
# one that is gone, and 'python -m venv' would keep that one. Then the environment is
# made anew with --clear, which empties $Venv and nothing else.
$VenvArgs = @('-m', 'venv')
if (($Method -eq 'venv') -and (Test-Path -LiteralPath $Venv -PathType Container)) {
    $venvVersion = Get-PythonAnswer $VenvPy @() $VersionCode
    if (($venvVersion -eq '') -or ($venvVersion -ne (Get-PythonAnswer $PyExe $PyPrefix $VersionCode))) {
        $VenvArgs += '--clear'
    }
}
$VenvArgs += $Venv

# ---- steps: each takes 'plan' (print a PLAN: line) or 'run' (do it) ---------
# The dry run, the confirmation prompt and the real run all go through these
# functions, so the printed plan and the real run cannot drift apart.

# The real run's first line when speech recognition stays; the plan says it below.
function Show-AsrNote {
    if ($AsrStays) {
        Say 'Speech recognition is installed already, and stays.'
    }
}

# Where a skill copy installs from when that is the default branch: the plan's
# first line, and the real run's next line.
function Show-SourceNote([string]$Mode) {
    if ($SourceKind -eq 'dev') {
        if ($Mode -eq 'plan') {
            Say ('PLAN: install from the default branch (VERSION ' + $Version + ' is a development version, which is never tagged)')
        } else {
            Say ('Installing from the default branch: VERSION ' + $Version + ' is a development version, which is never tagged.')
        }
    } elseif ($SourceKind -eq 'none') {
        if ($Mode -eq 'plan') {
            Say 'PLAN: install from the default branch (the skill folder has no release id in VERSION)'
        } else {
            Say 'Installing from the default branch: the skill folder has no release id in VERSION.'
        }
    }
}

# The two optional flags, as the plan's next lines.
function Show-Options {
    if ($AsrStays) {
        Say 'PLAN: -WithAsr on (speech recognition is installed already, and stays)'
    } elseif ($WithAsr) {
        Say 'PLAN: -WithAsr on (speech recognition is installed)'
    } else {
        Say 'PLAN: -WithAsr off (no speech recognition; add it for audio or video without captions)'
    }
    if ($CliOnly) {
        Say 'PLAN: -CliOnly on (the command only; no skill folder is copied)'
    } else {
        Say 'PLAN: -CliOnly off'
    }
}

# Steps 1 and 2: install the CLI with uv, or into a private venv. Both always
# rebuild, so a reinstall from an updated checkout never keeps the old build.
function Install-Cli([string]$Mode) {
    if ($Method -eq 'uv') {
        $uvArgs = @('tool', 'install', '--force', '--reinstall')
        $shown = 'uv tool install --force --reinstall'
        $range = Get-UvRange
        if ($range -ne '') {
            $uvArgs += @('--python', $range)
            $shown += ' --python "' + $range + '"'
        }
        if ($Mode -eq 'plan') {
            Say ('PLAN: ' + $shown + ' "' + $InstallSpec + '"')
            return
        }
        Invoke-Native "'$shown $InstallSpec'" 'uv' ($uvArgs + @($InstallSpec))
        $binDir = Get-UvFolder @('tool', 'dir', '--bin') -ShowErrors
        if ($LASTEXITCODE -ne 0) {
            Fail "install.ps1: 'uv tool dir --bin' failed (exit code $LASTEXITCODE)." 1
        }
        if ($binDir -eq '') {
            Fail "install.ps1: 'uv tool dir --bin' named no folder." 1
        }
        $script:Cli = $binDir + '\tutor-any-lecture.exe'
    } else {
        if ($Mode -eq 'plan') {
            Say ('PLAN: python ' + ($VenvArgs -join ' '))
            Say ('PLAN: ' + $VenvPy + ' -m pip install --upgrade --force-reinstall "' + $InstallSpec + '"')
            return
        }
        Invoke-Native "creating the venv at $Venv" $PyExe ($PyPrefix + $VenvArgs)
        Invoke-Native "'pip install --upgrade --force-reinstall $InstallSpec'" $VenvPy @('-m', 'pip', 'install', '--upgrade', '--force-reinstall', $InstallSpec)
        $script:Cli = $VenvCli
    }
}

# Step 4: record the CLI's full path in <config dir>\cli-path (UTF-8, no BOM, LF).
function Write-CliPath([string]$Mode) {
    if ($Mode -eq 'plan') {
        Say "PLAN: write $CliPathFile"
        return
    }
    if (-not (Test-Path -LiteralPath $script:Cli -PathType Leaf)) {
        Fail "install.ps1: the command was not found at $($script:Cli) after the install." 1
    }
    try {
        [void][System.IO.Directory]::CreateDirectory($CfgDir)
        [System.IO.File]::WriteAllText($CliPathFile, $script:Cli + "`n", (New-Object System.Text.UTF8Encoding($false)))
    } catch {
        Fail "install.ps1: could not write $CliPathFile." 1
    }
    Say "Recorded $($script:Cli) in $CliPathFile"
}

# The physical path of a folder: a symlink or junction is followed one level.
function Get-PhysicalPath([string]$Path) {
    $item = Get-Item -LiteralPath $Path -Force
    $resolved = $item.FullName
    if ($item.LinkType -and $item.Target) {
        $linkTarget = [string](@($item.Target)[0])
        if (-not [System.IO.Path]::IsPathRooted($linkTarget)) {
            $linkTarget = Join-Path (Split-Path -Parent $item.FullName) $linkTarget
        }
        $resolved = [System.IO.Path]::GetFullPath($linkTarget)
    }
    return $resolved.TrimEnd('\', '/')
}

# The folder a skill is copied from: this skill folder, or the companion of that
# name beside it. Empty when no companion is there whose SKILL.md names
# tutor-any-lecture: another author's skill of that name is not ours to copy.
function Get-SkillSource([string]$Skill) {
    if ($Skill -eq 'tutor-any-lecture') {
        return $SkillSrc
    }
    $folder = Join-Path (Split-Path -Parent $SkillSrc) $Skill
    $skillFile = Join-Path $folder 'SKILL.md'
    try {
        if ((Test-Path -LiteralPath $skillFile -PathType Leaf) -and
            [System.IO.File]::ReadAllText($skillFile).Contains('tutor-any-lecture')) {
            return $folder
        }
    } catch { }
    return ''
}

# True when the target exists and is the source folder, links followed on both
# sides (letter case ignored).
function Test-SameFolder([string]$Target, [string]$Source) {
    if (-not (Test-Path -LiteralPath $Target -PathType Container)) {
        return $false
    }
    try {
        return ((Get-PhysicalPath $Target) -ieq (Get-PhysicalPath $Source))
    } catch {
        return $false
    }
}

# True when nothing stands at the target, when it is an empty folder, or when it is a
# folder (or a link to one) whose SKILL.md names tutor-any-lecture. Anything else, a
# folder that cannot be read included, belongs to somebody else.
function Test-MayReplace([string]$Target) {
    try {
        $old = Get-Item -LiteralPath $Target -Force -ErrorAction Stop
    } catch [System.Management.Automation.ItemNotFoundException] {
        return $true
    } catch {
        return $false
    }
    if (-not $old.PSIsContainer) {
        return $false
    }
    try {
        $skillFile = Join-Path $old.FullName 'SKILL.md'
        if (Test-Path -LiteralPath $skillFile -PathType Leaf) {
            return [System.IO.File]::ReadAllText($skillFile).Contains('tutor-any-lecture')
        }
        if ($old.LinkType) {
            return $false
        }
        return (@(Get-ChildItem -LiteralPath $old.FullName -Force -ErrorAction Stop).Count -eq 0)
    } catch {
        return $false
    }
}

# Copy one skill to <skills folder>\<its name>.
function Copy-Skill([string]$Mode, [string]$Skill, [string]$Source, [string]$SkillsDir) {
    $target = $SkillsDir + '\' + $Skill
    if (Test-SameFolder $target $Source) {
        if ($Mode -eq 'plan') {
            Say "PLAN: skip $target (same folder as the skill source)"
        } else {
            Say "skip $target (same folder as the skill source)"
        }
        return
    }
    if (-not (Test-MayReplace $target)) {
        if ($Mode -eq 'plan') {
            Say "PLAN: skip $Skill (another skill stands at $target)"
        } else {
            Say "skip $Skill (another skill stands at $target; rename or remove it, then run this again)"
        }
        return
    }
    if ($Mode -eq 'plan') {
        Say "PLAN: copy $Source to $target"
        return
    }
    try {
        [void][System.IO.Directory]::CreateDirectory($SkillsDir)
        # Only a path named exactly <agent home>\skills\<one of the three names> is
        # removed, and only when Test-MayReplace said that it is ours or empty. A
        # symlink or junction is removed as a link (a file symlink as a file); what
        # it points to is left alone.
        $old = Get-Item -LiteralPath $target -Force -ErrorAction SilentlyContinue
        if ($old) {
            if ($old.LinkType -and $old.PSIsContainer) {
                [System.IO.Directory]::Delete($target)
            } elseif ($old.LinkType) {
                [System.IO.File]::Delete($target)
            } elseif ($old.PSIsContainer) {
                Remove-Item -LiteralPath $target -Recurse -Force
            } else {
                Remove-Item -LiteralPath $target -Force
            }
        }
        Copy-Item -LiteralPath $Source -Destination $target -Recurse -Force
    } catch {
        Fail "install.ps1: could not copy the skill to $target." 1
    }
    Say "Copied $Skill to $target"
}

# Step 5: copy the three skills to each agent (nothing with -CliOnly).
function Copy-Skills([string]$Mode) {
    if ($CliOnly) {
        return
    }
    if ($AgentNames.Count -eq 0) {
        if ($Mode -eq 'plan') {
            Say 'PLAN: skip copying skills (no agent folder found; use -Agents claude,codex,agents)'
        } else {
            Say 'Note: no agent folder found (.claude, .codex, .agents in your user folder), so no skill was copied; use -Agents claude,codex,agents to choose.'
        }
        return
    }
    foreach ($skill in @('tutor-any-lecture', 'handwritten-notes-pdf', 'excalidraw-concept-map')) {
        $source = Get-SkillSource $skill
        if ($source -eq '') {
            if ($Mode -eq 'plan') {
                Say "PLAN: skip $skill (no copy from this project beside the skill folder)"
            } else {
                Say "skip $skill (no copy from this project beside the skill folder)"
            }
            continue
        }
        foreach ($agent in $AgentNames) {
            Copy-Skill $Mode $skill $source ($HomeDir + '\.' + $agent + '\skills')
        }
    }
}

# Step 6: doctor, asked about this skill folder (planned here; run by its full
# path below).
function Show-Doctor {
    Say ('PLAN: run tutor-any-lecture doctor --json --skill "' + $SkillSrc + '"')
}

# The line that runs a CLI's selftest, for pasting into PowerShell: the call
# operator and the path in single quotes, each single quote doubled (the curly
# ones too, which PowerShell also reads as single quotes).
function Get-SelftestCommand([string]$CliPath) {
    $quoted = $CliPath
    foreach ($q in @([string][char]0x27, [string][char]0x2018, [string][char]0x2019, [string][char]0x201A, [string][char]0x201B)) {
        $quoted = $quoted.Replace($q, $q + $q)
    }
    return "& '" + $quoted + "' selftest"
}

# Step 8: the last line, so the command can be reached even when it is not on PATH.
# The dry run asks uv for its tool folder at the most, so the plan names uv's bin folder
# in words.
function Show-SelftestCommand([string]$Mode) {
    if ($Mode -eq 'plan') {
        if ($Method -eq 'uv') {
            $planned = '<uv tool bin folder>\tutor-any-lecture.exe'
        } else {
            $planned = $VenvCli
        }
        Say ('PLAN: print the selftest command: ' + (Get-SelftestCommand $planned))
    } else {
        Say (Get-SelftestCommand $script:Cli)
    }
}

function Show-Plan {
    Show-SourceNote 'plan'
    Show-Options
    Install-Cli 'plan'
    Write-CliPath 'plan'
    Copy-Skills 'plan'
    Show-Doctor
    Show-SelftestCommand 'plan'
}

# ---- dry run ---------------------------------------------------------------
if ($DryRun) {
    Show-Plan
    Exit-Installer 0
}

# ---- confirmation (only with a terminal and without -Yes) ------------------
if ((-not $Yes) -and (-not [Console]::IsInputRedirected)) {
    Show-Plan
    [Console]::Out.Write('Proceed? [y/N] ')
    $answer = [Console]::In.ReadLine()
    if ($null -eq $answer) {
        $answer = ''
    }
    $answer = $answer.Trim().ToLowerInvariant()
    if (($answer -ne 'y') -and ($answer -ne 'yes')) {
        Say 'Nothing was changed.'
        Exit-Installer 1
    }
}

# ---- real run --------------------------------------------------------------
Show-AsrNote
Show-SourceNote 'run'
Install-Cli 'run'
Write-CliPath 'run'
Copy-Skills 'run'
# Steps 6 and 7: run doctor by its full path; its JSON line is the second-to-last
# stdout line, and its exit code (0 ready, 3 not ready) is ours. A command older
# than --skill (installed with -From) exits 2 on it, so doctor runs once more
# without it.
$ErrorActionPreference = 'Continue'
& $script:Cli doctor --json --skill $SkillSrc
$code = $LASTEXITCODE
if ($code -eq 2) {
    & $script:Cli doctor --json
    $code = $LASTEXITCODE
}
# Step 8: the selftest command, whatever doctor said.
Show-SelftestCommand 'run'
Exit-Installer $code
