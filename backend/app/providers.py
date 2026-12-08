"""Tenant-scoped discovery from administrator-selected public job boards."""
import html
import os
import re
from html.parser import HTMLParser
from datetime import timedelta, timezone
from urllib.parse import urlsplit, urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from .auth import current_user
from .db import get_db
from .operations import Provider, utcnow
from .online_jobs import ONLINE, available, fetch_online, search_terms, refresh_jobicy_status
from .external_mcp import SOURCES, status as mcp_status, search_mcp, AuthorizationRejected
from .oauth_mcp import OAUTH, account_state, has_account, account_connection, forget_account, expire_account, ready as oauth_ready

router = APIRouter()
FEEDS = {
    "Greenhouse": "https://boards-api.greenhouse.io/v1/boards/{}/jobs?content=true",
    "Lever": "https://api.lever.co/v0/postings/{}?mode=json&limit=100&skip={offset}",
    "Ashby": "https://api.ashbyhq.com/posting-api/job-board/{}?includeCompensation=true",
    "Remotive": "https://remotive.com/api/remote-jobs",
    "Adzuna": "https://api.adzuna.com/v1/api/jobs/{}/search/1",
    "Jobicy": "https://jobicy.com/api/jobs",
    "Jooble": "https://jooble.org/api/",
    "Google Jobs": "https://serpapi.com/search.json",
}
FEEDS.update({name: source[0] for name, source in SOURCES.items()})
MANUAL = ("Instahyre", "Cutshort", "Wellfound",
          "Hirist", "Internshala", "Glassdoor", "Company careers")
SLUG = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,99}$"
MAX_BYTES = 8 * 1024 * 1024


def enabled(name):
    if name in ONLINE:
        return available(name)
    if name == "Remotive":
        return os.getenv("REMOTIVE_ENABLED") == "1"
    if name == "Adzuna":
        return os.getenv("ADZUNA_ENABLED") == "1" and bool(os.getenv("ADZUNA_APP_ID")) and bool(os.getenv("ADZUNA_APP_KEY"))
    return name in FEEDS


def validate_board(name, board):
    if name not in FEEDS or not re.fullmatch(SLUG, board):
        raise ValueError("Unsupported feed configuration")
    if name in ONLINE and board != "profile":
        raise ValueError("Use profile for automatic online search")
    if name == "Remotive" and board != "software-dev":
        raise ValueError("Use the software-dev category for Remotive")
    if name == "Adzuna" and board not in {"in", "gb", "us", "au", "ca", "de", "fr", "nl", "sg", "za", "nz", "br", "mx", "es", "it", "at", "pl", "ch", "be"}:
        raise ValueError("Use a supported Adzuna country code")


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
    elif name == "Remotive":
        title, body, url = item.get("title"), item.get("description"), item.get("url")
        location = item.get("candidate_required_location")
        if not isinstance(url, str):
            return None
    elif name == "Adzuna":
        title, body, url = item.get("title"), item.get("description"), item.get("redirect_url")
        loc = item.get("location")
        location = loc.get("display_name") if isinstance(loc, dict) else None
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
    if name == "Remotive" and parsed.hostname not in {"remotive.com", "www.remotive.com"}:
        return None
    clean_title = title.strip()[:300]
    company = item.get("companyName")
    if name == "Remotive":
        company = item.get("company_name")
    elif name == "Adzuna":
        company = item.get("company", {}).get("display_name") if isinstance(item.get("company"), dict) else None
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
    if name == "Remotive":
        details.update(work_mode="Remote", posted_at=item.get("publication_date"),
                       salary_text=item.get("salary"), employment_type=item.get("job_type"),
                       location_restriction=location, attribution="Remotive")
    if name == "Adzuna":
        details.update(posted_at=item.get("created"), employment_type=item.get("contract_time"),
                       contract_type=item.get("contract_type"), description_is_excerpt=True,
                       attribution="Adzuna")
        # Predicted salary must not be presented as a confirmed employer offer.
        if item.get("salary_is_predicted") in (0, "0"):
            details["salary_text"] = "Salary range supplied by source; verify currency and period at listing"
    details = {k: v for k, v in details.items() if v is not None}
    return {"title": clean_title, "company": clean_company,
            "description": plain(body if isinstance(body, str) else ""), "url": parsed._replace(fragment="").geturl(), "location": clean_location,
            "details": details}


