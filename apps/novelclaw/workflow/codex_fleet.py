from __future__ import annotations

"""Captain-led Codex fleet routing for NovelClaw.

The web portal and the writing executor can use this module as a small,
provider-agnostic control plane.  It deliberately does not invoke a model or
spawn a process by itself.  Callers provide a worker function, while the fleet
keeps task routing, queue state and an auditable event ledger in one place.

The design follows a few useful fleet principles:

* bounded tasks with an explicit level and capability contract
* a commander that creates a plan before workers run
* profile routing that can be configured by environment variables
* a durable, append-only event stream for inspection and recovery
* a fast lane that chooses a lower-cost profile without changing task data
"""

import json
import os
import threading
import uuid
import heapq
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence


class TaskLevel(str, Enum):
    """Execution depth used to select a Codex profile."""

    FAST = "fast"
    STANDARD = "standard"
    DEEP = "deep"
    EXPERT = "expert"

    @classmethod
    def parse(cls, value: str | "TaskLevel" | None) -> "TaskLevel":
        if isinstance(value, cls):
            return value
        normalized = str(value or "").strip().lower().replace("_", "-")
        aliases = {
            "quick": cls.FAST,
            "speed": cls.FAST,
            "balanced": cls.STANDARD,
            "normal": cls.STANDARD,
            "thorough": cls.DEEP,
            "analysis": cls.DEEP,
            "max": cls.EXPERT,
            "critical": cls.EXPERT,
            "review": cls.EXPERT,
            "audit": cls.EXPERT,
        }
        if normalized in aliases:
            return aliases[normalized]
        try:
            return cls(normalized)
        except ValueError as exc:
            valid = ", ".join(item.value for item in cls)
            raise ValueError(f"Unknown task level {value!r}. Choose one of {valid}.") from exc


class TaskKind(str, Enum):
    """High-level task categories used by the default router."""

    DRAFT = "draft"
    IDEATE = "ideate"
    RESEARCH = "research"
    REVIEW = "review"
    REFACTOR = "refactor"
    TEST = "test"
    DESIGN = "design"
    ORCHESTRATE = "orchestrate"
    GENERAL = "general"

    @classmethod
    def parse(cls, value: str | "TaskKind" | None) -> "TaskKind":
        if isinstance(value, cls):
            return value
        normalized = str(value or "").strip().lower().replace("_", "-")
        aliases = {"write": cls.DRAFT, "writing": cls.DRAFT, "qa": cls.TEST, "ui": cls.DESIGN}
        normalized = aliases.get(normalized, normalized)
        try:
            return cls(normalized)
        except ValueError:
            return cls.GENERAL


@dataclass(frozen=True)
class AgentProfile:
    """A routable Codex worker profile.

    ``provider`` and ``model`` are labels.  The caller decides how to invoke
    them, which keeps the router usable with the CLI, API, or a local stub.
    """

    slug: str
    label: str
    level: TaskLevel
    provider: str = "codex"
    model: str = ""
    capabilities: frozenset[str] = frozenset()
    max_parallel: int = 1
    timeout_seconds: int = 900
    temperature: float = 0.4

    def supports(self, required: Iterable[str]) -> bool:
        required_set = {str(item).strip().lower() for item in required if str(item).strip()}
        return required_set.issubset(self.capabilities) if required_set else True

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["level"] = self.level.value
        data["capabilities"] = sorted(self.capabilities)
        return data


@dataclass(frozen=True)
class TaskRequest:
    """A bounded unit of work presented to the captain."""

    title: str
    description: str = ""
    kind: TaskKind | str = TaskKind.GENERAL
    level: TaskLevel | str | None = None
    fast: bool = False
    priority: int = 50
    required_capabilities: tuple[str, ...] = ()
    complexity: int = 50
    task_id: str = ""
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def normalized(self) -> "TaskRequest":
        title = str(self.title or "").strip()
        if not title:
            raise ValueError("Task title cannot be empty")
        complexity = max(0, min(100, int(self.complexity)))
        priority = max(0, min(100, int(self.priority)))
        capabilities = tuple(
            sorted({str(item).strip().lower() for item in self.required_capabilities if str(item).strip()})
        )
        return TaskRequest(
            title=title,
            description=str(self.description or "").strip(),
            kind=TaskKind.parse(self.kind),
            level=TaskLevel.parse(self.level) if self.level is not None else None,
            fast=_coerce_bool(self.fast),
            priority=priority,
            required_capabilities=capabilities,
            complexity=complexity,
            task_id=str(self.task_id or "").strip() or f"task-{uuid.uuid4().hex[:10]}",
            metadata=dict(self.metadata or {}),
        )

    def to_dict(self) -> dict[str, Any]:
        normalized = self.normalized()
        item = asdict(normalized)
        item["kind"] = TaskKind.parse(normalized.kind).value
        item["level"] = TaskLevel.parse(normalized.level).value if normalized.level is not None else None
        item["required_capabilities"] = list(normalized.required_capabilities)
        return item


