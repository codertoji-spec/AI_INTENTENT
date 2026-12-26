import pytest
from fastapi.testclient import TestClient

from app import app
from db import create_user, log_in


@pytest.mark.intent("INT-0007")
@pytest.mark.parametrize("role", ["visitor", "user", "admin"])
def test_only_admins_see_emails(role):
    client = TestClient(app)
    target = create_user("Target", "target@secret.example", "pw-12345")
    if role != "visitor":
        viewer = create_user("Viewer", "viewer@example.com", "pw-12345", is_admin=role == "admin")
        client.headers["X-Session"] = log_in(viewer, "pw-12345")
    for path in (f"/users/{target}", "/users?search=Target"):
        response = client.get(path)
        assert response.is_success
        assert ("target@secret.example" in response.text) == (role == "admin")
