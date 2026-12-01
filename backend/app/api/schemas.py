"""Compatibility imports for the former chat schema module.

New application code imports app.schemas.chat; no models are defined here.
"""

from app.schemas.errors import ChatErrorDetail as ChatErrorDetail, ErrorBody as ErrorBody

from app.schemas.chat import (
    MAX_ID as MAX_ID,
    MAX_QUESTION_LENGTH as MAX_QUESTION_LENGTH,
    MAX_REQUEST_KEY_LENGTH as MAX_REQUEST_KEY_LENGTH,
    ID_INPUT_SCHEMA as ID_INPUT_SCHEMA,
    parse_decimal_id as parse_decimal_id,
    utc_text as utc_text,
    DecimalId as DecimalId,
    IdText as IdText,
    UtcTime as UtcTime,
    EmptyBody as EmptyBody,
    ConversationOut as ConversationOut,
    ConversationCreated as ConversationCreated,
    ConversationPage as ConversationPage,
    MessageOut as MessageOut,
    MessagePage as MessagePage,
    storable_text as storable_text,
    not_blank as not_blank,
    QuestionIn as QuestionIn,
    RetryIn as RetryIn,
    JobState as JobState,
    JobAction as JobAction,
    JobOut as JobOut,
    WindowOut as WindowOut,
    QueueOut as QueueOut,
    LimitsOut as LimitsOut,
    JobItem as JobItem,
    Accepted as Accepted,
    JobPage as JobPage,
    Canceled as Canceled,
    Skipped as Skipped,
    Snapshot as Snapshot,
    AnswerDelta as AnswerDelta,
)

ErrorDetail = ChatErrorDetail