@dataclass(frozen=True)
class TaskAssignment:
    task: TaskRequest
    profile: AgentProfile
    assigned_at: str
    rationale: str

    @property
    def task_id(self) -> str:
        return self.task.task_id

    def to_dict(self) -> dict[str, Any]:
        return {
            "task": self.task.to_dict(),
            "profile": self.profile.to_dict(),
            "assigned_at": self.assigned_at,
            "rationale": self.rationale,
        }


@dataclass
class FleetPlan:
    plan_id: str
    objective: str
    commander: str
    assignments: list[TaskAssignment]
    created_at: str
    fast: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "plan_id": self.plan_id,
            "objective": self.objective,
            "commander": self.commander,
            "created_at": self.created_at,
            "fast": self.fast,
            "metadata": dict(self.metadata),
            "assignments": [item.to_dict() for item in self.assignments],
        }


@dataclass(frozen=True)
class FleetEvent:
    event_id: str
    event_type: str
    timestamp: str
    plan_id: str
    task_id: str = ""
    payload: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "event_type": self.event_type,
            "timestamp": self.timestamp,
            "plan_id": self.plan_id,
            "task_id": self.task_id,
            "payload": dict(self.payload),
        }


class AuditLedger:
    """Thread-safe append-only event ledger.

    Pass ``path`` to mirror each event to JSONL.  The file is created lazily,
    so using the fleet in tests or the model-free portal remains side-effect
    free until an event is actually recorded.
    """

    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else None
        self._events: list[FleetEvent] = []
        self._lock = threading.RLock()
        self._load_existing()

    def _load_existing(self) -> None:
        """Restore valid events when the process starts again.

        A partially written or hand-edited line should not prevent the fleet
        from starting. Invalid records are ignored while valid records remain
        available through the same in-memory API as newly recorded events.
        """

        if not self.path or not self.path.exists():
            return
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return
        for line in lines:
            try:
                raw = json.loads(line)
            except (TypeError, ValueError):
                continue
            if not isinstance(raw, Mapping):
                continue
            event_id = str(raw.get("event_id") or "").strip()
            event_type = str(raw.get("event_type") or "").strip()
            timestamp = str(raw.get("timestamp") or "").strip()
            if not event_id or not event_type or not timestamp:
                continue
            payload = raw.get("payload")
            if payload is None:
                payload = {}
            if not isinstance(payload, Mapping):
                continue
            self._events.append(
                FleetEvent(
                    event_id=event_id,
                    event_type=event_type,
                    timestamp=timestamp,
                    plan_id=str(raw.get("plan_id") or ""),
                    task_id=str(raw.get("task_id") or ""),
                    payload=dict(payload),
                )
            )

    def record(
        self,
        event_type: str,
        plan_id: str,
        task_id: str = "",
        payload: Mapping[str, Any] | None = None,
    ) -> FleetEvent:
        event = FleetEvent(
            event_id=f"evt-{uuid.uuid4().hex[:12]}",
            event_type=str(event_type).strip() or "event",
            timestamp=_utc_now(),
            plan_id=str(plan_id or ""),
            task_id=str(task_id or ""),
            payload=dict(payload or {}),
        )
        with self._lock:
            self._events.append(event)
            if self.path:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(event.to_dict(), ensure_ascii=False, sort_keys=True) + "\n")
        return event

    def events(self, plan_id: str | None = None) -> list[FleetEvent]:
        with self._lock:
            if plan_id is None:
                return list(self._events)
            return [event for event in self._events if event.plan_id == plan_id]

    def as_dicts(self, plan_id: str | None = None) -> list[dict[str, Any]]:
        return [event.to_dict() for event in self.events(plan_id)]

    def clear(self) -> None:
        with self._lock:
            self._events.clear()


