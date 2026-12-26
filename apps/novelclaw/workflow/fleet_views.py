"""Read-only projections for the Captain Fleet audit ledger.

The fleet ledger is append-only and intentionally stores events rather than a
mutable plan table.  These helpers build stable plan summaries for the API and
the web console without changing the ledger or coupling the UI to the planner.
"""

from __future__ import annotations

from collections import OrderedDict
from typing import Any, Iterable, Mapping


def _payload(event: Mapping[str, Any]) -> Mapping[str, Any]:
    value = event.get("payload")
    return value if isinstance(value, Mapping) else {}


def _plan_groups(events: Iterable[Mapping[str, Any]]) -> "OrderedDict[str, list[Mapping[str, Any]]]":
    groups: "OrderedDict[str, list[Mapping[str, Any]]]" = OrderedDict()
    for event in events:
        plan_id = str(event.get("plan_id") or "").strip()
        if not plan_id:
            continue
        groups.setdefault(plan_id, []).append(event)
    return groups


def summarize_plan_events(events: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Project ledger events into one summary per plan.

    The result is sorted newest-first and remains useful when a plan has only
    been created and assigned.  Dispatch events enrich the same summary when
    an external worker later executes the plan.
    """

    summaries: list[dict[str, Any]] = []
    for plan_id, plan_events in _plan_groups(events).items():
        created = next((item for item in plan_events if item.get("event_type") == "plan_created"), plan_events[0])
        created_payload = _payload(created)
        task_ids = [str(item.get("task_id") or "") for item in plan_events if item.get("task_id")]
        profiles = [str(_payload(item).get("profile") or "") for item in plan_events if item.get("event_type") == "task_assigned"]
        dispatch = next((item for item in reversed(plan_events) if item.get("event_type") == "dispatch_finished"), None)
        failed = any(item.get("event_type") == "task_failed" for item in plan_events)
        if dispatch:
            dispatch_payload = _payload(dispatch)
            status = str(dispatch_payload.get("status") or "completed").strip().lower()
            completed = _safe_int(dispatch_payload.get("completed"), 0)
            failed_count = _safe_int(dispatch_payload.get("failed"), 0)
        elif failed:
            status = "failed"
            completed = 0
            failed_count = sum(item.get("event_type") == "task_failed" for item in plan_events)
        else:
            status = "planned"
            completed = 0
            failed_count = 0
        task_count = _safe_int(created_payload.get("task_count"), len(set(task_ids)))
        summaries.append(
            {
                "plan_id": plan_id,
                "objective": str(created_payload.get("objective") or "Captain mission"),
                "commander": str(created_payload.get("commander") or "captain"),
                "created_at": str(created.get("timestamp") or ""),
                "updated_at": str(plan_events[-1].get("timestamp") or created.get("timestamp") or ""),
                "status": status,
                "fast": bool(created_payload.get("fast", False)),
                "task_count": task_count,
                "completed": completed,
                "failed": failed_count,
                "profiles": sorted({profile for profile in profiles if profile}),
                "event_count": len(plan_events),
            }
        )
    summaries.sort(key=lambda item: (item.get("created_at") or "", item.get("plan_id") or ""), reverse=True)
    return summaries


def filter_and_paginate_plans(
    summaries: Iterable[Mapping[str, Any]],
    *,
    query: str = "",
    status: str = "",
    limit: int = 20,
    offset: int = 0,
) -> dict[str, Any]:
    """Filter plan summaries and return a bounded pagination envelope."""

    clean_query = str(query or "").strip().lower()
    clean_status = str(status or "").strip().lower()
    filtered = []
    for item in summaries:
        row = dict(item)
        haystack = " ".join((str(row.get("plan_id") or ""), str(row.get("objective") or ""))).lower()
        if clean_query and clean_query not in haystack:
            continue
        if clean_status and clean_status not in {"all", str(row.get("status") or "").lower()}:
            continue
        filtered.append(row)
    safe_limit = max(1, min(100, _safe_int(limit, 20)))
    safe_offset = max(0, _safe_int(offset, 0))
    total = len(filtered)
    items = filtered[safe_offset : safe_offset + safe_limit]
    return {
        "items": items,
        "total": total,
        "limit": safe_limit,
        "offset": safe_offset,
        "has_more": safe_offset + len(items) < total,
        "next_offset": safe_offset + safe_limit if safe_offset + len(items) < total else None,
    }


def plan_detail(events: Iterable[Mapping[str, Any]], plan_id: str) -> dict[str, Any] | None:
    """Return one plan summary with its ordered events, if it exists."""

    clean_id = str(plan_id or "").strip()
    if not clean_id:
        return None
    matching = [event for event in events if str(event.get("plan_id") or "").strip() == clean_id]
    if not matching:
        return None
    summary = summarize_plan_events(matching)
    if not summary:
        return None
    detail = summary[0]
    detail["events"] = [dict(event) for event in matching]
    return detail


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


__all__ = ["filter_and_paginate_plans", "plan_detail", "summarize_plan_events"]
