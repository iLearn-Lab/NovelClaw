import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "apps" / "novelclaw"
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))

from workflow.fleet_views import filter_and_paginate_plans, plan_detail, summarize_plan_events  # noqa: E402


def _events():
    return [
        {
            "event_type": "plan_created",
            "timestamp": "2026-01-02T10:00:00+00:00",
            "plan_id": "plan-old",
            "payload": {"objective": "Old plan", "task_count": 1, "metadata": {"user_id": 7}},
        },
        {
            "event_type": "plan_created",
            "timestamp": "2026-01-03T10:00:00+00:00",
            "plan_id": "plan-new",
            "payload": {"objective": "Review continuity", "task_count": 2, "fast": True, "metadata": {"user_id": 7}},
        },
        {
            "event_type": "task_assigned",
            "timestamp": "2026-01-03T10:00:01+00:00",
            "plan_id": "plan-new",
            "task_id": "task-1",
            "payload": {"profile": "codex-fast"},
        },
        {
            "event_type": "dispatch_finished",
            "timestamp": "2026-01-03T10:01:00+00:00",
            "plan_id": "plan-new",
            "payload": {"status": "partial", "completed": 1, "failed": 1},
        },
    ]


def test_summarize_plan_events_projects_dispatch_status():
    rows = summarize_plan_events(_events())
    assert [row["plan_id"] for row in rows] == ["plan-new", "plan-old"]
    assert rows[0]["status"] == "partial"
    assert rows[0]["completed"] == 1
    assert rows[0]["failed"] == 1
    assert rows[0]["fast"] is True


def test_filter_and_paginate_plans_is_bounded_and_searchable():
    rows = summarize_plan_events(_events())
    page = filter_and_paginate_plans(rows, query="continuity", limit=1)
    assert page["total"] == 1
    assert page["items"][0]["plan_id"] == "plan-new"
    assert page["has_more"] is False


def test_plan_detail_keeps_ordered_events():
    detail = plan_detail(_events(), "plan-new")
    assert detail is not None
    assert detail["status"] == "partial"
    assert [item["event_type"] for item in detail["events"]] == ["plan_created", "task_assigned", "dispatch_finished"]
    assert plan_detail(_events(), "missing") is None
