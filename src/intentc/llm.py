"""Calls to an LLM. Every reply is validated against a pydantic model."""

import json
import shutil
import subprocess
import tempfile
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel, ValidationError

M = TypeVar("M", bound=BaseModel)

MAX_RETRIES = 2
TIMEOUT_SECONDS = 300


class LLMError(Exception):
    """The LLM could not be used, or kept giving unusable replies."""


class BadReply(Exception):
    """One unusable reply; asking again may help."""


class Provider(Protocol):
    def complete(self, system: str, prompt: str, schema: dict[str, Any]) -> Any:
        """Return the reply as parsed JSON. Raises BadReply or LLMError."""


def ask(provider: Provider, system: str, prompt: str, reply: type[M]) -> M:
    """Get a reply that fits the model, retrying bad ones."""
    problem: Exception | None = None
    for _ in range(1 + MAX_RETRIES):
        try:
            data = provider.complete(system, prompt, reply.model_json_schema())
            return reply.model_validate(data)
        except (BadReply, ValidationError) as exc:
            problem = exc
    raise LLMError(f"No usable reply after {1 + MAX_RETRIES} attempts: {problem}")


class ClaudeCli:
    """Uses the developer's own Claude Code login through `claude -p`."""

    def __init__(self, model: str | None = None) -> None:
        self.model = model

    def complete(self, system: str, prompt: str, schema: dict[str, Any]) -> Any:
        executable = shutil.which("claude")
        if executable is None:
            raise LLMError("`claude` was not found. Install Claude Code, then run `claude` once.")
        command = [
            executable,
            "-p",
            # Not --bare, which ignores the claude.ai login. Safe mode keeps the login but
            # turns hooks off, so intentc never records its own calls.
            "--safe-mode",
            "--no-session-persistence",
            "--tools",
            "",  # the prompt contains untrusted text, so the model gets no tools
            "--output-format",
            "json",
            "--system-prompt",
            system,
            "--json-schema",
            json.dumps(schema),
        ]
        if self.model:
            command += ["--model", self.model]
        try:
            # An empty folder keeps the user's project out of the model's context.
            with tempfile.TemporaryDirectory() as folder:
                done = subprocess.run(
                    command,
                    input=prompt,
                    capture_output=True,
                    encoding="utf-8",
                    timeout=TIMEOUT_SECONDS,
                    cwd=folder,
                )
        except subprocess.TimeoutExpired as exc:
            raise LLMError(f"`claude -p` gave no answer in {TIMEOUT_SECONDS} seconds") from exc
        return _structured_output(done)


def _structured_output(done: subprocess.CompletedProcess[str]) -> Any:
    try:
        reply = json.loads(done.stdout)
        failed = done.returncode != 0 or reply.get("is_error")
        message = reply.get("result")
    except (ValueError, AttributeError):
        raise LLMError(
            f"`claude -p` failed (exit {done.returncode}): {(done.stderr or done.stdout)[:500]}"
        ) from None
    if failed:
        raise LLMError(f"`claude -p` failed: {message}")
    if "structured_output" not in reply:
        raise BadReply("the reply had no structured output")
    return reply["structured_output"]