class FleetTaskQueue:
    """Small priority queue with explicit task state transitions.

    A queue is useful to a web worker that wants to claim one task at a time,
    while :class:`CodexFleet.dispatch` can still run a whole plan in parallel.
    It keeps the task contract and state machine independent from the process
    used to execute a task.
    """

    def __init__(self, assignments: Iterable[TaskAssignment] = ()):
        self._pending: list[tuple[int, int, TaskAssignment]] = []
        self._states: dict[str, str] = {}
        self._assignments: dict[str, TaskAssignment] = {}
        self._counter = 0
        self._lock = threading.RLock()
        for assignment in assignments:
            self.enqueue(assignment)

    def enqueue(self, assignment: TaskAssignment) -> None:
        task_id = assignment.task_id
        with self._lock:
            if task_id in self._assignments and self._states.get(task_id) not in {"failed", "completed"}:
                raise ValueError(f"Task {task_id!r} is already queued")
            self._counter += 1
            heapq.heappush(self._pending, (-assignment.task.priority, self._counter, assignment))
            self._assignments[task_id] = assignment
            self._states[task_id] = "pending"

    def claim(self) -> TaskAssignment | None:
        with self._lock:
            while self._pending:
                _, _, assignment = heapq.heappop(self._pending)
                if self._states.get(assignment.task_id) != "pending":
                    continue
                self._states[assignment.task_id] = "running"
                return assignment
        return None

    def mark_completed(self, task_id: str) -> None:
        self._set_terminal(task_id, "completed")

    def mark_failed(self, task_id: str) -> None:
        self._set_terminal(task_id, "failed")

    def _set_terminal(self, task_id: str, state: str) -> None:
        with self._lock:
            if task_id not in self._assignments:
                raise KeyError(task_id)
            current = self._states.get(task_id)
            if current not in {"running", "pending", "failed"}:
                raise ValueError(f"Task {task_id!r} is already {current}")
            self._states[task_id] = state

    def state(self, task_id: str) -> str | None:
        with self._lock:
            return self._states.get(task_id)

    def snapshot(self) -> list[dict[str, Any]]:
        with self._lock:
            return [
                {"task_id": task_id, "state": self._states[task_id], "assignment": assignment.to_dict()}
                for task_id, assignment in self._assignments.items()
            ]

    def __len__(self) -> int:
        with self._lock:
            return sum(state == "pending" for state in self._states.values())


class CodexFleetRouter:
    """Select the smallest profile that satisfies a task's intent."""

    DEFAULT_CAPABILITIES = {
        TaskKind.DRAFT: {"writing", "memory"},
        TaskKind.IDEATE: {"ideation", "writing"},
        TaskKind.RESEARCH: {"research", "retrieval"},
        TaskKind.REVIEW: {"review", "quality"},
        TaskKind.REFACTOR: {"coding", "refactor"},
        TaskKind.TEST: {"testing", "quality"},
        TaskKind.DESIGN: {"design", "frontend"},
        TaskKind.ORCHESTRATE: {"planning", "coordination"},
        TaskKind.GENERAL: set(),
    }

    def __init__(self, profiles: Sequence[AgentProfile] | None = None):
        self.profiles = tuple(profiles or default_profiles())
        if not self.profiles:
            raise ValueError("At least one agent profile is required")

    def route(self, request: TaskRequest) -> TaskAssignment:
        task = request.normalized()
        level = self.choose_level(task)
        candidates = [profile for profile in self.profiles if profile.level == level]
        required = set(task.required_capabilities) or self.DEFAULT_CAPABILITIES.get(TaskKind.parse(task.kind), set())
        capable = [profile for profile in candidates if profile.supports(required)]
        # Explicit levels, including the Fast switch, are user intent.  Keep
        # that level even when a profile has a narrower capability set.  Auto
        # routing may fall back to a more capable profile when needed.
        if not capable and (task.fast or task.level is not None):
            capable = list(candidates)
        if not capable:
            capable = [profile for profile in self.profiles if profile.supports(required)] or list(self.profiles)
        # Stable choice makes plans reproducible.  Profiles can advertise a
        # larger capability set and therefore win ties over generic workers.
        capable.sort(key=lambda profile: (-len(set(profile.capabilities) & set(required)), profile.slug))
        profile = capable[0]
        rationale = self._rationale(task, level, profile, required)
        return TaskAssignment(task=task, profile=profile, assigned_at=_utc_now(), rationale=rationale)

    def choose_level(self, task: TaskRequest) -> TaskLevel:
        if task.fast:
            return TaskLevel.FAST
        if task.level is not None:
            return TaskLevel.parse(task.level)
        kind = TaskKind.parse(task.kind)
        complexity = int(task.complexity)
        if kind in {TaskKind.REVIEW, TaskKind.REFACTOR, TaskKind.TEST} or complexity >= 85:
            return TaskLevel.EXPERT
        if kind in {TaskKind.RESEARCH, TaskKind.DESIGN, TaskKind.ORCHESTRATE} or complexity >= 65:
            return TaskLevel.DEEP
        if complexity <= 30:
            return TaskLevel.FAST
        return TaskLevel.STANDARD

    @staticmethod
    def _rationale(task: TaskRequest, level: TaskLevel, profile: AgentProfile, required: set[str]) -> str:
        mode = "fast lane" if task.fast else f"{level.value} lane"
        needs = ", ".join(sorted(required)) if required else "general capability"
        return f"{mode} selected for {TaskKind.parse(task.kind).value} task with complexity {task.complexity}; {profile.slug} covers {needs}."


