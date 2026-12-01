"""Public contract compatibility across the schema module consolidation."""

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from app.api import schemas as legacy
from app.main import create_app
from app.schemas import chat
from app.schemas.errors import ChatErrorDetail, ErrorBody, ErrorDetail, ErrorResponse


def test_legacy_chat_imports_are_aliases_not_duplicate_models():
    for name in (
        "ConversationOut",
        "MessageOut",
        "QuestionIn",
        "RetryIn",
        "JobOut",
        "Accepted",
        "JobItem",
        "Snapshot",
        "LimitsOut",
        "DecimalId",
        "MAX_QUESTION_LENGTH",
    ):
        assert getattr(legacy, name) is getattr(chat, name)
    assert legacy.ErrorBody is chat.ErrorBody is ErrorBody
    assert legacy.ErrorDetail is ChatErrorDetail
    assert chat.QuestionIn.__module__ == "app.schemas.chat"


def test_shared_error_fields_and_legacy_documentation_constraints():
    assert set(ChatErrorDetail.model_fields) == set(ErrorDetail.model_fields)
    payload = {"code": "not_found", "message": "찾을 수 없습니다.", "trace_id": "fixture-trace", "fields": {}}
    assert ErrorBody(error=payload).model_dump() == ErrorResponse(error=payload).model_dump()
    without_fields = {key: value for key, value in payload.items() if key != "fields"}
    assert ErrorResponse(error=without_fields).model_dump()["error"]["fields"] == {}
    with pytest.raises(ValidationError):
        ErrorBody(error=without_fields)
    assert ErrorBody(error={**payload, "legacy_extra": "ignored"}).model_dump()["error"] == payload
    with pytest.raises(ValidationError):
        ErrorResponse(error={**payload, "legacy_extra": "rejected"})
    # Legacy documented model accepted bytes; strict canonical runtime error model did not.
    assert ChatErrorDetail(**{**payload, "code": b"not_found"}).code == "not_found"
    with pytest.raises(ValidationError):
        ErrorDetail(**{**payload, "code": b"not_found"})


def test_documented_error_names_and_qualified_refs_remain_compatible():
    spec = create_app().openapi()
    schemas = spec["components"]["schemas"]
    auth_ref = "#/components/schemas/app__schemas__errors__ErrorDetail"
    chat_ref = "#/components/schemas/app__api__schemas__ErrorDetail"
    assert schemas["ErrorResponse"]["properties"]["error"] == {"$ref": auth_ref}
    assert schemas["ErrorBody"]["properties"]["error"] == {"$ref": chat_ref}
    assert schemas[chat_ref.rsplit("/", 1)[1]]["required"] == ["code", "message", "fields", "trace_id"]
    assert schemas[auth_ref.rsplit("/", 1)[1]]["additionalProperties"] is False
    for path, method, expected in (
        ("/api/me", "get", "ErrorResponse"),
        ("/api/conversations", "get", "ErrorBody"),
        ("/api/chat/jobs", "get", "ErrorBody"),
    ):
        assert spec["paths"][path][method]["responses"]["401"]["content"]["application/json"]["schema"] == {
            "$ref": f"#/components/schemas/{expected}"
        }


def test_chat_serialization_and_input_validation_keep_public_wire_shape():
    now = datetime(2026, 12, 2, tzinfo=timezone.utc)
    out = chat.ConversationOut(id=9007199254740993, created_at=now, updated_at=now)
    assert out.model_dump(mode="json") == {
        "id": "9007199254740993",
        "created_at": "2026-12-02T00:00:00Z",
        "updated_at": "2026-12-02T00:00:00Z",
    }
    assert chat.QuestionIn(content=" 질문 ", request_key="same-key").content == " 질문 "
    for payload in (
        {"content": " ", "request_key": "same-key"},
        {"content": "question", "request_key": "bad\x00key"},
        {"content": "question", "request_key": "same-key", "user_id": "101"},
    ):
        with pytest.raises(ValidationError):
            chat.QuestionIn(**payload)
