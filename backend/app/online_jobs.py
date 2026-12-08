"""Bounded job discovery using public or explicitly enabled search APIs."""
import json
import os
import re
from urllib.parse import urlsplit, quote

from .external_mcp import SOURCES, is_enabled

ONLINE = tuple(dict.fromkeys((*SOURCES, "Jooble", "Google Jobs")))


def available(name):
    if name in SOURCES:
        return is_enabled(name) and (name != "Jobicy" or os.getenv("JOBICY_ENABLED", "1") == "1")
    if name == "Jooble":
        return os.getenv("JOOBLE_ENABLED") == "1" and bool(os.getenv("JOOBLE_API_KEY"))
    if name == "Google Jobs":
        return os.getenv("GOOGLE_JOBS_ENABLED") == "1" and bool(os.getenv("SERPAPI_API_KEY"))
    return False


def search_terms(profile=None, rules=None):
    profile, rules = profile or {}, rules or {}
    prefs = profile.get("preferences")
    prefs = prefs if isinstance(prefs, dict) else {}
    def terms(key, fallback):
        value = rules.get(key) or profile.get(key) or prefs.get(key) or [fallback]
        value = value if isinstance(value, list) else [value]
        return list(dict.fromkeys(x.strip() for x in value if isinstance(x, str)
            and 2 <= len(x.strip()) <= 70 and re.fullmatch(r"[\w .+#/&()-]+", x.strip())))[:4] or [fallback]
    return {"roles": terms("preferred_roles", "software developer"),
            "locations": terms("preferred_locations", "India")}


def read_json(client, method, url, **kwargs):
    with client.stream(method, url, follow_redirects=False, **kwargs) as response:
        if response.status_code == 429:
            raise ValueError("Search provider rate limit reached; retry later")
        if 300 <= response.status_code < 400:
            raise ValueError("Search API redirects are not allowed")
        response.raise_for_status()
        raw = bytearray()
        for chunk in response.iter_bytes(chunk_size=65536):
            raw.extend(chunk)
            if len(raw) > 4 * 1024 * 1024:
                raise ValueError("Search response exceeds size limit")
    result = json.loads(raw)
    if not isinstance(result, dict) or result.get("error") or result.get("success") is False:
        raise ValueError("Search provider returned an error")
    return result


def safe_link(value):
    if not isinstance(value, str) or len(value) > 2048 or any(c.isspace() or ord(c)<32 for c in value) or "\\" in value:
        return None
    try:
        parsed = urlsplit(value)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            return None
        return parsed._replace(fragment="").geturl()
    except ValueError:
        return None


def portal_label(url, fallback):
    host = urlsplit(url).hostname or ""
    for domain, label in (("linkedin.com","LinkedIn"),("indeed.com","Indeed"),("indeed.co.in","Indeed"),
                          ("naukri.com","Naukri"),("foundit.in","Foundit"),("glassdoor.com","Glassdoor"),
                          ("glassdoor.co.in","Glassdoor"),("wellfound.com","Wellfound"),("internshala.com","Internshala")):
        if host == domain or host.endswith("." + domain):
            return label
    return str(fallback or host)[:100]


