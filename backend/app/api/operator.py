"""Operator-only, read-only health and sanitized monitor history."""

import os
import time
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from pydantic import AwareDatetime
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.admin import AdminSchemaRequired, is_admin

from app.api.auth import current_user_id, registration_session as operator_session
from app.api.errors import ApiError
from app.host_metrics import read_host_metrics
from app.models.chat_job import FailureCategory
from app.operator_status import read_feed
from app.schemas.chat import JobState
from app.schemas.operator import OperatorJobPage, RuntimeMetrics
from app.services import operator_runtime

router = APIRouter(prefix="/api/operator", tags=["operator"])


def _authorized_operator(
    response: Response,
    user_id: Annotated[int, Depends(current_user_id)],
    session: Annotated[Session, Depends(operator_session)],
) -> Session:
    # Check authorization before any filesystem or dependency-health access.
    try:
        allowed = is_admin(session, user_id)
    except (AdminSchemaRequired, SQLAlchemyError):
        raise ApiError("temporarily_unavailable") from None
    if not allowed:
        raise ApiError("operator_forbidden")
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return session


OperatorSession = Annotated[Session, Depends(_authorized_operator)]


@router.get("/status")
def status(request: Request, session: OperatorSession) -> dict[str, Any]:
    result = request.app.state.readiness_check()
    return {
        "checked_at": int(time.time()),
        "health": "ok",
        "ready": result.ready,
        "checks": result.checks(),
        "monitor": read_feed(os.environ.get("OPS_STATUS_FILE")),
    }


@router.get("/runtime")
def runtime(session: OperatorSession) -> RuntimeMetrics:
    try:
        snapshot, window = operator_runtime.metrics(session)
    except SQLAlchemyError:
        raise ApiError("temporarily_unavailable") from None
    host = read_host_metrics(os.environ.get("OPS_HOST_METRICS_FILE"))
    return RuntimeMetrics(snapshot=snapshot, window=window, host=host)


@router.get("/jobs")
def jobs(
    session: OperatorSession,
    from_at: Annotated[AwareDatetime | None, Query(alias="from")] = None,
    to_at: Annotated[AwareDatetime | None, Query(alias="to")] = None,
    outcome: JobState | None = None,
    failure_category: FailureCategory | None = None,
    cursor: Annotated[str | None, Query(min_length=1, max_length=512)] = None,
) -> OperatorJobPage:
    try:
        filters = operator_runtime.JobFilter.resolve(session, from_at, to_at, outcome, failure_category, cursor)
        return operator_runtime.job_page(session, filters)
    except operator_runtime.InvalidJobFilter:
        raise RequestValidationError([{"type": "value_error", "loc": ("query",)}]) from None
    except SQLAlchemyError:
        raise ApiError("temporarily_unavailable") from None
