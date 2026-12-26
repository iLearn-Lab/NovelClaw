"""Smoke-test the Windows Captain Fleet entry point when PowerShell exists."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "captain-fleet.ps1"


def _powershell() -> str | None:
    return shutil.which("powershell") or shutil.which("pwsh")


def test_captain_fleet_fast_dry_run():
    shell = _powershell()
    if not shell:
        pytest.skip("PowerShell is not installed on this runner")

    run_root = ROOT / "runs" / "captain"
    before = {path.name for path in run_root.glob("captain_*")} if run_root.exists() else set()
    result = subprocess.run(
        [
            shell,
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(SCRIPT),
            "-Task",
            "test captain plan",
            "-Fast",
            "-DryRun",
        ],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert "level=fast" in result.stdout
    after = {path.name for path in run_root.glob("captain_*")} if run_root.exists() else set()
    created = after - before
    assert created, result.stdout
    for name in created:
        shutil.rmtree(run_root / name, ignore_errors=True)
