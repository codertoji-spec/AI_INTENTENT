"""Data models shared by every part of intentc."""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
)

from intentc.redact import redact

# [0-9], not \d: pydantic's regex engine lets \d match non-ASCII digits.
INTENT_ID_PATTERN = r"^INT-[0-9]{4}$"
CHECK_ID_PATTERN = r"^CHK-[0-9]{4}$"

IntentId = Annotated[str, StringConstraints(pattern=INTENT_ID_PATTERN)]
CheckId = Annotated[str, StringConstraints(pattern=CHECK_ID_PATTERN)]


class IntentKind(StrEnum):
    GOAL = "goal"
    CONSTRAINT = "constraint"
    DECISION = "decision"
    REJECTED_ALTERNATIVE = "rejected_alternative"
    ASSUMPTION = "assumption"


class IntentStatus(StrEnum):
    PROPOSED = "proposed"
    APPROVED = "approved"
    SUPERSEDED = "superseded"
    REJECTED = "rejected"


class Speaker(StrEnum):
    USER = "user"
    AGENT = "agent"


class CheckType(StrEnum):
    PYTEST = "pytest"
    HYPOTHESIS = "hypothesis"
    SEMGREP = "semgrep"


class CheckStatus(StrEnum):
    PROPOSED = "proposed"
    APPROVED = "approved"
    STALE = "stale"
    UNVERIFIABLE = "unverifiable"


class Verdict(StrEnum):
    VERIFIED = "verified"
    FAILED = "failed"
    UNVERIFIED = "unverified"
    STALE = "stale"


class Role(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


class EventKind(StrEnum):
    USER_MESSAGE = "user_message"
    ASSISTANT_MESSAGE = "assistant_message"
    TOOL_CALL = "tool_call"
    TOOL_RESULT = "tool_result"


def utc_now() -> datetime:
    return datetime.now(UTC)


class Model(BaseModel):
    """Strict base: a typo in a hand-edited file is an error, not ignored."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class Event(Model):
    """One normalized step of a coding session. Text is always redacted."""

    session_id: str
    index: int = Field(default=0, ge=0)  # position in the session, set when reading
    timestamp: AwareDatetime | None = None
    role: Role
    kind: EventKind
    text: str
    tool_name: str | None = None
    files_touched: list[str] = Field(default_factory=list)

    @field_validator("text")
    @classmethod
    def _redact_text(cls, value: str) -> str:
        return redact(value)


class Source(Model):
    """Where in a session an intent came from."""

    session_id: str
    transcript_path: str
    message_index: int = Field(ge=0)
    quote: str
    speaker: Speaker
    # For an agent proposal: the later user message that accepted it.
    accepted_by_user_index: int | None = Field(default=None, ge=0)


class IntentAtom(Model):
    """One durable, testable statement about the software."""

    id: IntentId
    kind: IntentKind
    statement: str = Field(min_length=1)
    rationale: str = ""
    scope: list[str] = Field(default_factory=lambda: ["**"])
    status: IntentStatus = IntentStatus.PROPOSED
    supersedes: IntentId | None = None
    confidence: float = Field(ge=0, le=1)
    source: Source
    checks: list[CheckId] = Field(default_factory=list)
    rejection_reason: str = ""
    created_at: AwareDatetime = Field(default_factory=utc_now)
    updated_at: AwareDatetime = Field(default_factory=utc_now)


class Check(Model):
    """An executable check compiled from one intent."""

    id: CheckId
    intent_id: IntentId
    type: CheckType | None  # null if unverifiable
    path: str | None = None
    status: CheckStatus = CheckStatus.PROPOSED
    hash: str | None = None
    unverifiable_reason: str | None = None
    explanation: str = ""
    # Result on the code as it was when the check was made.
    first_result: Verdict | None = None


class ReceiptEntry(Model):
    """The verdict for one intent."""

    intent_id: IntentId
    statement: str
    verdict: Verdict
    check_ids: list[CheckId] = Field(default_factory=list)
    detail: str = ""
    scope_hash: str = ""  # of the code in scope when the check ran


class IntentChange(Model):
    """A human-approved replacement of one intent by another."""

    old_id: IntentId
    new_id: IntentId
    old_statement: str
    new_statement: str


class Receipt(Model):
    """The result of one verification run."""

    created_at: AwareDatetime = Field(default_factory=utc_now)
    git_sha: str | None = None
    uncommitted_changes: bool = False
    entries: list[ReceiptEntry] = Field(default_factory=list)
    intent_changes: list[IntentChange] = Field(default_factory=list)
    summary: str = ""


class ExtractionConfig(Model):
    min_confidence: float = Field(default=0.6, ge=0, le=1)


class CiConfig(Model):
    fail_on_unverified: bool = False


class Config(Model):
    """.intent/config.yaml. Missing keys use these defaults."""

    provider: Literal["claude-cli"] = "claude-cli"
    model: str | None = None
    extraction: ExtractionConfig = Field(default_factory=ExtractionConfig)
    cost_warning_tokens: int = Field(default=200_000, ge=0)
    protected_paths: list[str] = Field(default_factory=list)
    ci: CiConfig = Field(default_factory=CiConfig)
