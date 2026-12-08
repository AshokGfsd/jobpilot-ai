import json
import pytest
from fastapi import HTTPException
from app import browser_bridge
from app.browser_bridge_protocol import canonical_job_url, page_for_url, parse_selection, selection_function


def test_direct_job_url_only():
    canonical = "https://www.linkedin.com/jobs/view/123456789/"
    assert canonical_job_url(canonical+"?trk=feed") == canonical
    assert canonical_job_url("https://linkedin.com/jobs/view/react-developer-123456789") == canonical
    for url in ["https://linkedin.com.evil.test/jobs/view/1", "http://linkedin.com/jobs/view/1",
                "https://linkedin.com/jobs/search/?currentJobId=1",
                "https://www.linkedin.com:444/jobs/view/1", "https://a@linkedin.com/jobs/view/1",
                "https://www.linkedin.com/messaging/", "file:///jobs/view/1"]:
        with pytest.raises(ValueError):
            canonical_job_url(url)


def test_only_matching_tab():
    url = "https://www.linkedin.com/jobs/view/123/"
    pages = {"structuredContent":{"pages":[{"id":1,"url":"https://mail.example/"},
                                          {"id":7,"url":url+"?trk=feed"}]}}
    assert page_for_url(pages,url) == 7
    pages["structuredContent"]["pages"].append({"id":9,"url":url})
    with pytest.raises(ValueError):
        page_for_url(pages,url)


def test_selection_only_and_bounded():
    text = "Develop and maintain React applications. " * 5
    message = "Script ran on page and returned:\n" + chr(96)*3 + "json\n" + json.dumps({"description":text}) + "\n" + chr(96)*3
    assert parse_selection({"structuredContent":{"message":message}}) == text.strip()
    with pytest.raises(ValueError):
        parse_selection({"structuredContent":{"message":"Unexpected"}})
    script = selection_function("https://www.linkedin.com/jobs/view/123/")
    assert 'window.getSelection()' in script
    assert 'const expected = "123"' in script
    assert "document.cookie" not in script
    assert "fetch(" not in script


def test_unconfigured_is_disabled(monkeypatch):
    monkeypatch.delenv("BROWSER_BRIDGE_TOKEN",raising=False)
    assert browser_bridge.status(None) == {"configured":False,"available":False,"connected":False}
    with pytest.raises(HTTPException) as error:
        browser_bridge.bridge_request("connect")
    assert error.value.status_code == 409


def test_invalid_owner():
    class Other:
        name = "Other"
    with pytest.raises(HTTPException) as error:
        browser_bridge.owner(Other())
    assert error.value.status_code == 403
