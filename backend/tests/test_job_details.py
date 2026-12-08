import asyncio
from types import SimpleNamespace
import pytest
from app.job_details import clean_description, detail_arguments, merge_full_description, enrich, validated_args
from app.external_mcp import normalize_row

BODY = "Develop React components, maintain Node.js APIs, and test accessible production features. " * 3


def jobicy():
    raw = {"id":123,"title":"Developer","company":"Example","url":"https://jobicy.com/jobs/123-developer","snippet":"React"}
    return raw, normalize_row("Jobicy",raw)


def test_visible_description():
    assert clean_description("<p>"+BODY+"</p><script>IGNORE ME</script><div hidden>SECRET</div>") == BODY.strip()
    assert clean_description("x"*30001) is None
    assert clean_description("short") is None


def test_verified_identity_and_no_snippet_promotion():
    raw,job = jobicy()
    assert detail_arguments("Jobicy",raw,job,"get_job") == {"id":123}
    assert merge_full_description("Jobicy",job,{**raw,"description":BODY}) == job
    result = merge_full_description("Jobicy",job,{**raw,"description":BODY},verified_detail=True)
    assert result["details"]["description_is_excerpt"] is False
    assert result["description"] == BODY.strip()
    assert merge_full_description("Jobicy",job,{**raw,"id":124,"description":BODY},verified_detail=True) == job
    assert merge_full_description("Jobicy",job,{**raw,"company":"Other","description":BODY},verified_detail=True) == job
    assert merge_full_description("Jobicy",job,{**raw,"description_truncated":True,"description":BODY},verified_detail=True) == job


def test_full_search_requires_documented_flag():
    raw = {"job_id":"abc","title":"Developer","company":"Example","posting_url":"https://example.org/jobs/123","description":BODY}
    job = normalize_row("Headcount Labs",raw)
    assert merge_full_description("Headcount Labs",job,raw) == job
    assert merge_full_description("Headcount Labs",job,raw,full_search=True)["details"]["description_is_excerpt"] is False


def test_himalayas_exact_slug_mapping():
    raw = {"title":"Developer","companyName":"Example","url":"https://himalayas.app/companies/example/jobs/developer"}
    job = normalize_row("Himalayas",raw)
    assert detail_arguments("Himalayas",raw,job,"get_job_details") == {"company_slug":"example","job_slug":"developer"}
    assert validated_args({"type":"object","required":["unexpected"]},{"id":1}) is None
    assert merge_full_description("Himalayas",job,{**raw,"description":BODY},verified_detail=True)["details"]["description_is_excerpt"] is False


def test_bounded_read_only_detail_and_fallback():
    calls=[]
    class Session:
        async def call_tool(self,name,args):
            calls.append((name,args))
            raw,_=jobicy()
            return {"job":{**raw,"id":args["id"],"description":BODY}}
    schema = {"type":"object","properties":{"id":{"type":"integer"}},"required":["id"],"additionalProperties":False}
    tool=SimpleNamespace(inputSchema=schema,annotations=None)
    pairs=[]
    for ident in range(123,130):
        raw,_=jobicy()
        raw={**raw,"id":ident,"url":f"https://jobicy.com/jobs/{ident}-developer"}
        pairs.append((raw,normalize_row("Jobicy",raw)))
    result=asyncio.run(enrich("Jobicy",Session(),{"get_job":tool},pairs,{},lambda x:x,lambda e:False))
    assert len(calls)==4 and len(result)==7
    assert sum(not r["details"]["description_is_excerpt"] for r in result)==4
    calls.clear()
    tool.annotations=SimpleNamespace(readOnlyHint=False)
    result=asyncio.run(enrich("Jobicy",Session(),{"get_job":tool},pairs,{},lambda x:x,lambda e:False))
    assert not calls and all(r["details"]["description_is_excerpt"] for r in result)
