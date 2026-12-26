import pytest


def test_operational_headers_and_readiness(workspace):
    if workspace.name != "novelclaw":
        pytest.skip("NovelClaw operational contract only")
    response = workspace.client.get("/readyz", headers={"X-Request-ID": "release-check-01"})
    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert response.json()["checks"]["database"] == "ok"
    assert response.headers["X-Request-ID"] == "release-check-01"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "SAMEORIGIN"
    assert response.headers["Referrer-Policy"] == "same-origin"


def test_invalid_request_id_is_replaced(workspace):
    if workspace.name != "novelclaw":
        pytest.skip("NovelClaw operational contract only")
    response = workspace.client.get("/healthz", headers={"X-Request-ID": "bad\r\nvalue"})
    assert response.status_code == 200
    generated = response.headers["X-Request-ID"]
    assert generated.startswith("req-")
    assert "\r" not in generated and "\n" not in generated
