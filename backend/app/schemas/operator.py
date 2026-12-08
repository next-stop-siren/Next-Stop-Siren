"""Allow-listed operator projections. No member IDs, text or error payloads."""

from typing import Literal

from pydantic import BaseModel

from app.models.chat_job import FailureCategory
from app.schemas.chat import JobState, UtcTime


class QueueSnapshot(BaseModel):
    pending: int
    running: int
    oldest_wait_seconds: int | None


class RuntimeCounts(BaseModel):
    submitted: int
    completed: int
    failed: int
    interrupted: int
    canceled: int
    expired: int


class RuntimeBucket(RuntimeCounts):
    started_at: UtcTime


class RuntimeWindow(BaseModel):
    started_at: UtcTime
    ended_at: UtcTime
    counts: RuntimeCounts
    buckets: list[RuntimeBucket]


class HostCpu(BaseModel):
    status: Literal["ok", "gap", "failed"]
    percent: float | None
    interval_seconds: int | None


class HostSpace(BaseModel):
    status: Literal["ok", "failed"]
    used_bytes: int | None
    total_bytes: int | None


class HostSample(BaseModel):
    sampled_at: int
    cpu: HostCpu
    memory: HostSpace
    disk: HostSpace


class HostMetrics(BaseModel):
    schema_version: Literal[1]
    samples: list[HostSample]


class HostFeed(BaseModel):
    status: Literal["missing", "invalid", "stale", "fresh"]
    data: HostMetrics | None = None


class RuntimeMetrics(BaseModel):
    snapshot: QueueSnapshot
    window: RuntimeWindow
    host: HostFeed


class OperatorJob(BaseModel):
    id: str
    kind: Literal["question", "retry"]
    state: JobState
    accepted_at: UtcTime
    started_at: UtcTime | None
    provider_started_at: UtcTime | None
    first_visible_text_at: UtcTime | None
    finished_at: UtcTime | None
    failure_category: FailureCategory | None


class OperatorJobPage(BaseModel):
    items: list[OperatorJob]
    next_cursor: str | None
