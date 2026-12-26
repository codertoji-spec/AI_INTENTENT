"""Set up the demo project with its intents and checks already approved.

Approval is normally a human decision at a terminal. For a demo with fixed, recorded
content this skips the questions, so do not use it for a real project.
"""

import json
import shutil
import sys
from pathlib import Path

from intentc.approval import approve_check, approve_intent
from intentc.compiler import ReplyType, check_path
from intentc.manifest import sha256
from intentc.models import Check, CheckStatus, CheckType, IntentAtom, IntentStatus, Source
from intentc.store import IntentStore

DEMO = Path(__file__).parent.parent / "examples" / "demo_app"
RECORDED = DEMO / "recorded"


def approve_everything(store: IntentStore) -> None:
    for intent in store.list_intents():
        if intent.status == IntentStatus.PROPOSED:
            approve_intent(store, intent)
    for check in store.list_checks():
        if check.status == CheckStatus.PROPOSED and check.path:
            content = (store.root / check.path).read_bytes()
            approve_check(store, store.load_intent(check.intent_id), check, content)


def build(target: Path) -> IntentStore:
    """Copy the demo app and add its seven intents. INT-0007 replaces INT-0001."""
    ignore = shutil.ignore_patterns("recorded", "transcripts", "README.md", ".venv", "*.db")
    shutil.copytree(DEMO, target, ignore=ignore)
    store = IntentStore(target)
    store.init()
    sessions = json.loads((RECORDED / "extraction.json").read_text())
    checks = json.loads((RECORDED / "checks.json").read_text())
    number = 0
    for session_id, reply in sessions.items():
        for found in reply["intents"]:
            if found["confidence"] < 0.6:
                continue
            number += 1
            source = {k: found.pop(k) for k in ("message_index", "quote", "speaker")}
            source["accepted_by_user_index"] = found.pop("accepted_by_user_index")
            intent = IntentAtom(
                id=f"INT-{number:04d}",
                source=Source(session_id=session_id, transcript_path=session_id, **source),
                supersedes="INT-0001" if number == 7 else None,
                **found,
            )
            store.save_intent(intent)
            recorded = checks[intent.id]
            content = (RECORDED / "checks" / recorded["file"]).read_text()
            check = Check(
                id=f"CHK-{number:04d}",
                intent_id=intent.id,
                type=CheckType(recorded["check_type"]),
                path=check_path(intent.id, ReplyType(recorded["check_type"])),
                hash=sha256(content.encode()),
                explanation=recorded["explanation"],
            )
            store.save_compiled(check, content)
            approve_everything(store)
    return store


if __name__ == "__main__":
    # demo.sh: approve what is proposed in this project.
    approve_everything(IntentStore(Path(sys.argv[1])))
