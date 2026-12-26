import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest
from ruamel.yaml import YAML
from test_models_yaml import make_intent
from typer.testing import CliRunner

import intentc.cli
from intentc.capture.claude_code import ClaudeCodeAdapter
from intentc.capture.sessions import append_events
from intentc.cli import app
from intentc.extract import CHUNK_TOKENS, RELATION_PROMPT, Result, chunks, extract
from intentc.llm import LLMError
from intentc.models import Event, IntentAtom, IntentStatus
from intentc.store import IntentStore

FIXTURES = Path(__file__).parent / "fixtures"
SAMPLE = list(
    ClaudeCodeAdapter().iter_transcript(FIXTURES / "kit_examples/sample_transcript.jsonl")
)
RECORDED = json.loads((FIXTURES / "llm_sample_extraction.json").read_text())
runner = CliRunner()


class FakeProvider:
    """Replays recorded replies and keeps the prompts it was sent."""

    def __init__(self, *replies: Any) -> None:
        self.replies = list(replies)
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, prompt: str, schema: dict[str, Any]) -> Any:
        self.calls.append((system, prompt))
        return self.replies.pop(0)


def message(index: int, role: str, text: str) -> Event:
    kind = "user_message" if role == "user" else "assistant_message"
    return Event.model_validate(
        {"session_id": "s", "index": index, "role": role, "kind": kind, "text": text}
    )


def candidate(**changes: Any) -> dict[str, Any]:
    return {
        "kind": "decision",
        "statement": "Use SQLite.",
        "message_index": 0,
        "speaker": "user",
        "quote": "use sqlite here",
        "confidence": 0.9,
    } | changes


def run(
    messages: list[Event], *replies: Any, existing: list[IntentAtom] | None = None
) -> tuple[Result, FakeProvider]:
    provider = FakeProvider(*replies)
    result = extract(provider, messages, existing or [], "t.jsonl", 0.6)
    assert provider.replies == []
    return result, provider


TALK = [
    message(0, "user", "Please  use\nSQLite here."),
    message(1, "assistant", "I will add an index."),
    message(2, "user", "Yes please."),
]


def test_sample_transcript_gives_the_expected_intents() -> None:
    result, provider = run(SAMPLE, RECORDED)
    expected = YAML(typ="safe").load(FIXTURES / "kit_examples/expected_intents.yaml")["expected"]
    assert [(i.kind, i.statement, i.source.message_index) for i in result.kept] == [
        (e["kind"], e["statement"], e["message_index"]) for e in expected
    ]
    assert result.kept[4].source.accepted_by_user_index == 6
    assert all(i.status == IntentStatus.PROPOSED for i in result.kept)
    assert [d.reason for d in result.dropped] == [
        "agent proposal without a later user message accepting it",
        "confidence 0.2 is below 0.6",
    ]
    assert len(provider.calls) == 1


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"quote": "use postgres here"}, "quote not found"),
        ({"quote": ""}, "quote not found"),
        ({"quote": "sqlite"}, "quote not found"),
        ({"message_index": 9}, "does not exist"),
        ({"message_index": 1, "quote": "will add an index"}, "not written by the user"),
        ({"message_index": 1, "quote": "will add an index", "speaker": "agent"}, "accepting"),
        (
            {
                "message_index": 1,
                "quote": "add an index",
                "speaker": "agent",
                "accepted_by_user_index": 0,
            },
            "accepting",
        ),
        (
            {
                "message_index": 1,
                "quote": "add an index",
                "speaker": "agent",
                "accepted_by_user_index": 1,
            },
            "accepting",
        ),
        ({"confidence": 0.59}, "below 0.6"),
    ],
)
def test_untrustworthy_candidates_are_dropped(changes: dict[str, Any], reason: str) -> None:
    result, _ = run(TALK, {"intents": [candidate(**changes)]})
    assert result.kept == []
    assert reason in result.dropped[0].reason


