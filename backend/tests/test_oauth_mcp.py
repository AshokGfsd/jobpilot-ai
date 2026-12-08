import json
from urllib.parse import parse_qs,urlsplit
import httpx
import pytest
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
