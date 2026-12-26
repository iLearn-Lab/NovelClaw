[CmdletBinding()]
param(
  [Parameter(Mandatory = $true)]
  [Alias("Goal")]
  [string]$Task,

  [ValidateSet("fast", "standard", "deep", "expert", "review")]
  [string]$Level = "standard",

  [switch]$Fast,
  [switch]$DryRun,
  [switch]$RunCodex,
  [switch]$KeepShell,
  [string]$CodexExecutable = "codex",
  [string]$WorkingDirectory = ""
)

$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
if (-not $WorkingDirectory) {
  $WorkingDirectory = $root
}
$WorkingDirectory = (Resolve-Path $WorkingDirectory).Path

# Keep routing policy in one place so the UI and a local operator can use the
# same vocabulary. These names are hints for Codex-compatible runners. The
# runner never silently changes the requested level.
$profiles = @{
  fast = [ordered]@{
    Label = "Fast"
    Model = "codex-mini"
    Reasoning = "low"
    MaxSteps = 3
    TimeoutSeconds = 300
    Description = "Fast execution for small, explicit changes"
  }
  standard = [ordered]@{
    Label = "Standard"
    Model = "codex"
    Reasoning = "medium"
    MaxSteps = 8
    TimeoutSeconds = 900
    Description = "Balanced implementation and verification for normal tasks"
  }
  deep = [ordered]@{
    Label = "Deep"
    Model = "codex"
    Reasoning = "high"
    MaxSteps = 16
    TimeoutSeconds = 1800
    Description = "Deep analysis and multi-round implementation across modules"
  }
  expert = [ordered]@{
    Label = "Expert"
    Model = "codex-expert"
    Reasoning = "high"
    MaxSteps = 24
    TimeoutSeconds = 2400
    Description = "Highest-depth coordination, adversarial review, and final verification"
  }
  review = [ordered]@{
    Label = "Review"
    Model = "codex"
    Reasoning = "high"
    MaxSteps = 6
    TimeoutSeconds = 900
    Description = "Review, tests, and risk checks without default business edits"
  }
}

if ($Fast.IsPresent) {
  $Level = "fast"
}
if ($Level -eq "review") {
  # Keep the review spelling for operators while using the expert budget.
  $Level = "expert"
}
$profile = $profiles[$Level]
$runId = "captain_{0}" -f (Get-Date).ToUniversalTime().ToString("yyyyMMdd_HHmmss_fff")
$runRoot = Join-Path $root "runs\captain\$runId"
New-Item -ItemType Directory -Force -Path $runRoot | Out-Null
$planPath = Join-Path $runRoot "plan.json"
$stdoutPath = Join-Path $runRoot "codex.stdout.log"
$stderrPath = Join-Path $runRoot "codex.stderr.log"

$plan = [ordered]@{
  run_id = $runId
  role = "captain"
  task = $Task
  level = $Level
  mode = if ($Level -eq "fast") { "fast" } else { "managed" }
  model_hint = $profile.Model
  reasoning = $profile.Reasoning
  max_steps = $profile.MaxSteps
  timeout_seconds = $profile.TimeoutSeconds
  working_directory = $WorkingDirectory
  created_at_utc = (Get-Date).ToUniversalTime().ToString("o")
  status = if ($DryRun.IsPresent) { "planned" } else { "queued" }
}
$plan | ConvertTo-Json -Depth 6 | Set-Content -Path $planPath -Encoding UTF8

function Write-CaptainLine {
  param(
    [string]$Text,
    [ConsoleColor]$Color = [ConsoleColor]::Gray
  )
  Write-Host $Text -ForegroundColor $Color
}

Write-CaptainLine "" ([ConsoleColor]::DarkGray)
Write-CaptainLine "╔══════════════════════════════════════════════════════════════╗" ([ConsoleColor]::Cyan)
Write-CaptainLine "║  NOVELCLAW CAPTAIN · CODEX FLEET                            ║" ([ConsoleColor]::Cyan)
Write-CaptainLine "╚══════════════════════════════════════════════════════════════╝" ([ConsoleColor]::Cyan)
Write-CaptainLine ("[plan] level={0}  model={1}  reasoning={2}  max_steps={3}" -f $Level, $profile.Model, $profile.Reasoning, $profile.MaxSteps) ([ConsoleColor]::Yellow)
Write-CaptainLine ("[plan] {0}" -f $profile.Description) ([ConsoleColor]::DarkYellow)
Write-CaptainLine ("[task] {0}" -f $Task) ([ConsoleColor]::White)
Write-CaptainLine ("[run ] {0}" -f $runId) ([ConsoleColor]::DarkGray)