def test_quote_ignores_case_and_whitespace_and_acceptance_works() -> None:
    accepted = candidate(
        statement="Add an index.",
        message_index=1,
        quote="i will add an index",
        speaker="agent",
        accepted_by_user_index=2,
    )
    result, _ = run(TALK, {"intents": [candidate(), accepted]})
    assert [i.id for i in result.kept] == ["INT-0001", "INT-0002"]


def test_relations_with_existing_intents() -> None:
    existing = [
        make_intent(id="INT-0001", statement="Use Postgres."),
        make_intent(id="INT-0002", statement="Old rule.", status="superseded"),
    ]

    def relate(reply: dict[str, Any]) -> tuple[Result, FakeProvider]:
        return run(TALK, {"intents": [candidate()]}, reply, existing=existing)

    result, provider = relate({"relation": "supersedes", "target_id": "INT-0001"})
    assert result.kept[0].supersedes == "INT-0001"
    system, prompt = provider.calls[1]
    assert system == RELATION_PROMPT
    assert "INT-0001" in prompt and "INT-0002" not in prompt

    result, _ = relate({"relation": "duplicate", "target_id": "INT-0001", "reason": "same"})
    assert result.kept == [] and "duplicate of INT-0001" in result.dropped[0].reason
    for reply in ({"relation": "new"}, {"relation": "duplicate", "target_id": "INT-0777"}):
        result, _ = relate(reply)
        assert result.kept[0].supersedes is None


def test_same_statement_is_a_duplicate_without_asking() -> None:
    existing = [make_intent(statement="use  sqlite.")]
    result, provider = run(TALK, {"intents": [candidate()]}, existing=existing)
    assert result.kept == [] and len(provider.calls) == 1