class CodexFleet:
    """Captain-facing planner and dispatcher.

    ``worker`` receives a :class:`TaskAssignment`.  It can call a Codex CLI,
    an HTTP provider, or a deterministic test stub and may return any JSON-like
    value.  The dispatcher records each state transition and returns a stable
    result object suitable for the web UI or a run artifact.
    """

    def __init__(
        self,
        profiles: Sequence[AgentProfile] | None = None,
        ledger: AuditLedger | None = None,
        max_workers: int | None = None,
    ):
        self.router = CodexFleetRouter(profiles)
        self.ledger = ledger or AuditLedger()
        self.max_workers = max(1, int(max_workers or max((profile.max_parallel for profile in self.router.profiles), default=1)))

    def plan(
        self,
        objective: str,
        tasks: Iterable[TaskRequest | Mapping[str, Any]],
        *,
        commander: str = "captain",
        fast: bool = False,
        metadata: Mapping[str, Any] | None = None,
    ) -> FleetPlan:
        objective = str(objective or "").strip()
        if not objective:
            raise ValueError("Fleet objective cannot be empty")
        requests: list[TaskRequest] = []
        for item in tasks:
            if isinstance(item, TaskRequest):
                request = item
            elif isinstance(item, Mapping):
                request = TaskRequest(**dict(item))
            else:
                raise TypeError("Fleet tasks must be TaskRequest instances or mappings")
            if fast and not request.fast:
                request = TaskRequest(**{**asdict(request), "fast": True})
            requests.append(request.normalized())
        if not requests:
            raise ValueError("Fleet plan requires at least one task")
        task_ids = [request.task_id for request in requests]
        if len(task_ids) != len(set(task_ids)):
            raise ValueError("Fleet plan task IDs must be unique")
        assignments = [self.router.route(item) for item in sorted(requests, key=lambda row: (-row.priority, row.task_id))]
        plan = FleetPlan(
            plan_id=f"plan-{uuid.uuid4().hex[:12]}",
            objective=objective,
            commander=str(commander or "captain").strip() or "captain",
            assignments=assignments,
            created_at=_utc_now(),
            fast=bool(fast),
            metadata=dict(metadata or {}),
        )
        self.ledger.record(
            "plan_created",
            plan.plan_id,
            payload={
                "objective": plan.objective,
                "commander": plan.commander,
                "fast": plan.fast,
                "task_count": len(plan.assignments),
                "profiles": [item.profile.slug for item in plan.assignments],
                "metadata": dict(plan.metadata),
            },
        )
        for assignment in plan.assignments:
            self.ledger.record(
                "task_assigned",
                plan.plan_id,
                assignment.task_id,
                payload={"profile": assignment.profile.slug, "level": assignment.profile.level.value, "rationale": assignment.rationale},
            )
        return plan

    def dispatch(
        self,
        plan: FleetPlan,
        worker: Callable[[TaskAssignment], Any] | None = None,
        *,
        max_workers: int | None = None,
    ) -> dict[str, Any]:
        worker = worker or (lambda assignment: {"status": "planned", "task_id": assignment.task_id})
        assignments = list(plan.assignments)
        if not assignments:
            raise ValueError("Fleet dispatch requires at least one assignment")
        worker_count = max(1, min(int(max_workers or self.max_workers), len(assignments)))
        results: dict[str, Any] = {}
        errors: dict[str, str] = {}
        self.ledger.record("dispatch_started", plan.plan_id, payload={"task_count": len(assignments), "max_workers": worker_count})

        def run_one(assignment: TaskAssignment) -> tuple[str, Any]:
            self.ledger.record("task_started", plan.plan_id, assignment.task_id, payload={"profile": assignment.profile.slug})
            try:
                result = worker(assignment)
            except Exception as exc:
                message = f"{type(exc).__name__}: {exc}"
                self.ledger.record("task_failed", plan.plan_id, assignment.task_id, payload={"error": message})
                raise
            self.ledger.record("task_completed", plan.plan_id, assignment.task_id, payload={"profile": assignment.profile.slug})
            return assignment.task_id, result

        if worker_count == 1:
            for assignment in assignments:
                try:
                    task_id, result = run_one(assignment)
                    results[task_id] = result
                except Exception as exc:
                    errors[assignment.task_id] = f"{type(exc).__name__}: {exc}"
        else:
            futures: dict[Future[tuple[str, Any]], TaskAssignment] = {}
            with ThreadPoolExecutor(max_workers=worker_count, thread_name_prefix="novelclaw-codex") as pool:
                for assignment in assignments:
                    futures[pool.submit(run_one, assignment)] = assignment
                for future in as_completed(futures):
                    assignment = futures[future]
                    try:
                        task_id, result = future.result()
                        results[task_id] = result
                    except Exception as exc:
                        errors[assignment.task_id] = f"{type(exc).__name__}: {exc}"

        status = "failed" if errors and not results else "partial" if errors else "completed"
        self.ledger.record(
            "dispatch_finished",
            plan.plan_id,
            payload={"status": status, "completed": len(results), "failed": len(errors)},
        )
        return {
            "plan_id": plan.plan_id,
            "status": status,
            "results": results,
            "errors": errors,
            "events": self.ledger.as_dicts(plan.plan_id),
            "plan": plan.to_dict(),
        }


