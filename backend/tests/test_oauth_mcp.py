import json
from urllib.parse import parse_qs,urlsplit
import httpx
import pytest
from test_models_providers_mcp import env
from app import oauth_mcp as oauth


def test_encrypted_vault_is_owner_and_provider_bound(monkeypatch):
    monkeypatch.setenv("MCP_OAUTH_VAULT_KEY","synthetic-test-installation-secret-123456")
    encrypted=oauth.seal({"access_token":"fake-test-value"},1,"Youth4work")
    assert "fake-test-value" not in encrypted
    assert oauth.unseal(encrypted,1,"Youth4work")["access_token"]=="fake-test-value"
    with pytest.raises(ValueError):
        oauth.unseal(encrypted,2,"Youth4work")
    with pytest.raises(ValueError):
        oauth.unseal(encrypted,1,"Himalayas")


def test_oauth_discovery_and_pkce(monkeypatch):
    monkeypatch.setenv("JOBPILOT_PUBLIC_ORIGIN","https://workspace.example.org")
    root="https://api.headcountlabs.com"
    def handle(req):
        if req.url.path=="/.well-known/oauth-protected-resource/mcp":
            return httpx.Response(200,json={"resource":root+"/mcp","authorization_servers":[root]})
        if req.url.path=="/.well-known/oauth-authorization-server":
            return httpx.Response(200,json={"issuer":root,"authorization_endpoint":root+"/oauth/authorize",
                "token_endpoint":root+"/api/oauth/token","registration_endpoint":root+"/api/oauth/register",
                "code_challenge_methods_supported":["S256"]})
        if req.url.path=="/api/oauth/register":
            payload=json.loads(req.content)
            assert payload["token_endpoint_auth_method"]=="none"
            assert payload["scope"]=="jobs:read"
            return httpx.Response(201,json={"client_id":"synthetic-client","token_endpoint_auth_method":"none"})
        return httpx.Response(404)
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        url,state,data=oauth.begin_authorization("Headcount Labs",client)
    query=parse_qs(urlsplit(url).query)
    assert query["state"]==[state]
    assert query["code_challenge_method"]==["S256"]
    assert query["code_challenge"][0]!=data["verifier"]
    assert query["resource"]==[root+"/mcp"]
    assert query["scope"]==["jobs:read"]


def test_reject_untrusted_urls_and_invalid_tokens():
    for value in ("http://api.headcountlabs.com/mcp","https://headcountlabs.com.evil.test/mcp",
                  "https://127.0.0.1/mcp","https://api.headcountlabs.com@evil.test/mcp"):
        with pytest.raises(ValueError):
            oauth.vendor_url("Headcount Labs",value)
    with pytest.raises(ValueError):
        oauth.token_result({"access_token":"invalid token","token_type":"Bearer"})
    old={"refresh_token":"previous"}
    assert oauth.token_result({"access_token":"synthetic","token_type":"Bearer","expires_in":3600},old)["refresh_token"]=="previous"
    assert oauth.token_result({"access_token":"synthetic","token_type":"Bearer","refresh_token":"rotated"})["refresh_token"]=="rotated"


def test_browser_callback_and_single_use(env,monkeypatch):
    from sqlalchemy import select
    from app.operations import OAuthConnection
    from test_models_providers_mcp import login
    client,sessions,password=env
    login(client,password)
    monkeypatch.setenv("JOBPILOT_PUBLIC_ORIGIN","https://testserver")
    monkeypatch.setattr(oauth,"begin_authorization",lambda name,client: (
        "https://api.headcountlabs.com/oauth/authorize","a"*32,{"resource":"https://api.headcountlabs.com/mcp",
        "issuer":"https://api.headcountlabs.com","client_id":"synthetic","token_endpoint":"https://api.headcountlabs.com/api/oauth/token",
        "scope":"jobs:read","redirect_uri":"https://testserver/api/oauth/callback/Headcount%20Labs","verifier":"synthetic-verifier"}))
    monkeypatch.setattr(oauth,"read_json",lambda *args,**kwargs: {"access_token":"synthetic-access","refresh_token":"synthetic-refresh","token_type":"Bearer","expires_in":3600})
    assert client.post("/api/oauth/Headcount%20Labs/start").status_code==200
    path="/api/oauth/callback/Headcount%20Labs?state="+("a"*32)+"&code=synthetic"
    bad=client.get(path.replace("a"*32,"b"*32),follow_redirects=False)
    assert bad.status_code==400
    good=client.get(path,follow_redirects=False)
    assert good.status_code==303,good.text
    assert good.headers["location"]=="/providers?oauth=connected"
    assert client.get(path,follow_redirects=False).status_code==400
    with sessions() as db:
        row=db.scalar(select(OAuthConnection))
        assert row.status=="authorized"
        assert row.state_hash is None
        assert "synthetic-access" not in row.encrypted_data
    assert "Headcount Labs" in client.get("/api/automation").json()["rules"]["providers"]
    assert client.post("/api/providers/Headcount%20Labs/disconnect").status_code==200
    with sessions() as db:
        assert db.scalar(select(OAuthConnection)) is None


def test_himalayas_prefers_cimd_over_loopback_registration(monkeypatch):
    monkeypatch.setenv("JOBPILOT_PUBLIC_ORIGIN","https://workspace.example.org")
    root="https://mcp.himalayas.app"
    def handle(req):
        assert req.method=="GET", "Remote web clients must not attempt loopback DCR"
        if req.url.path=="/.well-known/oauth-protected-resource/mcp":
            return httpx.Response(200,json={"resource":root+"/mcp","authorization_servers":[root]})
        if req.url.path=="/.well-known/oauth-authorization-server":
            return httpx.Response(200,json={"issuer":root,"authorization_endpoint":root+"/authorize",
                "token_endpoint":root+"/token","registration_endpoint":root+"/register",
                "code_challenge_methods_supported":["S256"],"client_id_metadata_document_supported":True})
        return httpx.Response(404)
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        url,state,data=oauth.begin_authorization("Himalayas",client)
    assert parse_qs(urlsplit(url).query)["client_id"]==["https://workspace.example.org/api/oauth/client/Himalayas"]
    assert data["redirect_uri"]=="https://workspace.example.org/api/oauth/callback/Himalayas"


def test_oauth_error_reports_http_status_without_remote_body():
    with httpx.Client(transport=httpx.MockTransport(lambda request:httpx.Response(400,json={"error":"private data"}))) as client:
        with pytest.raises(ValueError,match="HTTP 400") as error:
            oauth.read_json(client,"POST","https://mcp.himalayas.app/register",json={})
    assert "private data" not in str(error.value)
