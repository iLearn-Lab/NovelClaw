from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "apps" / "novelclaw"
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))

from workflow.codex_fleet import (  # noqa: E402
    AgentProfile,
    AuditLedger,
    CodexFleet,
    CodexFleetRouter,
    FleetTaskQueue,
    FleetPlan,
    TaskAssignment,
    TaskKind,
    TaskLevel,
    TaskRequest,
)


def test_router_uses_fast_lane_and_task_kind_defaults():
    router = CodexFleetRouter()
    fast = router.route(TaskRequest(title="Outline a scene", kind="draft", fast=True))
    assert fast.profile.level is TaskLevel.FAST
    assert fast.profile.slug == "codex-fast"

    review = router.route(TaskRequest(title="Review continuity", kind="review", complexity=40))
    assert review.profile.level is TaskLevel.EXPERT
    assert "quality" in review.profile.capabilities

    deep = router.route(TaskRequest(title="Trace a research thread", kind="research", complexity=20))
    assert deep.profile.level is TaskLevel.DEEP


def test_explicit_level_and_aliases_are_normalized():
    router = CodexFleetRouter()
    assignment = router.route(TaskRequest(title="Refactor worker", kind="coding", level="thorough"))
    assert assignment.profile.level is TaskLevel.DEEP
    assert assignment.task.kind is TaskKind.GENERAL
    assert assignment.task.task_id.startswith("task-")


def test_priority_queue_claims_high_priority_first():
    router = CodexFleetRouter()
    low = router.route(TaskRequest(title="Low", priority=10))
    high = router.route(TaskRequest(title="High", priority=90))
    queue = FleetTaskQueue([low, high])
    assert len(queue) == 2
    assert queue.claim().task.title == "High"
    queue.mark_completed(high.task_id)
    assert queue.state(high.task_id) == "completed"
    assert queue.claim().task.title == "Low"
    queue.mark_failed(low.task_id)
    assert len(queue) == 0
    assert {item["state"] for item in queue.snapshot()} == {"completed", "failed"}


def test_plan_and_dispatch_emit_auditable_events(tmp_path):
    ledger = AuditLedger(tmp_path / "fleet.jsonl")
    fleet = CodexFleet(ledger=ledger, max_workers=2)
    plan = fleet.plan(
        "Refresh the writing workspace",
        [
            TaskRequest(title="Update copy", kind="design", priority=50),
            {"title": "Run tests", "kind": "test", "fast": True, "priority": 90},
        ],
        commander="captain",
    )
    assert [item.task.title for item in plan.assignments] == ["Run tests", "Update copy"]
    assert plan.assignments[0].profile.level is TaskLevel.FAST

    result = fleet.dispatch(plan, lambda assignment: {"ok": True, "task": assignment.task_id})
    assert result["status"] == "completed"
    assert set(result["results"]) == {item.task_id for item in plan.assignments}
    kinds = [event["event_type"] for event in result["events"]]
    assert kinds[0] == "plan_created"
    assert "dispatch_started" in kinds and "dispatch_finished" in kinds
    lines = (tmp_path / "fleet.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == len(result["events"])
    assert json.loads(lines[-1])["event_type"] == "dispatch_finished"


def test_dispatch_reports_partial_failure_without_losing_successes():
    fleet = CodexFleet(max_workers=1)
    plan = fleet.plan("mixed", [TaskRequest(title="good"), TaskRequest(title="bad")])

    def worker(assignment: TaskAssignment):
        if assignment.task.title == "bad":
            raise RuntimeError("boom")
        return "ok"

    result = fleet.dispatch(plan, worker)
    assert result["status"] == "partial"
    assert len(result["results"]) == 1
    assert len(result["errors"]) == 1
    assert "RuntimeError" in next(iter(result["errors"].values()))


def test_empty_plan_is_rejected():
    with pytest.raises(ValueError, match="at least one"):
        CodexFleet().plan("nothing", [])


def test_task_request_normalizes_string_booleans_and_capabilities():
    request = TaskRequest(
        title="  Normalize  ",
        fast="false",
        required_capabilities=(" Writing ", "writing", "QUALITY"),
    )
    normalized = request.to_dict()
    assert normalized["fast"] is False
    assert normalized["required_capabilities"] == ["quality", "writing"]


def test_ledger_restores_valid_events_and_skips_corrupt_lines(tmp_path):
    path = tmp_path / "fleet.jsonl"
    ledger = AuditLedger(path)
    recorded = ledger.record("plan_created", "plan-1", payload={"user_id": 7})
    path.write_text(
        path.read_text(encoding="utf-8") + "not-json\n" + '{"event_type":"broken"}\n',
        encoding="utf-8",
    )
    restored = AuditLedger(path)
    assert [event.event_id for event in restored.events()] == [recorded.event_id]
    assert restored.events()[0].payload["user_id"] == 7


def test_plan_rejects_duplicate_task_ids_and_dispatch_rejects_empty_plan():
    fleet = CodexFleet()
    duplicate = [TaskRequest(title="one", task_id="same"), TaskRequest(title="two", task_id="same")]
    with pytest.raises(ValueError, match="unique"):
        fleet.plan("duplicate", duplicate)
    empty = FleetPlan(
        plan_id="plan-empty",
        objective="empty",
        commander="captain",
        assignments=[],
        created_at="now",
    )
    with pytest.raises(ValueError, match="at least one"):
        fleet.dispatch(empty)
