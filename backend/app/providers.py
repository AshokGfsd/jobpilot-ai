"""Tenant-scoped discovery from administrator-selected public job boards."""
import html
import os
import re
from html.parser import HTMLParser
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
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
    board: str = Field(min_length=1, max_length=120)

    @field_validator("board")
    @classmethod
    def board_list(cls, value):
        boards = list(dict.fromkeys(part.strip() for part in value.split(",")))
        if len(boards) > 10 or any(not re.fullmatch(SLUG, board) for board in boards):
            raise ValueError("Enter up to ten comma-separated public board slugs (120 characters total)")
        return ",".join(boards)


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
    if not isinstance(item, dict):
        return None
    if name == "Greenhouse":
        title, body, url = item.get("title"), item.get("content"), item.get("absolute_url")
        loc = item.get("location")
        location = loc.get("name") if isinstance(loc, dict) else loc if isinstance(loc, str) else None
    elif name == "Lever":
        title = item.get("text")
        body = next((v for v in (item.get("descriptionPlain"), item.get("description"), item.get("descriptionHtml"))
                     if isinstance(v, str) and v), "")
        url = item.get("hostedUrl")
        cats = item.get("categories")
        location = cats.get("location") if isinstance(cats, dict) else None
    elif name == "Ashby":
        if not item.get("isListed", True):
            return None
        title = item.get("title")
        body = next((v for v in (item.get("descriptionPlain"), item.get("descriptionHtml"), item.get("description"))
                     if isinstance(v, str) and v), "")
        url = item.get("jobUrl")
        loc = item.get("location")
        location = loc.get("name") if isinstance(loc, dict) else loc if isinstance(loc, str) else None
    else:
        return None
    if not isinstance(title, str) or not isinstance(url, str):
        return None
    if len(url) > 2048 or any(c.isspace() or ord(c) < 32 for c in url) or "\\" in url:
        return None
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        return None
    clean_title = title.strip()[:300]
    company = item.get("companyName")
    clean_company = (company if isinstance(company, str) and company.strip() else str(board or "")).strip()[:300]
    clean_location = (location if isinstance(location, str) else "").strip()[:300]
    if not clean_title or not clean_company:
        return None
    details = {"provider_board": board}
    for key in ("id", "updated_at", "createdAt", "publishedAt", "employmentType", "workplaceType", "isRemote"):
        if type(item.get(key)) in (str, int, bool):
            details[key] = item[key]
    if "id" in details:
        details["external_job_id"] = str(details["id"])
    if isinstance(item.get("publishedAt"), str):
        details["posted_at"] = item["publishedAt"]
    if isinstance(item.get("employmentType"), str):
        details["employment_type"] = item["employmentType"]
    if isinstance(item.get("workplaceType"), str):
        details["work_mode"] = item["workplaceType"]
    if item.get("isRemote") is True:
        details["work_mode"] = "Remote"
    return {"title": clean_title, "company": clean_company,
            "description": plain(body if isinstance(body, str) else ""), "url": url, "location": clean_location,
            "details": details}


def fetch_board(name, board, client):
    import json
    if name not in FEEDS or not re.fullmatch(SLUG, board):
        raise ValueError("Unsupported feed configuration")
    jobs = []
    for offset in range(0, 1000, 100):
        url = FEEDS[name].format(board, offset=offset)
        with client.stream("GET", url, follow_redirects=False) as response:
            if 300 <= response.status_code < 400:
                raise ValueError("Redirects are not permitted")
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
        jobs, failed_boards = [], []
        successful_boards = 0
        for board in BoardConfig(board=provider.board).board.split(","):
            try:
                if os.getenv("MCP_URL"):
                    from .mcp_client import discover
                    postings = discover(name, board)
                else:
                    with httpx.Client(timeout=15, trust_env=False) as client:
                        postings = fetch_board(name, board, client)
                jobs.extend(postings)
                successful_boards += 1
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                failed_boards.append(board)
        if failed_boards and not successful_boards:
            raise ValueError("No board could be synchronized")
        with db.begin_nested():
            for data in jobs:
                import_job(db, user_id, JobInput(**data), source=name)
        provider.last_sync = utcnow()
        provider.error = ("Some boards failed: " + ", ".join(failed_boards))[:200] if failed_boards else None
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