def fetch_board(name, board, client, search=None):
    import json
    validate_board(name, board)
    if not enabled(name):
        raise ValueError("Provider is not enabled by the administrator")
    if name in SOURCES:
        return search_mcp(name, search)
    if name in ONLINE:
        return fetch_online(name, client, search)
    jobs = []
    for offset in range(0, 1000, 100):
        url = FEEDS[name].format(board, offset=offset)
        if name == "Remotive":
            url += "?" + urlencode({"category": board, "limit": 1000})
        elif name == "Adzuna":
            url += "?" + urlencode({"app_id": os.environ["ADZUNA_APP_ID"], "app_key": os.environ["ADZUNA_APP_KEY"],
                                    "results_per_page": 50, "what": os.getenv("ADZUNA_SEARCH", "software developer")[:120],
                                    "content-type": "application/json"})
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
        page = payload if name == "Lever" else payload["results"] if name == "Adzuna" else payload["jobs"]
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
    from .services import import_job, lock_user, refresh_feed_presence
    from .models import Job
    lock_user(db, user_id)
    provider = db.scalar(select(Provider).where(Provider.user_id == user_id, Provider.name == name))
    if provider is not None and provider.board == "disconnected":
        return 0
    if provider is None or not (enabled(name) or has_account(db,user_id,name)):
        raise ValueError("Configure a supported job board first")
    if name in {"Remotive", "Adzuna", *ONLINE} and provider.last_sync:
        last = provider.last_sync.replace(tzinfo=timezone.utc) if provider.last_sync.tzinfo is None else provider.last_sync
        if utcnow() - last < timedelta(hours=6):
            return 0
    search = None
    if name in ONLINE:
        from .services import latest_profile
        from .automation import rule_for
        profile, rule = latest_profile(db, user_id), rule_for(db, user_id)
        search = search_terms(profile.data if profile else {}, rule.rules if rule else {})
    try:
        jobs, failed_boards, completed = [], [], {}
        successful_boards = 0
        for board in BoardConfig(board=provider.board).board.split(","):
            try:
                if name in SOURCES:
                    authorized = account_connection(user_id,name) if name in OAUTH else None
                    try:
                        postings = search_mcp(name, search, authorized=authorized)
                    except AuthorizationRejected:
                        if authorized:
                            expire_account(user_id,name,authorized[1]["Authorization"])
                        raise ValueError("Provider rejected the connection; sign in again") from None
                elif os.getenv("MCP_URL"):
                    from .mcp_client import discover
                    postings = discover(name, board, search) if search else discover(name, board)
                else:
                    with httpx.Client(timeout=15, trust_env=False) as client:
                        postings = fetch_board(name, board, client, search) if search else fetch_board(name, board, client)
                jobs.extend(postings)
                completed[board] = postings
                successful_boards += 1
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                if name in SOURCES:
                    raise ValueError(str(exc)[:200]) from None
                failed_boards.append(board)
        if failed_boards and not successful_boards:
            raise ValueError("No board could be synchronized")
        with db.begin_nested():
            for board, postings in completed.items():
                seen = set()
                for data in postings:
                    row = import_job(db, user_id, JobInput(**data), source=name)
                    seen.add(row.id)
                if name in {"Greenhouse", "Lever", "Ashby", "Remotive"}:
                    refresh_feed_presence(db, user_id, name, board, seen)
        status_error = False
        if name == "Jobicy":
            try:
                with db.begin_nested():
                    with httpx.Client(timeout=15, trust_env=False) as client:
                        refresh_jobicy_status(db, user_id, client)
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                status_error = True
        provider.last_sync = utcnow()
        provider.error = ("Some boards failed: " + ", ".join(failed_boards))[:200] if failed_boards else "Jobicy status check unavailable; verify original listings" if status_error else None
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        provider.error = str(exc)[:200] if name in SOURCES and isinstance(exc,ValueError) else "Sync failed. Check the board identifier and provider availability."
        raise ValueError(provider.error) from None
    return len(jobs)


