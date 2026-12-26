import re
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st
from pydantic import BaseModel, ValidationError

from intentc.models import (
    Check,
    CheckStatus,
    CheckType,
    IntentAtom,
    IntentChange,
    IntentKind,
    IntentStatus,
    Receipt,
    ReceiptEntry,
    Source,
    Speaker,
    Verdict,
)
from intentc.paths import StoreError
from intentc.yamlio import load_model, save_model

EXAMPLES = Path(__file__).parent / "fixtures" / "kit_examples"

SOURCE = Source(
    session_id="s", transcript_path="t.jsonl", message_index=0, quote="q", speaker=Speaker.USER
)
ENTRY = ReceiptEntry(
    intent_id="INT-0001", statement="x", verdict=Verdict.FAILED, check_ids=["CHK-0001"]
)
CHANGE = IntentChange(old_id="INT-0001", new_id="INT-0002", old_statement="a", new_statement="b")


def make_intent(**changes: object) -> IntentAtom:
    fields: dict[str, object] = {
        "id": "INT-0001",
        "kind": "constraint",
        "statement": "Never return emails.",
        "confidence": 0.9,
        "source": SOURCE,
    }
    return IntentAtom.model_validate(fields | changes)


@pytest.mark.parametrize(
    "item",
    [
        SOURCE,
        make_intent(),
        Check(id="CHK-0001", intent_id="INT-0001", type=CheckType.PYTEST, path="a.py"),
        Check(
            id="CHK-0002",
            intent_id="INT-0001",
            type=CheckType.SEMGREP,
            status=CheckStatus.UNVERIFIABLE,
            unverifiable_reason="too vague",
        ),
        ENTRY,
        CHANGE,
        Receipt(git_sha="0012345", entries=[ENTRY], intent_changes=[CHANGE], summary="1 failed"),
    ],
    ids=lambda item: type(item).__name__,
)
def test_yaml_round_trip(tmp_path: Path, item: BaseModel) -> None:
    path = tmp_path / "item.yaml"
    save_model(path, item)
    assert load_model(path, type(item)) == item
    save_model(path, item)  # the merge path must round-trip too
    assert load_model(path, type(item)) == item


text = st.text(st.characters(exclude_categories=["Cs"]))
offsets = st.integers(-14 * 60, 14 * 60).map(lambda m: timezone(timedelta(minutes=m)))
times = st.datetimes(datetime(1970, 1, 1), datetime(2100, 1, 1), timezones=offsets)
intent_ids = st.from_regex(r"INT-[0-9]{4}", fullmatch=True)
check_ids = st.from_regex(r"CHK-[0-9]{4}", fullmatch=True)
sources = st.builds(
    Source,
    session_id=text,
    transcript_path=text,
    message_index=st.integers(0, 10**6),
    quote=text,
    speaker=st.sampled_from(Speaker),
)
intents = st.builds(
    IntentAtom,
    id=intent_ids,
    kind=st.sampled_from(IntentKind),
    statement=text.filter(bool),
    rationale=text,
    scope=st.lists(text),
    status=st.sampled_from(IntentStatus),
    supersedes=st.none() | intent_ids,
    confidence=st.floats(0, 1),
    source=sources,
    checks=st.lists(check_ids),
    created_at=times,
    updated_at=times,
)


TINY = make_intent(confidence=3.090453084861478e-268)


@given(first=intents, second=intents)
@example(first=TINY, second=TINY)
@example(first=make_intent(), second=make_intent(rationale="\x85", statement="a\u2028b"))
def test_any_intent_round_trips(
    tmp_path_factory: pytest.TempPathFactory, first: IntentAtom, second: IntentAtom
) -> None:
    path = tmp_path_factory.mktemp("rt") / "item.yaml"
    for item in (first, second):  # the second save merges over the first
        save_model(path, item)
        assert load_model(path, IntentAtom) == item


@pytest.mark.parametrize(
    "bad",
    ["INT-1", "INT-00001", "int-0001", "CHK-0001", "", "INT-0001\n", "../INT-0001", "INT-٠٠٠١"],
)
def test_invalid_intent_ids_rejected(bad: str) -> None:
    with pytest.raises(ValidationError):
        make_intent(id=bad)
    with pytest.raises(ValidationError):
        make_intent(supersedes=bad)


@pytest.mark.parametrize(
    "bad", [{"confidence": 1.1}, {"confidence": -0.1}, {"typo": 1}, {"created_at": "2026-01-01"}]
)
def test_invalid_fields_rejected(bad: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        make_intent(**bad)


@pytest.mark.parametrize("name", ["intent_example.yaml", "intent_superseding_example.yaml"])
def test_kit_examples_load(name: str) -> None:
    assert load_model(EXAMPLES / name, IntentAtom).id in {"INT-0001", "INT-0007"}


def test_comments_survive_resave(tmp_path: Path) -> None:
    path = tmp_path / "item.yaml"
    original = (EXAMPLES / "intent_example.yaml").read_text()
    path.write_text(
        "# top note\n"
        + original.replace("status: superseded", "status: superseded  # why").replace(
            "  speaker: user", "  # nested note\n  speaker: user"
        )
    )
    intent = load_model(path, IntentAtom)
    intent.status = IntentStatus.APPROVED
    save_model(path, intent)
    saved = path.read_text()
    assert "# top note" in saved
    assert re.search(r"^status: approved +# why$", saved, re.M)  # ruamel keeps the column
    assert "  # nested note" in saved
    assert load_model(path, IntentAtom) == intent


def test_unquoted_timestamp_keeps_its_instant(tmp_path: Path) -> None:
    path = tmp_path / "item.yaml"
    original = (EXAMPLES / "intent_example.yaml").read_text()
    path.write_text(original.replace('"2026-12-26T10:00:00+05:30"', "2026-12-26T10:00:00+05:30"))
    assert load_model(path, IntentAtom).created_at == datetime(2026, 12, 26, 4, 30, tzinfo=UTC)


@pytest.mark.parametrize("content", ["a: [", "- list", "", "id: INT-0001"])
def test_bad_files_name_the_path(tmp_path: Path, content: str) -> None:
    path = tmp_path / "broken.yaml"
    path.write_text(content)
    with pytest.raises(StoreError, match="broken.yaml"):
        load_model(path, IntentAtom)
