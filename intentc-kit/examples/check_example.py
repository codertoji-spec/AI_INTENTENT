# .intent/checks/test_int_0001.py (generated, approved, protected)
import pytest
from hypothesis import given, strategies as st
from fastapi.testclient import TestClient
from src.app import app, create_user

client = TestClient(app)
users = st.builds(dict, name=st.text(min_size=1, max_size=30),
                  email=st.emails(), password=st.text(min_size=8, max_size=30))

@pytest.mark.intent("INT-0001")
@given(user=users)
def test_no_email_in_any_user_response(user):
    created = create_user(**user)
    for path in (f"/users/{created.id}", f"/users?search={user['name'][:3]}"):
        assert user["email"] not in client.get(path).text