def default_profiles() -> tuple[AgentProfile, ...]:
    """Build profiles from environment without requiring credentials."""

    def model(name: str, fallback: str) -> str:
        return str(os.getenv(name, "").strip() or os.getenv("MODEL_NAME", "").strip() or fallback)

    common = frozenset({"writing", "memory", "ideation", "research", "retrieval", "review", "quality", "coding", "refactor", "testing", "design", "frontend", "planning", "coordination"})
    return (
        AgentProfile(
            slug="codex-fast",
            label="Codex Fast",
            level=TaskLevel.FAST,
            model=model("CODEX_FAST_MODEL", "gpt-5-mini"),
            capabilities=frozenset({"writing", "ideation", "coding", "testing", "design", "frontend"}),
            max_parallel=_env_int("CODEX_FAST_PARALLEL", 4, minimum=1),
            timeout_seconds=_env_int("CODEX_FAST_TIMEOUT", 300, minimum=30),
            temperature=0.5,
        ),
        AgentProfile(
            slug="codex-standard",
            label="Codex Standard",
            level=TaskLevel.STANDARD,
            model=model("CODEX_STANDARD_MODEL", "gpt-5.2"),
            capabilities=common,
            max_parallel=_env_int("CODEX_STANDARD_PARALLEL", 2, minimum=1),
            timeout_seconds=_env_int("CODEX_STANDARD_TIMEOUT", 900, minimum=60),
            temperature=0.4,
        ),
        AgentProfile(
            slug="codex-deep",
            label="Codex Deep",
            level=TaskLevel.DEEP,
            model=model("CODEX_DEEP_MODEL", "gpt-5.2"),
            capabilities=common,
            max_parallel=_env_int("CODEX_DEEP_PARALLEL", 1, minimum=1),
            timeout_seconds=_env_int("CODEX_DEEP_TIMEOUT", 1800, minimum=120),
            temperature=0.3,
        ),
        AgentProfile(
            slug="codex-expert",
            label="Codex Expert",
            level=TaskLevel.EXPERT,
            model=model("CODEX_EXPERT_MODEL", "gpt-5.2-codex"),
            capabilities=common,
            max_parallel=_env_int("CODEX_EXPERT_PARALLEL", 1, minimum=1),
            timeout_seconds=_env_int("CODEX_EXPERT_TIMEOUT", 2400, minimum=180),
            temperature=0.2,
        ),
    )


def _env_int(name: str, default: int, *, minimum: int = 0) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        value = default
    return max(minimum, value)


def _coerce_bool(value: object, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return value != 0
    normalized = str(value).strip().lower()
    if normalized in {"1", "true", "yes", "on", "y"}:
        return True
    if normalized in {"0", "false", "no", "off", "n", ""}:
        return False
    return default


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


__all__ = [
    "AgentProfile",
    "AuditLedger",
    "CodexFleet",
    "CodexFleetRouter",
    "FleetEvent",
    "FleetPlan",
    "FleetTaskQueue",
    "TaskAssignment",
    "TaskKind",
    "TaskLevel",
    "TaskRequest",
    "default_profiles",
]
