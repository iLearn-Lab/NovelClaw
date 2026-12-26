param(
  # Only tracked NovelClaw processes are stopped by default. Use this switch
  # after inspecting an untracked listener yourself.
  [switch]$ForceUnknown
)

$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$runtimeStatePath = Join-Path $root "state_snapshots\local-services.json"

if (Test-Path $runtimeStatePath) {
  $records = @(Get-Content $runtimeStatePath -Raw -Encoding UTF8 | ConvertFrom-Json)
  foreach ($record in $records) {
    if (-not $record.Owned) {
      Write-Host "[skip] $($record.Name) pid=$($record.ProcessId) was reused, not owned by NovelClaw"
      continue
    }
    $proc = Get-Process -Id ([int]$record.ProcessId) -ErrorAction SilentlyContinue
    if (-not $proc) {
      Write-Host "[skip] $($record.Name) pid=$($record.ProcessId) already exited"
      continue
    }
    $pathMatches = $true
    if ($record.ProcessPath) {
      try { $pathMatches = ((Resolve-Path $proc.Path).Path -eq (Resolve-Path $record.ProcessPath).Path) } catch { $pathMatches = $false }
    }
    if (-not $pathMatches) {
      Write-Host "[safe-stop] $($record.Name) pid=$($record.ProcessId) path changed, leaving it running"
      continue
    }
    try {
      Stop-Process -Id $proc.Id -Force -ErrorAction Stop
      Write-Host "[stopped] $($record.Name) port=$($record.Port) pid=$($proc.Id)"
    } catch {
      Write-Host "[warn] failed to stop $($record.Name) pid=$($proc.Id): $($_.Exception.Message)"
    }
  }
  Remove-Item -LiteralPath $runtimeStatePath -Force -ErrorAction SilentlyContinue
  exit 0
}

# There is no ownership ledger, so the safe default leaves existing listeners
# alone. This avoids terminating a user's unrelated process on a shared host.
$ports = 8010, 8011, 8012
foreach ($port in $ports) {
  $listeners = @(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
  if (-not $listeners) {
    Write-Host "[skip] no listener on :$port"
    continue
  }
  if (-not $ForceUnknown.IsPresent) {
    foreach ($listener in $listeners) {
      Write-Host "[safe-stop] listener pid=$($listener.OwningProcess) on :$port is untracked. Nothing was stopped. Re-run with -ForceUnknown only after inspection."
    }
    continue
  }
  foreach ($listener in $listeners) {
    try {
      $proc = Get-Process -Id $listener.OwningProcess -ErrorAction SilentlyContinue
      Stop-Process -Id $listener.OwningProcess -Force -ErrorAction Stop
      Write-Host "[stopped-unknown] :$port pid=$($listener.OwningProcess) $($proc.ProcessName)"
    } catch {
      Write-Host "[warn] failed to stop :$port pid=$($listener.OwningProcess)"
    }
  }
}
