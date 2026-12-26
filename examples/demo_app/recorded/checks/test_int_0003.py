import pytest
from hypothesis import given, settings, strategies as st

from db import create_user, search_users

names = st.text("abcXYZéÑ", min_size=1, max_size=8)


@pytest.mark.intent("INT-0003")
@settings(max_examples=25, deadline=None)
@given(name=names)
def test_search_ignores_case(name):
    user_id = create_user(name, "x@example.com", "pw-12345")
    assert user_id in [user["id"] for user in search_users(name.swapcase())]
