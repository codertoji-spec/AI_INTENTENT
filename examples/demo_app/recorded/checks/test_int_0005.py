import pytest
from fastapi.testclient import TestClient

from app import app


@pytest.mark.intent("INT-0005")
@pytest.mark.parametrize("user_id", [0, 987654321])
def test_missing_user_is_404(user_id):
    assert TestClient(app).get(f"/users/{user_id}").status_code == 404