if ($DryRun.IsPresent) {
  Write-CaptainLine "[dry-run] Plan only. No Codex child process will be started." ([ConsoleColor]::Green)
  Write-CaptainLine ("[saved] {0}" -f $planPath) ([ConsoleColor]::DarkGray)
  if (-not $KeepShell.IsPresent) {
    # This script is normally started in a short-lived PowerShell window. The
    # explicit exit lets START_CAPTAIN.bat close that window after the plan.
    exit 0
  }
  return
}

if (-not $RunCodex.IsPresent) {
  Write-CaptainLine "[queued] Captain plan recorded. Use -RunCodex to start local Codex." ([ConsoleColor]::Green)
  Write-CaptainLine ("[saved] {0}" -f $planPath) ([ConsoleColor]::DarkGray)
  if (-not $KeepShell.IsPresent) {
    exit 0
  }
  return
}

$codex = Get-Command $CodexExecutable -ErrorAction SilentlyContinue
if (-not $codex) {
  $plan.status = "blocked"
  $plan.blocked_reason = "Codex executable was not found in PATH"
  $plan | ConvertTo-Json -Depth 6 | Set-Content -Path $planPath -Encoding UTF8
  throw "Codex executable '$CodexExecutable' was not found. Install Codex or pass -CodexExecutable with an absolute path."
}

$plan.status = "running"
$plan.started_at_utc = (Get-Date).ToUniversalTime().ToString("o")
$plan | ConvertTo-Json -Depth 6 | Set-Content -Path $planPath -Encoding UTF8

# Keep the prompt as one argument. Start-Process owns exactly one child and the
# finally block below closes it, so a failed run cannot leave a hidden shell.
$codexArguments = @(
  "exec",
  "--json",
  "--color", "never",
  "--model", $profile.Model,
  "--full-auto",
  $Task
)
$child = $null
$exitCode = 1
try {
  Write-CaptainLine ("[launch] {0} {1}" -f $codex.Source, ($codexArguments -join " ")) ([ConsoleColor]::DarkCyan)
  $child = Start-Process `
    -FilePath $codex.Source `
    -WorkingDirectory $WorkingDirectory `
    -ArgumentList $codexArguments `
    -RedirectStandardOutput $stdoutPath `
    -RedirectStandardError $stderrPath `
    -WindowStyle Hidden `
    -PassThru
  $plan.child_pid = $child.Id
  $plan | ConvertTo-Json -Depth 6 | Set-Content -Path $planPath -Encoding UTF8
  if (-not $child.WaitForExit($profile.TimeoutSeconds * 1000)) {
    $plan.status = "timeout"
    Write-CaptainLine "[timeout] Codex exceeded this level budget. Closing child process." ([ConsoleColor]::Red)
    Stop-Process -Id $child.Id -Force -ErrorAction SilentlyContinue
    $exitCode = 124
  } else {
    $exitCode = $child.ExitCode
    $plan.status = if ($exitCode -eq 0) { "completed" } else { "failed" }
  }
} finally {
  if ($child -and -not $child.HasExited) {
    Stop-Process -Id $child.Id -Force -ErrorAction SilentlyContinue
  }
  $plan.finished_at_utc = (Get-Date).ToUniversalTime().ToString("o")
  $plan.exit_code = $exitCode
  $plan | ConvertTo-Json -Depth 6 | Set-Content -Path $planPath -Encoding UTF8
}

if ($exitCode -eq 0) {
  Write-CaptainLine ("[done] Codex 已完成。日志：{0}" -f $stdoutPath) ([ConsoleColor]::Green)
} else {
  Write-CaptainLine ("[failed] Codex exit={0}。错误日志：{1}" -f $exitCode, $stderrPath) ([ConsoleColor]::Red)
}

if (-not $KeepShell.IsPresent) {
  exit $exitCode
}
exit $exitCode