def normalize_online(name, item):
    from .providers import plain
    if not isinstance(item, dict):
        return None
    details = {"provider_board":"profile","attribution":name,"discovery_method":"online_search"}
    if name == "Jobicy":
        title, company, location = item.get("jobTitle"), item.get("companyName"), item.get("jobGeo")
        body = item.get("jobDescription") or item.get("jobExcerpt")
        url = safe_link(item.get("url"))
        if not url or urlsplit(url).hostname not in {"jobicy.com","www.jobicy.com"}:
            return None
        details.update(work_mode="Remote", location_restriction=location, posted_at=item.get("pubDate"),
                       expiry_date=item.get("expiryDate"), description_is_excerpt=not bool(item.get("jobDescription")),
                       experience_level=item.get("jobLevel"))
    elif name == "Jooble":
        title, company, location = item.get("title"), item.get("company"), item.get("location")
        body, url = item.get("snippet"), safe_link(item.get("link"))
        details.update(posted_at=item.get("updated"), salary_text=item.get("salary"), description_is_excerpt=True,
                       portal_source=item.get("source"))
    elif name == "Google Jobs":
        title, company, location = item.get("title"), item.get("company_name"), item.get("location")
        body = item.get("description")
        options = item.get("apply_options")
        links = []
        for option in options[:10] if isinstance(options,list) else []:
            if isinstance(option,dict) and (link := safe_link(option.get("link"))):
                links.append({"source":portal_label(link,option.get("title")),"url":link})
        if not links:
            return None
        url = links[0]["url"]
        ext = item.get("detected_extensions")
        ext = ext if isinstance(ext,dict) else {}
        details.update(portal_source=links[0]["source"], source_links=links, listed_via=str(item.get("via") or "")[:100],
                       posted_at=ext.get("posted_at"), employment_type=ext.get("schedule_type"), description_is_excerpt=True)
    else:
        return None
    if not all(isinstance(x,str) and x.strip() for x in (title,company,body)) or not url:
        return None
    ident = item.get("job_id") if name == "Google Jobs" else item.get("id")
    if isinstance(ident,(str,int)) and not isinstance(ident,bool):
        details["external_job_id"] = str(ident)[:2048]
    details = {k:v for k,v in details.items() if isinstance(v,(str,int,bool,list))}
    return {"title":title.strip()[:300],"company":company.strip()[:300],"location":str(location or "")[:300],
            "description":plain(body),"url":url,"details":details}


def fetch_online(name, client, search=None):
    if not available(name):
        raise ValueError("Search provider is not configured")
    search = search or {}
    terms = search_terms(rules={"preferred_roles":search.get("roles"),"preferred_locations":search.get("locations")})
    roles, locations = terms["roles"], terms["locations"]
    if name == "Jobicy":
        rows = read_json(client,"GET","https://jobicy.com/api/jobs",params={"count":50,"tag":",".join(roles)[:140]}).get("jobs")
    elif name == "Jooble":
        rows = read_json(client,"POST","https://jooble.org/api/"+quote(os.environ["JOOBLE_API_KEY"],safe=""),
                         json={"keywords":roles[0],"location":locations[0],"page":"1"}).get("jobs")
    else:
        result = read_json(client,"GET","https://serpapi.com/search.json",params={"engine":"google_jobs",
            "q":roles[0]+" "+locations[0],"hl":"en","api_key":os.environ["SERPAPI_API_KEY"]})
        rows = result.get("jobs_results",[])
        if not rows and result.get("search_metadata",{}).get("status") != "Success":
            raise ValueError("Search API returned no confirmed response")
    if not isinstance(rows,list):
        raise ValueError("Invalid online search result")
    return [job for item in rows[:100] if (job := normalize_online(name,item)) and job["description"]]


def refresh_jobicy_status(db, uid, client):
    from sqlalchemy import select
    from .models import Job
    rows = list(db.scalars(select(Job).where(Job.user_id == uid, Job.source == "Jobicy").order_by(Job.id.desc())))
    by_id = {str(j.details.get("external_job_id")):j for j in rows if str(j.details.get("external_job_id")).isdigit()}
    ids = list(by_id)
    # Limit network work per run. Old jobs with unknown status remain visible only as unverified.
    for row in list(by_id.values())[500:]:
        if not row.details.get("is_closed"):
            row.details = {**row.details,"feed_status":"not_seen"}
    for start in range(0,min(len(ids),500),100):
        payload = read_json(client,"GET","https://jobicy.com/api/jobs/status",params={"ids":",".join(ids[start:start+100])})
        statuses = payload.get("jobs")
        if not isinstance(statuses,list):
            raise ValueError("Invalid Jobicy status response")
        for record in statuses:
            if not isinstance(record,dict):
                continue
            row = by_id.get(str(record.get("id")))
            status = record.get("status")
            if row is not None and status in {"active","closed","unknown"}:
                row.details = {**row.details,"feed_status":"listed" if status == "active" else "not_seen","is_closed":status == "closed"}
