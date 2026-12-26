"""File storage for intents and checks under .intent/."""

import re
from pathlib import Path

from intentc.models import CHECK_ID_PATTERN, INTENT_ID_PATTERN, Check, Config, IntentAtom
from intentc.paths import INTENT_DIR, StoreError
from intentc.runner import CONFTEST
from intentc.yamlio import M, atomic_write, load_model, save_model

SUBDIRS = ("intents", "checks", "receipts", "sessions")
MAX_ID = 9999

DEFAULT_CONFIG = """\
# intentc configuration

# claude-cli uses your Claude Code login.
provider: claude-cli
# null means the provider's default model.
model: null

extraction:
  # Candidates below this confidence are discarded.
  min_confidence: 0.6

# Ask before sending more than this many tokens to the provider.
cost_warning_tokens: 200000

# The coding agent may not modify these.
protected_paths:
  - ".intent/checks"
  - ".intent/intents"
  - ".intent/manifest.lock"

ci:
  # Whether `intentc verify --ci` also fails for intents without an approved check.
  fail_on_unverified: false
"""

DEFAULT_GITIGNORE = "sessions/\nintentc.log\n"


class IntentStore:
    """Reads and writes the .intent/ folder of one project."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.dir = root / INTENT_DIR
        self.intents_dir = self.dir / "intents"
        self.checks_dir = self.dir / "checks"

    def init(self, force: bool = False) -> list[Path]:
        """Create .intent/ and return the files written.

        Safe to repeat. force rewrites config.yaml and .gitignore with the
        defaults; intents and checks are never touched.
        """
        for name in SUBDIRS:
            (self.dir / name).mkdir(parents=True, exist_ok=True)
        written = []
        for name, text in (("config.yaml", DEFAULT_CONFIG), (".gitignore", DEFAULT_GITIGNORE)):
            path = self.dir / name
            if force or not path.exists():
                atomic_write(path, text)
                written.append(path)
        return written

    def load_config(self) -> Config:
        return load_model(self.dir / "config.yaml", Config)

    def next_intent_id(self) -> str:
        return _next_id(self.intents_dir, "INT", INTENT_ID_PATTERN)

    def next_check_id(self) -> str:
        return _next_id(self.checks_dir, "CHK", CHECK_ID_PATTERN)

    def intent_path(self, intent_id: str) -> Path:
        return _item_path(self.intents_dir, intent_id, INTENT_ID_PATTERN)

    def check_path(self, check_id: str) -> Path:
        return _item_path(self.checks_dir, check_id, CHECK_ID_PATTERN)

    def checks_for(self, intent_id: str) -> list[Check]:
        # Not intent.checks: that lists only what a human approved.
        return [c for c in self.list_checks() if c.intent_id == intent_id]

    def save_intent(self, intent: IntentAtom) -> Path:
        path = self.intent_path(intent.id)
        save_model(path, intent)
        return path

    def load_intent(self, intent_id: str) -> IntentAtom:
        return _load(self.intents_dir, intent_id, INTENT_ID_PATTERN, IntentAtom)

    def list_intents(self) -> list[IntentAtom]:
        return [self.load_intent(i) for i in _ids(self.intents_dir, INTENT_ID_PATTERN)]

    def save_check(self, check: Check) -> Path:
        path = self.check_path(check.id)
        save_model(path, check)
        return path

    def save_compiled(self, check: Check, content: str) -> None:
        """Save a generated check with its file, replacing its previous version."""
        conftest = self.checks_dir / "conftest.py"
        if not conftest.exists() or conftest.read_text("utf-8") != CONFTEST:
            atomic_write(conftest, CONFTEST)
        if (
            self.check_path(check.id).exists()
            and (old_file := self.load_check(check.id).path)
            and old_file != check.path
        ):
            (self.root / old_file).unlink(missing_ok=True)
        if check.path:
            atomic_write(self.root / check.path, content)
        self.save_check(check)

    def load_check(self, check_id: str) -> Check:
        return _load(self.checks_dir, check_id, CHECK_ID_PATTERN, Check)

    def list_checks(self) -> list[Check]:
        return [self.load_check(i) for i in _ids(self.checks_dir, CHECK_ID_PATTERN)]


def _ids(folder: Path, pattern: str) -> list[str]:
    # Other files live here too (generated tests, semgrep rules), so match strictly.
    return sorted(p.stem for p in folder.glob("*.yaml") if re.fullmatch(pattern, p.stem))


def _next_id(folder: Path, prefix: str, pattern: str) -> str:
    """One past the highest id in use; gaps are never refilled."""
    ids = _ids(folder, pattern)
    number = int(ids[-1].removeprefix(f"{prefix}-")) + 1 if ids else 1
    if number > MAX_ID:
        raise StoreError(f"No {prefix} ids left: {prefix}-{MAX_ID} is already used")
    return f"{prefix}-{number:04d}"


def _item_path(folder: Path, item_id: str, pattern: str) -> Path:
    if not re.fullmatch(pattern, item_id):
        raise StoreError(f"Invalid id {item_id!r}: expected something like INT-0001 or CHK-0001")
    return folder / f"{item_id}.yaml"


def _load(folder: Path, item_id: str, pattern: str, model: type[M]) -> M:
    path = _item_path(folder, item_id, pattern)
    if not path.exists():
        raise StoreError(f"{item_id} not found")
    item = load_model(path, model)
    found = getattr(item, "id", None)
    if found != item_id:
        raise StoreError(f"{path} contains id {found}, expected {item_id}")
    return item
