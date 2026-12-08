"""Authenticated workspace API for the narrow local browser bridge."""
import json
import os
import socket
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .auth import current_user
from .browser_bridge_protocol import MAX_PACKET, SOCKET_PATH, TOKEN_PATTERN, canonical_job_url

router = APIRouter(prefix="/browser-bridge")


def owner(user=Depends(current_user)):
    if user.name != "Owner":
        raise HTTPException(403, "The desktop browser belongs to the workspace owner")
    return user


def token():
    value = os.getenv("BROWSER_BRIDGE_TOKEN", "")
    return value if TOKEN_PATTERN.fullmatch(value) else None


def bridge_request(action, **fields):
    secret = token()
    if not secret:
        raise HTTPException(409, "Run scripts/setup-browser.sh on the desktop machine first")
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(90 if action != "status" else 3)
            client.connect(SOCKET_PATH)
            client.sendall(json.dumps({"token":secret,"action":action,**fields}).encode() + b"\n")
            with client.makefile("rb") as reader:
                raw = reader.readline(MAX_PACKET + 1)
        if not raw or len(raw) > MAX_PACKET or not raw.endswith(b"\n"):
            raise ValueError("Invalid bridge response")
        data = json.loads(raw)
        if not isinstance(data,dict):
            raise ValueError("Invalid bridge response")
    except (OSError, ValueError):
        raise HTTPException(503, "Desktop bridge is unavailable. Run scripts/setup-browser.sh or restart the bridge.") from None
    if data.get("ok") is not True:
        raise HTTPException(409, str(data.get("error","Browser operation failed"))[:200])
    return data


class Capture(BaseModel):
    url: str = Field(min_length=1,max_length=2048)
    confirm: Literal[True]


@router.get("")
def status(_user=Depends(owner)):
    if not token():
        return {"configured":False,"available":False,"connected":False}
    try:
        result = bridge_request("status")
    except HTTPException:
        return {"configured":True,"available":False,"connected":False}
    return {"configured":True,"available":True,"connected":result.get("connected") is True}


@router.post("/connect")
def connect(_user=Depends(owner)):
    result = bridge_request("connect")
    return {"connected":result.get("connected") is True}


@router.post("/disconnect")
def disconnect(_user=Depends(owner)):
    bridge_request("disconnect")
    return {"connected":False}


@router.post("/capture")
def capture(body: Capture, _user=Depends(owner)):
    url = canonical_job_url(body.url)
    result = bridge_request("capture",url=url,confirm=True)
    description = result.get("description")
    if result.get("url") != url or not isinstance(description,str) or not 80 <= len(description) <= 30000:
        raise HTTPException(502, "Invalid browser selection")
    return {"url":url,"description":description}
