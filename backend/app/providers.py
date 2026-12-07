"""Tenant-scoped discovery from administrator-selected public job boards."""
import html
import os
import re
from html.parser import HTMLParser
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from .auth import current_user
from .db import get_db
from .operations import Provider, utcnow

router = APIRouter()
FEEDS = {
    "Greenhouse": "https://boards-api.greenhouse.io/v1/boards/{}/jobs?content=true",
    "Lever": "https://api.lever.co/v0/postings/{}?mode=json&limit=100&skip={offset}",
    "Ashby": "https://api.ashbyhq.com/posting-api/job-board/{}?includeCompensation=true",
}
MANUAL = ("LinkedIn", "Indeed", "Naukri", "Foundit", "Instahyre", "Cutshort", "Wellfound",
          "Hirist", "Internshala", "Glassdoor", "Company careers")
SLUG = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,99}$"
MAX_BYTES = 8 * 1024 * 1024


class BoardConfig(BaseModel):
    board: str = Field(pattern=SLUG)


class Plain(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def plain(raw):
    parser = Plain()
    parser.feed(html.unescape(str(raw or "")))
    return " ".join(" ".join(parser.parts).split())[:30000]


def normalize(name, board, item):
    if name == "Greenhouse":
        title, body, url = item["title"], item.get("content"), item["absolute_url"]
        location = (item.get("location") or {}).get("name")
    elif name == "Lever":
        title, body, url = item["text"], item.get("descriptionPlain"), item["hostedUrl"]
        location = (item.get("categories") or {}).get("location")
    else:
        if not item.get("isListed", True):
            return None
        title, body, url = item["title"], item.get("descriptionPlain"), item["jobUrl"]
        location = item.get("location")
    if urlsplit(url).scheme != "https" or not urlsplit(url).hostname:
        return None
    return {"title": title, "company": item.get("companyName") or board,
            "description": plain(body), "url": url, "location": location or ""}


def fetch_board(name, board, client):
    import json
    if name not in FEEDS or not re.fullmatch(SLUG, board):
        raise ValueError("Unsupported feed configuration")
    jobs = []
    for offset in range(0, 1000, 100):
        url = FEEDS[name].format(board, offset=offset)
        with client.stream("GET", url, follow_redirects=False) as response:
            response.raise_for_status()
            buffer = bytearray()
            for chunk in response.iter_bytes(chunk_size=65536):
                buffer.extend(chunk)
                if len(buffer) > MAX_BYTES:
                    raise ValueError("Feed exceeds size limit")
        payload = json.loads(buffer)
        page = payload if name == "Lever" else payload["jobs"]
        if not isinstance(page, list):
            raise ValueError("Invalid provider response")
        for item in page[:1000]:
            job = normalize(name, board, item)
            if job and job["description"]:
                jobs.append(job)
        if name != "Lever" or len(page) < 100:
            break
    return jobs


def sync(db, user_id, name):
    from .schemas import JobInput
    from .services import import_job
    provider = db.scalar(select(Provider).where(Provider.user_id == user_id, Provider.name == name))
    if provider is None or name not in FEEDS:
        raise ValueError("Configure a supported job board first")
    try:
        if os.getenv("MCP_URL"):
            from .mcp_client import discover
            jobs = discover(name, provider.board)
        else:
            with httpx.Client(timeout=15, trust_env=False) as client:
                jobs = fetch_board(name, provider.board, client)
        with db.begin_nested():
            for data in jobs:
                import_job(db, user_id, JobInput(**data), source=name)
        provider.last_sync, provider.error = utcnow(), None
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        provider.error = "Sync failed. Check the board identifier and provider availability."
        raise ValueError(provider.error) from exc
    return len(jobs)


@router.get("/providers")
def providers(user=Depends(current_user), db=Depends(get_db)):
    rows = {p.name: p for p in db.scalars(select(Provider).where(Provider.user_id == user.id))}
    return [{"name": name, "capability": ("Authorized discovery only" if name in rows else
            "Not configured") if name in FEEDS else "Manual application only",
            "supports_feed": name in FEEDS, "board": rows[name].board if name in rows else None,
            "last_sync": rows[name].last_sync if name in rows else None,
            "error": rows[name].error if name in rows else None} for name in (*FEEDS, *MANUAL)]


@router.put("/providers/{name}")
def configure(name: str, config: BoardConfig, user=Depends(current_user), db=Depends(get_db)):
    if name not in FEEDS:
        raise HTTPException(400, "This provider supports manual import")
    row = db.scalar(select(Provider).where(Provider.user_id == user.id, Provider.name == name))
    if row is None:
        row = Provider(user_id=user.id, name=name)
        db.add(row)
    row.board, row.last_sync, row.error = config.board, None, None
    db.commit()
    return {"board": config.board}


@router.post("/providers/{name}/sync")
def sync_now(name: str, user=Depends(current_user), db=Depends(get_db)):
    try:
        count = sync(db, user.id, name)
    except ValueError as exc:
        db.commit()
        raise HTTPException(400, str(exc)) from exc
    db.commit()
    return {"processed": count}
