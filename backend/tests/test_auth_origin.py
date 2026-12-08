import pytest
from fastapi import HTTPException
from starlette.requests import Request
from app.auth import _same_origin


def request(origin, host="internal:8080", site="same-origin", forwarded=None):
    headers = [(b"host", host.encode()), (b"sec-fetch-site", site.encode())]
    if origin is not None:
        headers.append((b"origin", origin.encode()))
    if forwarded:
        headers.append((b"x-forwarded-host", forwarded.encode()))
    return Request({"type": "http", "method": "POST", "path": "/api/auth/login", "headers": headers})


def test_explicit_proxy_origin(monkeypatch):
    monkeypatch.setenv("JOBPILOT_PUBLIC_ORIGIN", "https://jobpilot.example.org")
    _same_origin(request("https://jobpilot.example.org"))
    _same_origin(request("https://jobpilot.example.org:443"))
    for wrong in ("https://other.example.org", "http://jobpilot.example.org",
                  "https://jobpilot.example.org:8443", "null", "https://jobpilot.example.org/path"):
        with pytest.raises(HTTPException) as e:
            _same_origin(request(wrong, forwarded="jobpilot.example.org"))
        assert e.value.status_code == 403
    with pytest.raises(HTTPException):
        _same_origin(request("https://jobpilot.example.org", site="cross-site"))


def test_default_local_and_spoofed_forwarded_host(monkeypatch):
    monkeypatch.delenv("JOBPILOT_PUBLIC_ORIGIN", raising=False)
    _same_origin(request("http://localhost:8080", host="localhost:8080"))
    with pytest.raises(HTTPException):
        _same_origin(request("https://attacker.example.org", forwarded="attacker.example.org"))
