"""Explicit, read-only MCP discovery. Remote content is data, never instructions."""
import asyncio
import json
import os
import re
from urllib.parse import urlsplit, parse_qsl, urlencode
from jsonschema import Draft202012Validator
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

# endpoint, authentication mode, allowed tool names, documentation
SOURCES = {
    "Indeed": ("https://mcp.indeed.com/claude/mcp", "restricted", ("search_jobs",), "https://docs.indeed.com/mcp"),
    "Youth4work": ("https://mcp.youth4work.com/public/mcp", "public", ("search_jobs",), "https://mcp.youth4work.com/docs"),
    "Workable": ("https://jobs.workable.com/mcp", "public", ("search_jobs","search_published_jobs","jobs_search"), "https://jobseekers.workable.com/hc/en-us/articles/43637501729303-Using-the-Jobs-by-Workable-MCP-server-to-connect-to-AI-assistant"),
    "Himalayas": ("https://mcp.himalayas.app/mcp", "public", ("search_jobs",), "https://himalayas.app/docs/remote-jobs-mcp"),
    "Jobicy": ("https://jobicy.com/mcp", "public", ("search_jobs","get_jobs"), "https://jobicy.com/agents"),
    "Dice": ("https://mcp.dice.com/mcp", "public", ("search_jobs",), "https://www.dice.com/mcp-server"),
    "Headcount Labs": ("https://api.headcountlabs.com/mcp/public", "public", ("search_jobs",), "https://headcountlabs.com/docs/mcp-tools/"),
    "TheirStack": ("https://api.theirstack.com/mcp", "key", ("search_jobs",), "https://theirstack.com/en/docs/cli"),
    "LinkedIn": ("", "community", ("search_jobs",), "https://github.com/stickerdaniel/linkedin-mcp-server"),
    "Naukri": ("", "community", ("search_jobs",), "https://github.com/manimaransuriyan-27/naukri-mcp-server"),
    "Foundit": ("", "community", ("search_foundit_jobs",), "https://github.com/mambalabsdev/mcp-foundit-jobs-search"),
    "JobSpy": ("", "community", ("search_jobs",), "https://github.com/borgius/jobspy-mcp-server"),
}
PUBLIC = tuple(n for n,s in SOURCES.items() if s[1] == "public")
MAX_ROWS = 20
MAX_RESULT = 2 * 1024 * 1024


def prefix(name):
    return re.sub(r"[^A-Z0-9]+","_",name.upper()) + "_MCP"


def connection(name):
    endpoint, kind, _, _ = SOURCES[name]
    key = prefix(name)
    if kind == "public":
        if os.getenv(key+"_ENABLED","1") != "1":
            raise ValueError("Public MCP disabled by administrator")
        return endpoint, {}
    if kind == "restricted":
        raise ValueError("Official Indeed MCP currently supports Claude connectors only")
    if os.getenv(key+"_ENABLED") != "1":
        raise ValueError("Source requires administrator opt-in")
    if kind == "key":
        token = os.getenv("THEIRSTACK_API_KEY","")
        if not token:
            raise ValueError("TheirStack API key required; OAuth is supported by the provider")
        return endpoint, {"Authorization":"Bearer "+token}
    if not os.getenv(key+"_PERMISSION_REF","").strip():
        raise ValueError("Documented platform permission required for community MCP")
    url, token = os.getenv(key+"_URL",""), os.getenv(key+"_TOKEN","")
    try:
        p = urlsplit(url)
        local_docker = (name == "LinkedIn" and os.getenv("LINKEDIN_MCP_DOCKER") == "1"
                        and url == "http://linkedin-mcp:8080/mcp")
        if (p.scheme != "https" and not local_docker) or not p.hostname or p.username or p.password or p.query or p.fragment or not p.path:
            raise ValueError()
    except ValueError:
        raise ValueError("Configure a trusted HTTPS community MCP endpoint") from None
    if len(token) < 32 or any(c.isspace() for c in token):
        raise ValueError("Community MCP requires a private bearer token")
    return url, {"Authorization":"Bearer "+token}


def is_enabled(name):
    try:
        connection(name)
        return True
    except ValueError:
        return False


def status(name):
    _,kind,_,documentation = SOURCES[name]
    try:
        connection(name)
        message = "Ready to connect; live schema checked during sync"
    except ValueError as exc:
        message = str(exc)
    return {"kind":kind,"documentation":documentation,"mcp_status":message}


