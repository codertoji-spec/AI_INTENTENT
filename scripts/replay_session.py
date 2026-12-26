"""Send a saved conversation through `intentc hook`, as Claude Code would. For the demo."""

import json
import subprocess
import sys

for line in open(sys.argv[1], encoding="utf-8"):
    entry = json.loads(line)
    content = entry["message"]["content"]
    if entry["type"] == "user":
        event, payload = "UserPromptSubmit", {"prompt": content}
    else:
        event, payload = "Stop", {"last_assistant_message": content[0]["text"]}
    payload["session_id"] = entry["sessionId"]
    subprocess.run(["intentc", "hook", event], input=json.dumps(payload).encode(), check=True)
