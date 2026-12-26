import pytest

from intentc.redact import redact

# Built from pieces so that secret scanners do not flag this file.
RANDOM = "aZ3kP9xQ7mL2vB8nT4wR6yU1sD5fG0hJ"
PEM = "-----BEGIN RSA PRIVATE " + "KEY-----\nMIIabc\ndef\n"


@pytest.mark.parametrize(
    ("text", "secret", "label"),
    [
        ("use sk-" + "ant-api03-" + RANDOM, RANDOM, "sk_key"),
        ("gh" + "p_" + RANDOM + "abcd", RANDOM, "github_token"),
        ("id AKIA" + "IOSFODNN7EXAMPLE ok", "IOSFODNN7", "aws_key"),
        ("xox" + "b-123456789012-abcdef", "123456789012", "slack_token"),
        ("Authorization: Bearer abc123def456ghi789", "abc123def456", "bearer"),
        (PEM + "-----END RSA PRIVATE " + "KEY-----", "MIIabc", "private_key"),
        (PEM, "MIIabc", "private_key"),  # cut off before END
        ("postgres://bob:hunter2@db/x", "hunter2", "url_password"),
        ("a\nexport DATABASE_HOST=internal.corp\nb", "internal.corp", "env"),
        ("LONG_NUMBER=1234567890", "1234567890", "env"),
        ('{"password": "hunter2"}', "hunter2", "secret"),
        ("db_password = 'correct horse'", "correct horse", "secret"),
        ("curl -d token=abcdefgh", "abcdefgh", "secret"),
        ("password: hunter2x", "hunter2x", "secret"),
        ("deploy --api-key abcdefgh", "abcdefgh", "secret"),
        ("value " + RANDOM, RANDOM, "high_entropy"),
    ],
)
def test_secrets_are_removed(text: str, secret: str, label: str) -> None:
    result = redact(text)
    assert secret not in result
    assert f"[REDACTED:{label}]" in result
    assert redact(result) == result


@pytest.mark.parametrize(
    "text",
    [
        "Never return the user's email in the response, it's private.",
        "Passwords must always be hashed, never stored as plain text.",
        "The token: a string the client sends. password: required",
        "commit eda1eeb6eb32c5bf911b10d51c51a1b6caa840e8",
        "id 550e8400-e29b-41d4-a716-446655440000",
        "/Users/someone/Projects/App2/src/Components/Users/UserProfilePage3.tsx",
        "test_any_intent_round_trips_with_a_really_long_name",
        "AbstractSingletonProxyFactoryBeanProviderImplementation",
        "MAX_USERS=100\nDEBUG=true",
        "password = hash_password(raw)",
        "Use sk-learn-style-estimators-everywhere",
        "a bearer of good news, bearer authentication",
        "see https://example.com:8080/path",
    ],
)
def test_normal_text_is_kept(text: str) -> None:
    assert redact(text) == text
