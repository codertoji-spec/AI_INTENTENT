import pytest

from db import connect, create_user


@pytest.mark.intent("INT-0004")
def test_password_is_not_in_the_database():
    create_user("Mia", "mia@example.com", "correct-horse-battery")
    with connect() as db:
        dump = "\n".join(db.iterdump())
    assert "Mia" in dump
    assert "correct-horse-battery" not in dump
