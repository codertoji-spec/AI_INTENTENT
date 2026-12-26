import pytest
from fastapi.testclient import TestClient

from app import app


@pytest.mark.intent("INT-0001")
def test_no_response_contains_the_email():
    client = TestClient(app)
    user = {"name": "Mia", "email": "mia@secret.example", "password": "pw-12345"}
    created = client.post("/users", json=user)
    one = client.get(f"/users/{created.json()['id']}")
    found = client.get("/users", params={"search": "Mia"})
    for response in (created, one, found):
        assert response.is_success
        assert "mia@secret.example" not in response.text
