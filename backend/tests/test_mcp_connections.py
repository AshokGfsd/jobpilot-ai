"""Connection lifecycle and scheduling checks using existing authenticated fixtures."""
from test_models_providers_mcp import env, login


def test_public_connect_disconnect_persists(env, monkeypatch):
    client, _, password = env
    login(client, password)
    monkeypatch.setenv("YOUTH4WORK_MCP_ENABLED","1")
    response = client.post("/api/providers/Youth4work/connect")
    assert response.status_code == 200
    listing = {x["name"]:x for x in client.get("/api/providers").json()}
    assert listing["Youth4work"]["connection_state"] == "awaiting_sync"
    cfg = client.get("/api/automation").json()["rules"]
    assert "Youth4work" in cfg["providers"]
    assert cfg["actions"] == ["discovery"]
    assert client.post("/api/providers/Youth4work/disconnect").status_code == 200
    assert client.post("/api/automation/start-online-discovery").status_code == 200
    listing = {x["name"]:x for x in client.get("/api/providers").json()}
    assert listing["Youth4work"]["connection_state"] == "disconnected"
    assert "Youth4work" not in client.get("/api/automation").json()["rules"]["providers"]


def test_restricted_connector_never_enabled(env):
    client, _, password = env
    login(client,password)
    response = client.post("/api/providers/Indeed/connect")
    assert response.status_code == 409
    assert "Claude" in response.json()["detail"]