def candidate_args(name, tool, search):
    roles, locations = search["roles"], search["locations"]
    role, location = roles[0], locations[0]
    india = location.casefold() in {"india","chennai","coimbatore","bengaluru","bangalore","salem","tamil nadu","hyderabad","pune","mumbai","delhi","noida","gurugram"}
    if name == "Headcount Labs":
        filters = {"title":role,"active":True}
        if india:
            filters["country"] = "IN"
            if location.casefold() not in {"india","tamil nadu"}:
                filters["city"] = location
        elif location.casefold() == "remote":
            filters["work_arrangement"] = "remote"
        return {"filters":filters,"limit":10,"descriptions":"full"}
    if name == "TheirStack":
        values = {"job_title_or":roles,"limit":10,"posted_at_max_age_days":14}
        if india:
            values["job_country_code_or"] = ["IN"]
        return values
    if name == "Jobicy":
        if tool == "get_jobs":
            return {"tag":role,"count":20}
        return {"query":",".join(roles)[:140],"limit":20,"order":"newest"}
    if name == "Himalayas":
        return {"keyword":role,"country":"India" if india else location,"page":1}
    if name == "Youth4work":
        return {"query":role,"city":location,"limit":20,"page":1}
    if name == "Foundit":
        return {"search_terms":[role],"locations":[location],"max_jobs_per_search":20}
    if name == "LinkedIn":
        return {"keywords":role,"location":location,"max_pages":1}
    return {"keyword":role,"keywords":role,"query":role,"search_term":role,"searchTerm":role,
            "job_title":role,"location":location,"city":location,"limit":20,"page":1,
            "results_wanted":20,"max_results":20,"count":20,"jobs_per_page":20}


def select_properties(schema, values):
    props = schema.get("properties")
    if not isinstance(props,dict):
        raise ValueError("Unsupported search input schema")
    result = {}
    for key,value in values.items():
        if key not in props:
            continue
        if isinstance(value,dict) and isinstance(props[key],dict) and isinstance(props[key].get("properties"),dict):
            value = select_properties(props[key],value)
        result[key] = value
    return result


def search_arguments(name, tool, schema, search):
    if not isinstance(schema,dict) or schema.get("type","object") != "object":
        raise ValueError("Unsupported search input schema")
    args = select_properties(schema,candidate_args(name,tool,search))
    query_fields = {"query","keyword","keywords","search_term","searchTerm","job_title","tag","job_title_or","search_terms"}
    if not (any(args.get(key) for key in query_fields) or isinstance(args.get("filters"),dict) and args["filters"].get("title")):
        raise ValueError("No recognized job search filter in tool schema")
    try:
        Draft202012Validator.check_schema(schema)
        Draft202012Validator(schema).validate(args)
    except Exception:
        raise ValueError("Search tool schema incompatible; review connector contract") from None
    return args


def result_payload(result):
    if result.isError:
        raise ValueError("MCP search returned a tool error")
    payload = result.structuredContent
    if payload is None:
        texts = [item.text for item in result.content if item.type == "text"]
        if not texts or sum(len(x) for x in texts) > MAX_RESULT:
            raise ValueError("MCP search response missing or too large")
        try:
            decoded = [json.loads(x) for x in texts]
        except (ValueError,TypeError):
            raise ValueError("MCP search returned non-JSON content") from None
        payload = decoded[0] if len(decoded) == 1 else decoded
    if len(json.dumps(payload,ensure_ascii=False)) > MAX_RESULT:
        raise ValueError("MCP search response too large")
    return payload


def rows_from(payload, depth=0):
    if depth > 4:
        raise ValueError("Unsupported MCP response nesting")
    if isinstance(payload,list):
        return payload[:MAX_ROWS]
    if not isinstance(payload,dict) or payload.get("error") or payload.get("success") is False:
        raise ValueError("MCP search returned invalid data")
    for key in ("jobs","results","data","items","job_listings","postings","result"):
        if isinstance(payload.get(key),(dict,list)):
            return rows_from(payload[key],depth+1)
    raise ValueError("MCP result has no recognized job collection")


def first(row, keys):
    for key in keys:
        value = row.get(key)
        if isinstance(value,str) and value.strip():
            return value.strip()
        if isinstance(value,dict):
            for field in ("name","display_name","name_raw","title","label","text","html"):
                nested = value.get(field)
                if isinstance(nested,str) and nested.strip():
                    return nested.strip()
    return ""


def canonical_url(url):
    from .online_jobs import safe_link
    url = safe_link(url)
    if not url:
        return None
    p = urlsplit(url)
    tracking = {"trackingid","refid","trk","trkinfo","utm_source","utm_medium","utm_campaign","utm_content","utm_term"}
    query = [(k,v) for k,v in parse_qsl(p.query,keep_blank_values=True) if k.casefold() not in tracking]
    return p._replace(query=urlencode(query)).geturl()


