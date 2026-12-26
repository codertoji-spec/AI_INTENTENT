"""Remove secrets from text before it is stored or sent to an LLM."""

import math
import re
from collections import Counter

_NAME = r"(?:password|passwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key)[\w-]*"
_NEW = r"(?!\[REDACTED)"  # leave already redacted values alone

# Order matters: specific token formats first, so their label wins.
# Where a pattern has a "keep" group, that part (the key name) stays readable.
_PATTERNS = [
    (
        "private_key",
        r"-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----.*?"
        r"(?:-----END [A-Z ]*PRIVATE KEY(?: BLOCK)?-----|\Z)",
    ),
    ("sk_key", r"\b[sr]k[-_](?=[\w-]*\d)[\w-]{16,}"),
    ("github_token", r"\b(?:gh[pousr]_|github_pat_)\w{20,}"),
    ("aws_key", r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    ("slack_token", r"\bxox[a-z]-[\w-]{10,}"),
    ("jwt", r"\beyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]*"),
    ("bearer", r"(?P<keep>\b[Bb]earer\s+)(?=\S*\d)[\w.~+/=-]{16,}"),
    ("url_password", r"(?P<keep>://[^\s:/@]*:)" + _NEW + r"[^\s/@]+(?=@)"),
    # NAME=value on its own line, as in .env files. Plain numbers and booleans are kept.
    (
        "env",
        r"(?m)(?P<keep>^[ \t]*(?:export[ \t]+)?[A-Z][A-Z0-9_]+=)"
        r"(?!(?:\d{1,6}|(?i:true|false))?[ \t]*$)" + _NEW + r"[^\n]+",
    ),
    # Secret-looking names anywhere: quoted value, name=value, name: value1, --name value.
    ("secret", rf"(?i)(?P<keep>{_NAME}[\"']?\s*[:=]\s*[\"']){_NEW}[^\"'\n]{{4,}}"),
    ("secret", rf"(?i)(?P<keep>{_NAME}=){_NEW}[^\s\"'`()\[\]{{}},;]{{6,}}+(?![(\[])"),
    (
        "secret",
        rf"(?i)(?P<keep>{_NAME}:[ \t]*)(?=\S*\d){_NEW}[^\s\"'`()\[\]{{}},;]{{6,}}+(?![(\[])",
    ),
    ("secret", rf"(?i)(?P<keep>--[\w-]*{_NAME}[ \t]+)(?!-){_NEW}[^\s\"'`]{{6,}}"),
]
_COMPILED = [(label, re.compile(pattern, re.DOTALL)) for label, pattern in _PATTERNS]
# shortcut: "/" is excluded so file paths survive; unnamed base64 secrets with "/" can slip by.
_LONG_TOKEN = re.compile(r"(?<![\w+=-])[\w+=-]{32,}")


def redact(text: str) -> str:
    """Replace secrets with [REDACTED:type]. Running it twice changes nothing."""
    lowered = text.lower()
    named = any(word in lowered for word in ("passw", "secret", "token", "key"))
    for label, pattern in _COMPILED:
        if label == "secret" and not named:
            continue  # these patterns are slow on large files
        keep = r"\g<keep>" if "keep" in pattern.groupindex else ""
        text = pattern.sub(f"{keep}[REDACTED:{label}]", text)
    return _LONG_TOKEN.sub(_redact_random, text)


def _redact_random(match: re.Match[str]) -> str:
    """Redact strings that look random; keep identifiers, UUIDs and hex hashes."""
    token = match.group()
    mixed = re.search("[a-z]", token) and re.search("[A-Z]", token)
    if not mixed or len(re.findall("[0-9]", token)) < 3:
        return token
    counts = Counter(token).values()
    entropy = -sum(n / len(token) * math.log2(n / len(token)) for n in counts)
    return "[REDACTED:high_entropy]" if entropy >= 4.0 else token
