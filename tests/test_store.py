import os
from pathlib import Path

import pytest
from ruamel.yaml import YAML
from test_models_yaml import make_intent

from intentc.log import get_logger
from intentc.models import Check, CheckType
from intentc.paths import StoreError, find_root
from intentc.store import IntentStore
from intentc.yamlio import atomic_write


@pytest.fixture
def store(tmp_path: Path) -> IntentStore:
    store = IntentStore(tmp_path)
    store.init()
    return store


def make_check(check_id: str) -> Check:
    return Check(id=check_id, intent_id="INT-0001", type=CheckType.PYTEST)


def test_init_creates_tree_and_config(store: IntentStore) -> None:
    for name in ("intents", "checks", "receipts", "sessions"):
        assert (store.dir / name).is_dir()
    assert (store.dir / ".gitignore").read_text().split() == ["sessions/", "intentc.log"]
    assert YAML(typ="safe").load(store.dir / "config.yaml") == {
        "provider": "claude-cli",
        "model": None,
        "extraction": {"min_confidence": 0.6},
        "cost_warning_tokens": 200000,
        "protected_paths": [".intent/checks", ".intent/intents", ".intent/manifest.lock"],
        "ci": {"fail_on_unverified": False},
    }


def test_init_is_idempotent_and_force_only_resets_config(store: IntentStore) -> None:
    config = store.dir / "config.yaml"
    default = config.read_text()
    config.write_text("provider: anthropic-api\n")
    store.save_intent(make_intent())

    assert store.init() == []
    assert config.read_text() == "provider: anthropic-api\n"

    store.init(force=True)
    assert config.read_text() == default
    assert store.load_intent("INT-0001") == make_intent(
        created_at=store.load_intent("INT-0001").created_at,
        updated_at=store.load_intent("INT-0001").updated_at,
    )


def test_ids_continue_after_the_highest(store: IntentStore) -> None:
    assert store.next_intent_id() == "INT-0001"
    assert store.next_check_id() == "CHK-0001"
    for intent_id in ("INT-0001", "INT-0003"):
        store.save_intent(make_intent(id=intent_id))
    assert store.next_intent_id() == "INT-0004"
    store.save_intent(make_intent(id="INT-9999"))
    with pytest.raises(StoreError, match="No INT ids left"):
        store.next_intent_id()


def test_checks_ignore_generated_files(store: IntentStore) -> None:
    (store.checks_dir / "int_0001.semgrep.yaml").write_text("rules: []\n")
    (store.checks_dir / "test_int_0001.py").write_text("")
    check = make_check("CHK-0002")
    store.save_check(check)
    assert store.list_checks() == [check]
    assert store.next_check_id() == "CHK-0003"


def test_list_is_sorted(store: IntentStore) -> None:
    for intent_id in ("INT-0002", "INT-0010", "INT-0001"):
        store.save_intent(make_intent(id=intent_id))
    assert [i.id for i in store.list_intents()] == ["INT-0001", "INT-0002", "INT-0010"]


def test_load_errors(store: IntentStore) -> None:
    with pytest.raises(StoreError, match="not found"):
        store.load_intent("INT-0042")
    with pytest.raises(StoreError, match="Invalid id"):
        store.load_intent("../config")
    path = store.save_intent(make_intent())
    path.rename(path.with_name("INT-0002.yaml"))
    with pytest.raises(StoreError, match="expected INT-0002"):
        store.load_intent("INT-0002")


def test_find_root(store: IntentStore, tmp_path: Path) -> None:
    nested = tmp_path / "a" / "b"
    nested.mkdir(parents=True)
    assert find_root(nested) == tmp_path.resolve()


def test_failed_write_keeps_old_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "f.yaml"
    atomic_write(path, "old")

    def fail(*args: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError, match="disk full"):
        atomic_write(path, "new")
    assert path.read_text() == "old"
    assert list(tmp_path.iterdir()) == [path]


def test_logger_follows_the_project(tmp_path: Path) -> None:
    for name in ("one", "two"):
        IntentStore(tmp_path / name).init()
        get_logger(tmp_path / name).info("hello %s", name)
        get_logger(tmp_path / name).info("again")
    one, two = ((tmp_path / n / ".intent/intentc.log").read_text() for n in ("one", "two"))
    assert "hello one" in one and "two" not in one
    assert "hello two" in two and len(two.splitlines()) == 2
