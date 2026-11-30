"""Operator-only, read-only health and sanitized monitor history."""

import os
import time
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response

from app.api.auth import current_user_id
from app.api.errors import ApiError
from app.operator_status import operator_allowed, read_feed

router = APIRouter(prefix="/api/operator", tags=["operator"])


@router.get("/status")
def status(request: Request, response: Response, user_id: Annotated[int, Depends(current_user_id)]) -> dict[str, Any]:
    # Check authorization before any filesystem or dependency-health access.
    if not operator_allowed(user_id, os.environ.get("OPS_OPERATOR_IDS")):
        raise ApiError("operator_forbidden")
    result = request.app.state.readiness_check()
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return {
        "checked_at": int(time.time()),
        "health": "ok",
        "ready": result.ready,
        "checks": result.checks(),
        "monitor": read_feed(os.environ.get("OPS_STATUS_FILE")),
    }
