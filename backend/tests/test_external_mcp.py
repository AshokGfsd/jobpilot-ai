import pytest
from app.external_mcp import SOURCES, PUBLIC, connection, search_arguments, normalize_row, rows_from, canonical_url, is_enabled


def test_catalog_and_restricted_access(monkeypatch):
    assert len(SOURCES) == 12
    assert len(PUBLIC) == 6
    monkeypatch.setenv("INDEED_MCP_ENABLED","1")
    assert not is_enabled("Indeed")
    with pytest.raises(ValueError,match="Claude"):
        connection("Indeed")
    monkeypatch.setenv("LINKEDIN_MCP_ENABLED","1")
    monkeypatch.delenv("LINKEDIN_MCP_PERMISSION_REF",raising=False)
    with pytest.raises(ValueError,match="permission"):
        connection("LinkedIn")


def test_schema_filter_and_reject_unknown_required_fields():
    search = {"roles":["React developer"],"locations":["Chennai"]}
    schema = {"type":"object","properties":{"query":{"type":"string"},"city":{"type":"string"}},"required":["query"],"additionalProperties":False}
    assert search_arguments("Youth4work","search_jobs",schema,search) == {"query":"React developer","city":"Chennai"}
    schema["properties"]["write_action"] = {"type":"boolean"}
    schema["required"].append("write_action")
    with pytest.raises(ValueError):
        search_arguments("Youth4work","search_jobs",schema,search)
    with pytest.raises(ValueError):
        search_arguments("Workable","search_jobs",{"type":"object","properties":{"unknown":{"type":"string"}}},search)


def test_safe_normalization():
    row = {"title":"React developer","company":{"name":"Example"},"job_url":"https://example.org/jobs/1?utm_source=mail&jobId=1"}
    item = normalize_row("Workable",row)
    assert item["company"] == "Example"
    assert item["url"] == "https://example.org/jobs/1?jobId=1"
    assert item["details"]["description_is_excerpt"] is True
    assert normalize_row("Workable",{**row,"job_url":"javascript:alert(1)"}) is None
    assert normalize_row("Workable",{**row,"company":None}) is None
    assert rows_from({"result":{"jobs":[row]}}) == [row]
    with pytest.raises(ValueError):
        rows_from({"error":{"message":"unauthorized"},"jobs":[]})
    assert canonical_url("https://example.org/job?jk=abc&trk=test") == "https://example.org/job?jk=abc"


def test_key_and_private_endpoint(monkeypatch):
    monkeypatch.setenv("THEIRSTACK_MCP_ENABLED","1")
    monkeypatch.setenv("THEIRSTACK_API_KEY","synthetic-key")
    assert connection("TheirStack")[1]["Authorization"] == "Bearer synthetic-key"
    monkeypatch.setenv("FOUNDIT_MCP_ENABLED","1")
    monkeypatch.setenv("FOUNDIT_MCP_PERMISSION_REF","synthetic permission record")
    monkeypatch.setenv("FOUNDIT_MCP_TOKEN","x"*32)
    monkeypatch.setenv("FOUNDIT_MCP_URL","http://example.org/mcp")
    with pytest.raises(ValueError):
        connection("Foundit")
    monkeypatch.setenv("FOUNDIT_MCP_URL","https://example.org/mcp")
    assert connection("Foundit")[0] == "https://example.org/mcp"


def test_linkedin_docker_endpoint_is_exact_and_permission_gated(monkeypatch):
    monkeypatch.setenv("LINKEDIN_MCP_ENABLED","1")
    monkeypatch.setenv("LINKEDIN_MCP_DOCKER","1")
    monkeypatch.setenv("LINKEDIN_MCP_PERMISSION_REF","synthetic-authorization")
    monkeypatch.setenv("LINKEDIN_MCP_TOKEN","x"*32)
    monkeypatch.setenv("LINKEDIN_MCP_URL","http://linkedin-mcp:8080/mcp")
    assert connection("LinkedIn")[0] == "http://linkedin-mcp:8080/mcp"
    monkeypatch.setenv("LINKEDIN_MCP_URL","http://evil.example/mcp")
    with pytest.raises(ValueError):
        connection("LinkedIn")
    monkeypatch.setenv("LINKEDIN_MCP_URL","http://linkedin-mcp:8080/mcp")
    monkeypatch.setenv("LINKEDIN_MCP_DOCKER","0")
    with pytest.raises(ValueError):
        connection("LinkedIn")


def test_linkedin_bounded_search_schema():
    schema={"type":"object","properties":{"keywords":{"type":"string"},"location":{"type":"string"},
        "max_pages":{"type":"integer","minimum":1,"maximum":10}},"required":["keywords"],"additionalProperties":False}
    assert search_arguments("LinkedIn","search_jobs",schema,{"roles":["React developer"],"locations":["Chennai"]}) == {
        "keywords":"React developer","location":"Chennai","max_pages":1}