@router.get("/providers")
def providers(user=Depends(current_user), db=Depends(get_db)):
    rows = {p.name: p for p in db.scalars(select(Provider).where(Provider.user_id == user.id))}
    return [{"name": name, **(mcp_status(name) if name in SOURCES else {}),
            "oauth_supported": name in OAUTH, "oauth_ready": name in OAUTH and oauth_ready(),
            "oauth_state": account_state(db,user.id,name),
            "connection_state": ("blocked" if not (enabled(name) or has_account(db,user.id,name)) else "disconnected" if name not in rows or rows[name].board == "disconnected" else "error" if rows[name].error else "connected" if rows[name].last_sync else "awaiting_sync"), "capability": (("Authorized discovery only" if name in rows else
            "Not configured") if enabled(name) else ("Manual application only" if name in {"LinkedIn","Indeed","Naukri","Foundit"} else "Administrator opt-in required")) if name in FEEDS else "Manual application only",
            "supports_feed": enabled(name) or has_account(db,user.id,name), "board": rows[name].board if name in rows and rows[name].board != "disconnected" else None,
            "last_sync": rows[name].last_sync if name in rows else None,
            "error": rows[name].error if name in rows else None} for name in (*FEEDS, *MANUAL)]


@router.post("/providers/{name}/connect")
def connect_source(name: str, user=Depends(current_user), db=Depends(get_db)):
    from .automation import ensure_rule, Rules, queue
    if name not in SOURCES:
        raise HTTPException(404, "Unknown MCP source")
    if not (enabled(name) or has_account(db,user.id,name)):
        raise HTTPException(409, mcp_status(name)["mcp_status"])
    rule = ensure_rule(db, user.id)
    if rule.state in ("paused", "emergency-stop"):
        raise HTTPException(409, "Resume automation explicitly before connecting a source")
    row = db.scalar(select(Provider).where(Provider.user_id == user.id, Provider.name == name))
    if row is None:
        row = Provider(user_id=user.id, name=name, board="profile")
        db.add(row)
    elif row.board == "disconnected":
        row.board = "profile"
        row.error = None
    cfg = Rules(**rule.rules)
    cfg.providers = list(dict.fromkeys([*cfg.providers, name]))
    if rule.state == "stopped":
        cfg.actions = ["discovery"]
        cfg.mode = "approval"
        rule.state = "running"
        rule.next_run = utcnow() + timedelta(hours=cfg.interval_hours)
    elif "discovery" not in cfg.actions:
        cfg.actions = [*cfg.actions, "discovery"]
    rule.rules = cfg.model_dump()
    run = queue(db, user.id, "discovery")
    db.commit()
    return {"state":"awaiting_sync" if not row.last_sync else "configured", "run_id":run.id}


@router.post("/providers/{name}/connect-public")
def connect_public(name: str, user=Depends(current_user), db=Depends(get_db)):
    from .automation import ensure_rule
    if name not in OAUTH or SOURCES[name][1] != "public" or not enabled(name):
        raise HTTPException(409,"Public connection unavailable")
    rule=ensure_rule(db,user.id)
    if rule.state in ("paused","emergency-stop"):
        raise HTTPException(409,"Resume automation explicitly before connecting a source")
    forget_account(db,user.id,name)
    db.flush()
    row=db.scalar(select(Provider).where(Provider.user_id==user.id,Provider.name==name))
    if row:
        row.last_sync=None
    return connect_source(name,user,db)


@router.post("/providers/{name}/disconnect")
def disconnect_source(name: str, user=Depends(current_user), db=Depends(get_db)):
    from .automation import ensure_rule, Rules
    if name not in SOURCES:
        raise HTTPException(404, "Unknown MCP source")
    rule = ensure_rule(db, user.id)
    row = db.scalar(select(Provider).where(Provider.user_id == user.id, Provider.name == name))
    if row is None:
        row = Provider(user_id=user.id, name=name, board="disconnected")
        db.add(row)
    else:
        row.board = "disconnected"
        row.error = None
    cfg = Rules(**rule.rules)
    cfg.providers = [n for n in cfg.providers if n != name]
    forget_account(db,user.id,name)
    rule.rules = cfg.model_dump()
    db.commit()
    return {"state":"disconnected", "saved_jobs_retained":True}


@router.put("/providers/{name}")
def configure(name: str, config: BoardConfig, user=Depends(current_user), db=Depends(get_db)):
    if not enabled(name):
        raise HTTPException(400, "This provider supports manual import or requires administrator opt-in")
    try:
        boards = config.board.split(",")
        if name in {"Remotive", "Adzuna", *ONLINE} and len(boards) != 1:
            raise ValueError("Configure one category or country for this source")
        for board in boards:
            validate_board(name, board)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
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
