from fastapi.testclient import TestClient as Client
from aitest.main import app


def test_health_and_directory_validation():
    client = Client(app)
    assert client.get("/health").json() == {"status": "ok"}
    resp = client.post(
        "/api/generate",
        files={"file": ("sample.yaml", b"example")},
        data={"output_dir": "../unrelated"},
    )
    assert resp.status_code == 400