def normalize_row(name,row):
    from .providers import plain
    from .online_jobs import portal_label
    if not isinstance(row,dict):
        return None
    if isinstance(row.get("job"),dict):
        row = row["job"]
    if isinstance(row.get("job_ad"),dict):
        row = {**row,**row["job_ad"]}
    title = first(row,("title","jobTitle","job_title","position","name"))
    company = first(row,("company","companyName","company_name","employer","employer_name","organization","hiringOrganization","company_name_raw"))
    loc = first(row,("location","jobGeo","job_location","city","location_name","location_text","location_raw"))
    url = canonical_url(first(row,("url","jobUrl","job_url","job_url_direct","apply_url","application_url","applyUrl","applicationLink","job_link","link","posting_url","jobPostingUrl","job_posting_url")))
    if not title or not company or not url:
        return None
    description = plain(first(row,("description","jobDescription","job_description","description_html","description_text","jobDescriptionPlain","jobExcerpt","excerpt","summary","snippet","description_excerpt")))
    details = {"provider_board":"profile","attribution":name,"discovery_method":"external_mcp",
               "portal_source":portal_label(url,name),"description_is_excerpt":True}
    if not description:
        description = "Source listing only: full requirements are not supplied by the search response. Open the original posting."
    for key in ("id","job_id","jobId","posting_id","external_job_id"):
        if type(row.get(key)) in (str,int):
            details["external_job_id"] = str(row[key])[:512]
            break
    posted = first(row,("posted_at","published_at","pubDate","postedAt","date_posted","publicationDate","created_at"))
    if posted:
        details["posted_at"] = posted[:100]
    if row.get("is_closed") is True or row.get("status") in ("closed","expired"):
        details["is_closed"] = True
    work_mode = first(row,("work_mode","workplace_type","workplaceType","remote_type","work_arrangement"))
    if work_mode:
        details["work_mode"] = work_mode[:80]
    if row.get("isRemote") is True or row.get("is_remote") is True or name in ("Jobicy","Himalayas"):
        details["work_mode"] = "Remote"
    restriction = first(row,("location_restriction","jobGeo","locationRestrictions","country"))
    if isinstance(row.get("locationRestrictions"),list):
        restriction = ", ".join(x for x in row["locationRestrictions"][:50] if isinstance(x,str))
    if restriction:
        details["location_restriction"] = restriction[:300]
    return {"title":title[:300],"company":company[:300],"location":loc[:300],"description":description[:30000],
            "url":url,"details":details}


class AuthorizationRejected(ValueError):
    pass


def rejected(exc):
    import httpx
    if isinstance(exc,httpx.HTTPStatusError) and exc.response.status_code in (401,403):
        return True
    return any(rejected(child) for child in getattr(exc,"exceptions",()))


def private_http_client(headers=None,timeout=None,auth=None):
    import httpx
    return httpx.AsyncClient(headers=headers,timeout=timeout,auth=auth,follow_redirects=False,trust_env=False)


async def _run(name,search,probe=False,authorized=None):
    endpoint,headers = authorized or connection(name)
    async with streamablehttp_client(endpoint,headers=headers,timeout=15,httpx_client_factory=private_http_client) as (reader,writer,_):
        async with ClientSession(reader,writer) as session:
            await session.initialize()
            listing = await session.list_tools()
            tools = {tool.name:tool for tool in listing.tools}
            selected = next((tools[n] for n in SOURCES[name][2] if n in tools),None)
            if selected is None:
                raise ValueError("No allowlisted search tool exposed")
            if selected.annotations and selected.annotations.readOnlyHint is False:
                raise ValueError("Search tool explicitly declares write access")
            args = search_arguments(name,selected.name,selected.inputSchema,search)
            if probe:
                return {"source":name,"tool":selected.name,"schema_valid":True,"arguments":list(args)}
            result = await session.call_tool(selected.name,args)
            rows = rows_from(result_payload(result))
            pairs = [(row,job) for row in rows if (job := normalize_row(name,row))]
            if rows and not pairs:
                raise ValueError("Search response needs source-specific normalization")
            from .job_details import enrich
            return await enrich(name,session,tools,pairs,args,result_payload,rejected)


def search_mcp(name,search=None,probe=False,authorized=None):
    from .online_jobs import search_terms
    search = search or {}
    terms = search_terms(rules={"preferred_roles":search.get("roles"),"preferred_locations":search.get("locations")})
    try:
        return asyncio.run(asyncio.wait_for(_run(name,terms,probe,authorized),timeout=65))
    except ValueError:
        raise
    except Exception as exc:
        if rejected(exc):
            raise AuthorizationRejected("Provider denied authorization") from None
        raise ValueError("MCP connection or search unavailable; check source authorization and schema") from None
