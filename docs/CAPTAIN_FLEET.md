# Captain Fleet runner

NovelClaw now includes a small, auditable PowerShell entry point for dispatching
bounded Codex work. It follows the useful parts of fleet-style orchestration
without requiring a daemon or a shared account. Every run writes a plan and
logs under `runs/captain/<run-id>/`.

## Plan a task without starting Codex

```powershell
.\scripts\captain-fleet.ps1 `
  -Task "Refresh the workspace empty states and add regression tests" `
  -Level standard `
  -DryRun
```

The console shows the captain plan, selected level, reasoning budget, and model
hint. The generated `plan.json` is useful as a hand-off artifact for a review
or CI job.

## Levels

| Level | Use it for | Reasoning | Steps | Budget |
| --- | --- | ---: | ---: | ---: |
| `fast` | Small explicit edits, copy, or a single test fix | low | 3 | 5 min |
| `standard` | A normal feature with verification | medium | 8 | 15 min |
| `deep` | Cross-module changes and investigation | high | 16 | 30 min |
| `expert` | High-risk coordination and final verification | high | 24 | 40 min |
| `review` | Alias for `expert` when running audits | high | 24 | 40 min |

`-Fast` is a shortcut for `-Level fast`. The selected level is written to the
plan and is never silently changed by the runner.

## Run local Codex

```powershell
.\scripts\captain-fleet.ps1 `
  -Task "Inspect the latest changes, implement the smallest safe fix, and run tests" `
  -Level deep `
  -RunCodex
```

Use `-CodexExecutable` when the CLI is not on `PATH` and `-WorkingDirectory`
when the task should run in another checkout. `-RunCodex` is intentionally
explicit so a copied task cannot start a worker by accident. The child process
is hidden, has a time budget for its level, and is stopped in a `finally` block
when it completes or times out. `-KeepShell` keeps an interactive shell open
for debugging.

## One-click shell

`START_CAPTAIN.bat` starts the runner and closes its short-lived PowerShell
window after a successful plan. It pauses only on a failure so the error stays
visible. Pass the task after the batch file name:

```powershell
.\START_CAPTAIN.bat "Review the memory panel for accessibility regressions"
```

## Safe local service shutdown

`start-all-local.ps1` records the PID, executable path, port, and ownership of
each service in `state_snapshots/local-services.json`. `stop-all-local.ps1`
stops only processes that this ledger owns and whose executable path still
matches. A service that was already running is marked as reused and is left
alone. If no ledger exists, the safe default reports untracked listeners and
does not kill them. Use `-ForceUnknown` only after inspecting those listeners.

Both `START_LOCAL.bat` and `STOP_LOCAL.bat` now exit automatically on success,
so their helper PowerShell windows do not remain open.

## Inspect a run

```powershell
Get-Content .\runs\captain\<run-id>\plan.json
Get-Content .\runs\captain\<run-id>\codex.stdout.log
Get-Content .\runs\captain\<run-id>\codex.stderr.log
```

The `runs/` directory is runtime output and should not be committed. A plan can
be attached to a pull request or review note when you need a compact audit
trail of who selected the level and why.
