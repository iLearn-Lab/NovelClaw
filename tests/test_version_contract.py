def test_novelclaw_version_and_runtime_contract(workspace):
    if workspace.name != "novelclaw":
        import pytest

        pytest.skip("NovelClaw version contract only")

    headers = {"Authorization": "Bearer test-agent-token"}
    response = workspace.client.get("/api/v1/version", headers=headers)
    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is True
    assert payload["product"] == "NovelClaw"
    assert payload["version"] == "2.1.0"
    assert payload["api_version"] == "v1"
    assert "captain-fleet" in payload["capabilities"]
    assert payload["contract"]["fleet_plan"] == "/api/v1/fleet/plan"

    health = workspace.client.get("/api/v1/health", headers=headers)
    assert health.status_code == 200
    assert health.json()["version"] == payload["version"]