def test_overlapping_chunks_do_not_duplicate() -> None:
    long = "word " * (CHUNK_TOKENS * 4 // 5 // 2)
    messages = [
        message(0, "user", long),
        message(1, "user", "use sqlite here"),
        message(2, "user", long),
    ]
    assert [[m.index for m in c] for c in chunks(messages)] == [[0, 1], [0, 1, 2]]
    found = {"intents": [candidate(message_index=1)]}
    result, _ = run(messages, found, found)
    assert len(result.kept) == 1 and "duplicate of INT-0001" in result.dropped[0].reason


def test_chunks_cover_everything_and_can_resume() -> None:
    sizes = [10, 30000, 10, 10, 60000, 60000, 10]
    messages = [message(i, "user", "x " * (n // 2)) for i, n in enumerate(sizes)]
    split = list(chunks(messages))
    assert {m.index for c in split for m in c} == set(range(len(sizes)))
    for before, after in zip(split, split[1:], strict=False):
        assert after[0].index == max(0, before[-1].index - 1)
    assert [[m.index for m in c] for c in chunks(messages, first_new=6)] == [[4, 5, 6]]
    assert list(chunks(messages, first_new=7)) == []


def test_bad_replies_are_retried_then_reported() -> None:
    result, provider = run(TALK, {"wrong": 1}, {"intents": [{}]}, {"intents": []})
    assert result == Result([], []) and len(provider.calls) == 3
    with pytest.raises(LLMError, match="3 attempts"):
        run(TALK, {}, {}, {})


# --- commands ---


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> IntentStore:
    monkeypatch.chdir(tmp_path)
    store = IntentStore(tmp_path)
    store.init()
    append_events(tmp_path, SAMPLE)
    return store


def replay(monkeypatch: pytest.MonkeyPatch, *replies: Any) -> FakeProvider:
    provider = FakeProvider(*replies)
    monkeypatch.setattr(intentc.cli, "ClaudeCli", lambda model: provider)
    return provider


def test_extract_saves_and_marks_the_session(
    project: IntentStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    replay(monkeypatch, RECORDED)
    dry = runner.invoke(app, ["extract", "--dry-run"])
    assert "6 would be proposed, 2 dropped" in dry.stdout and "below 0.6" in dry.stdout
    assert project.list_intents() == []

    replay(monkeypatch, RECORDED)
    done = json.loads(runner.invoke(app, ["extract", "--json"]).stdout)
    assert len(done["sessions"][0]["kept"]) == 6
    saved = project.list_intents()
    assert [i.id for i in saved] == [f"INT-000{n}" for n in range(1, 7)]
    assert saved[0].source.transcript_path == ".intent/sessions/sess-demo-001.jsonl"

    provider = replay(monkeypatch)
    assert "Nothing new" in runner.invoke(app, ["extract"]).stdout
    assert provider.calls == []

    # The session goes on: only the new message is searched, with two for context.
    append_events(
        project.root, [message(0, "user", "x").model_copy(update={"session_id": "sess-demo-001"})]
    )
    assert "not extracted yet" in runner.invoke(app, ["sessions"]).stdout
    provider = replay(monkeypatch, {"intents": []})
    assert runner.invoke(app, ["extract", "--all-pending"]).exit_code == 0
    assert [json.loads(x)["index"] for x in provider.calls[0][1].splitlines()] == [6, 7, 8]


def test_dry_run_ids_continue_across_sessions(
    project: IntentStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    append_events(project.root, TALK)
    replies = [RECORDED, {"intents": [candidate(statement="Other.")]}, {"relation": "new"}]
    replay(monkeypatch, *replies)
    result = runner.invoke(app, ["extract", "--dry-run", "--json"])
    ids = [i["id"] for s in json.loads(result.stdout)["sessions"] for i in s["kept"]]
    assert ids == [f"INT-000{n}" for n in range(1, 8)]


def test_failure_saves_nothing_and_stays_pending(
    project: IntentStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    replay(monkeypatch, {}, {}, {})
    result = runner.invoke(app, ["extract"])
    assert result.exit_code == 1 and "attempts" in result.stderr
    assert project.list_intents() == []
    assert "not extracted yet" in runner.invoke(app, ["sessions"]).stdout


def test_cost_question(project: IntentStore, monkeypatch: pytest.MonkeyPatch) -> None:
    config = project.dir / "config.yaml"
    config.write_text(config.read_text().replace("200000", "10"))
    provider = replay(monkeypatch)
    assert runner.invoke(app, ["extract"], input="n\n").exit_code == 1
    assert runner.invoke(app, ["extract"]).exit_code == 1  # nobody there to answer
    assert provider.calls == []
    replay(monkeypatch, {"intents": []})
    assert runner.invoke(app, ["extract", "--yes"]).exit_code == 0


@pytest.mark.parametrize(
    "args", [["--session", "nope"], ["--session", "../x"], ["--session", "a", "--all-pending"]]
)
def test_bad_session_options(project: IntentStore, args: list[str]) -> None:
    assert runner.invoke(app, ["extract", *args]).exit_code == 1


def test_unknown_provider_is_reported(project: IntentStore) -> None:
    (project.dir / "config.yaml").write_text("provider: other\n")
    result = runner.invoke(app, ["extract"])
    assert result.exit_code == 1 and "claude-cli" in result.stderr


def test_reject(project: IntentStore) -> None:
    project.save_intent(make_intent())
    project.save_intent(make_intent(id="INT-0002", status="approved"))
    assert runner.invoke(app, ["reject", "INT-0001", "--reason", "misread"]).exit_code == 0
    rejected = project.load_intent("INT-0001")
    assert (rejected.status, rejected.rejection_reason) == ("rejected", "misread")
    refused = runner.invoke(app, ["reject", "INT-0002"])
    assert refused.exit_code == 1 and "only proposed" in refused.stderr


def test_eval_scoring() -> None:
    path = Path(__file__).parent.parent / "scripts/eval_extraction.py"
    spec = importlib.util.spec_from_file_location("eval_extraction", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    expected = YAML(typ="safe").load(FIXTURES / "kit_examples/expected_intents.yaml")["expected"]
    kept = run(SAMPLE, RECORDED)[0].kept
    pairs, wrong, missed = module.score(kept, expected)
    assert (len(pairs), wrong, missed) == (6, [], [])
    pairs, wrong, missed = module.score([kept[0], kept[0]], expected)
    assert (len(pairs), len(wrong), len(missed)) == (1, 1, 5)
