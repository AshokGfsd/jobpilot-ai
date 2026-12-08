"""Conservative search/detail enrichment using documented, read-only MCP contracts."""
import re
import unicodedata
from html.parser import HTMLParser
from urllib.parse import urlsplit
from jsonschema import Draft202012Validator

MAX_DETAIL_CALLS = 4
MAX_DESCRIPTION = 30000


class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = []
        self.void = {"area","base","br","col","embed","hr","img","input","link","meta","param","source","track","wbr"}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        style = re.sub(r"\s+", "", (attrs.get("style") or "").lower())
        hidden = tag in {"script","style","template","noscript","head","svg","iframe"} or (
            "hidden" in attrs or attrs.get("aria-hidden") == "true" or
            "display:none" in style or "visibility:hidden" in style)
        if self.hidden:
            if tag not in self.void:
                self.hidden.append(tag)
        elif hidden:
            if tag not in self.void:
                self.hidden.append(tag)
        elif tag in {"p","div","li","br","h1","h2","h3","h4","section","ul","ol","tr"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if self.hidden:
            if tag in self.hidden:
                index = len(self.hidden) - 1 - self.hidden[::-1].index(tag)
                del self.hidden[index:]
        elif tag in {"p","div","li","h1","h2","h3","h4","section","ul","ol","tr"}:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def clean_description(raw):
    if not isinstance(raw,str) or len(raw) > 250000:
        return None
    parser = VisibleText()
    # Plain text may contain literal comparison operators; only parse HTML-shaped text.
    if re.search(r"<[A-Za-z][^>]*>",raw):
        parser.feed(raw)
        parser.close()
        raw = "".join(parser.parts)
    # Remove format/control characters but retain line breaks and Unicode letters.
    raw = "".join(c for c in raw if c in "\n\t" or unicodedata.category(c) not in {"Cf","Cc"})
    value = "\n".join(line for line in (" ".join(x.split()) for x in raw.splitlines()) if line).strip()
    # Never label truncated or trivially short data as a complete description.
    return value if 80 <= len(value) <= MAX_DESCRIPTION else None


def unwrap(row):
    if not isinstance(row,dict):
        return {}
    if isinstance(row.get("job"),dict):
        row = row["job"]
    if isinstance(row.get("job_ad"),dict):
        row = {**row,**row["job_ad"]}
    return row


def detail_arguments(name, raw, job, tool):
    row = unwrap(raw)
    if name == "Jobicy" and tool == "get_job":
        ident = job["details"].get("external_job_id")
        if not isinstance(ident,str) or not re.fullmatch(r"[0-9]{1,15}",ident):
            return None
        return {"id":int(ident)}
    if name == "Himalayas" and tool == "get_job_details":
        company = row.get("companySlug") or row.get("company_slug")
        slug = row.get("jobSlug") or row.get("job_slug") or row.get("slug")
        if not (company and slug):
            for key in ("url","jobUrl","job_url","posting_url"):
                value = row.get(key)
                if isinstance(value,str):
                    p = urlsplit(value)
                    match = re.fullmatch(r"/companies/([a-z0-9-]+)/jobs/([a-z0-9-]+)/?",p.path)
                    if p.scheme=="https" and p.hostname=="himalayas.app" and match:
                        company,slug = match.groups()
                        break
        if all(isinstance(x,str) and re.fullmatch(r"[a-z0-9-]{1,200}",x) for x in (company,slug)):
            return {"company_slug":company,"job_slug":slug}
    return None


def validated_args(schema, args):
    if not isinstance(schema,dict) or args is None:
        return None
    try:
        Draft202012Validator.check_schema(schema)
        Draft202012Validator(schema).validate(args)
    except Exception:
        return None
    return args


def detail_record(payload):
    if not isinstance(payload,dict) or payload.get("error") or payload.get("success") is False:
        return {}
    for key in ("job","data","result"):
        if isinstance(payload.get(key),dict):
            return unwrap(payload[key])
    return unwrap(payload)


def merge_full_description(name, job, row, *, verified_detail=False, full_search=False):
    """Keep search identity immutable. Do not promote summary text to full."""
    from .external_mcp import first, canonical_url
    row = unwrap(row)
    if not row:
        return job
    if not (verified_detail and name in {"Jobicy","Himalayas"} or full_search and name == "Headcount Labs"):
        return job
    title = first(row,("title","jobTitle","job_title","position","name"))
    company = first(row,("company","companyName","company_name","employer","employer_name","organization","hiringOrganization","company_name_raw"))
    def folded(v):
        return " ".join(v.casefold().split())
    if not title or not company or folded(title)!=folded(job["title"]) or folded(company)!=folded(job["company"]):
        return job
    # A detail lookup must confirm the original ID or canonical URL; same title alone is insufficient.
    if verified_detail:
        expected = job["details"].get("external_job_id")
        actual = next((str(row[k]) for k in ("id","job_id","jobId","posting_id","external_job_id") if type(row.get(k)) in (str,int)),None)
        actual_url = canonical_url(first(row,("url","jobUrl","job_url","posting_url","applicationLink","apply_url")))
        if name == "Jobicy" and (not expected or expected != actual):
            return job
        if name == "Himalayas" and not ((expected and expected==actual) or actual_url==job["url"]):
            return job
    body = first(row,("jobDescription","description","job_description","description_html","description_text","jobDescriptionPlain"))
    if row.get("description_is_excerpt") is True or row.get("description_truncated") is True:
        return job
    description = clean_description(body)
    if not description:
        return job
    if row.get("is_closed") is True or row.get("status") in {"closed","expired"}:
        return {**job,"details":{**job["details"],"is_closed":True}}
    return {**job,"description":description,"details":{**job["details"],
            "description_is_excerpt":False,"description_origin":"provider_detail" if verified_detail else "provider_full_search"}}


async def enrich(name, session, tools, pairs, search_args, payload_decoder, rejected):
    """Bounded, optional enrichment. Keep summaries on errors; never invent details."""
    selected = {"Jobicy":"get_job","Himalayas":"get_job_details"}.get(name)
    tool = tools.get(selected) if selected else None
    if tool and tool.annotations and tool.annotations.readOnlyHint is False:
        tool = None
    output, attempts = [], 0
    for raw, job in pairs:
        if name == "Headcount Labs" and search_args.get("descriptions") == "full":
            job = merge_full_description(name,job,raw,full_search=True)
        if tool and attempts < MAX_DETAIL_CALLS and not job["details"].get("is_closed"):
            args = validated_args(tool.inputSchema,detail_arguments(name,raw,job,selected))
            if args is not None:
                attempts += 1
                try:
                    import asyncio
                    result = await asyncio.wait_for(session.call_tool(selected,args), timeout=5)
                    job = merge_full_description(name,job,detail_record(payload_decoder(result)),verified_detail=True)
                except Exception as exc:
                    # Stop spending quota / making detail requests after first error.
                    # Authorization rejection must reach the existing account-expiry handling.
                    if rejected(exc):
                        raise
                    tool = None
        output.append(job)
    return output
