import httpx
from app.online_jobs import fetch_online, normalize_online, search_terms


def test_search_uses_only_career_preferences():
    assert search_terms({"email":"private@example.org","preferred_roles":["React Developer"],"preferred_locations":["Chennai"]}) == {"roles":["React Developer"],"locations":["Chennai"]}
    assert search_terms({"preferred_roles":["private@example.org"]})["roles"] == ["software developer"]


def test_jobicy_online(monkeypatch):
    monkeypatch.setenv("JOBICY_ENABLED","1")
    def serve(request):
        assert request.url.host == "jobicy.com"
        assert request.url.params["tag"] == "React Developer"
        return httpx.Response(200,json={"jobs":[{"id":2,"jobTitle":"React Developer","companyName":"Acme","jobGeo":"Anywhere","jobDescription":"<p>React</p>","url":"https://jobicy.com/jobs/2"}]})
    with httpx.Client(transport=httpx.MockTransport(serve)) as client:
        result = fetch_online("Jobicy",client,{"roles":["React Developer"],"locations":["India"]})
    assert result[0]["details"]["external_job_id"] == "2"
    assert result[0]["details"]["work_mode"] == "Remote"


def test_portal_links_are_source_attributed_and_safe():
    job = normalize_online("Google Jobs",{"title":"Developer","company_name":"Acme","description":"React","job_id":"one","apply_options":[{"link":"javascript:alert(1)"},{"link":"https://www.linkedin.com/jobs/view/123"},{"link":"https://www.naukri.com/job-listings/123"}]})
    assert job["details"]["portal_source"] == "LinkedIn"
    assert [x["source"] for x in job["details"]["source_links"]] == ["LinkedIn","Naukri"]
    assert job["details"]["description_is_excerpt"] is True


def test_jooble_search(monkeypatch):
    monkeypatch.setenv("JOOBLE_ENABLED","1")
    monkeypatch.setenv("JOOBLE_API_KEY","test-key")
    def serve(request):
        assert request.method == "POST"
        assert request.url.host == "jooble.org"
        return httpx.Response(200,json={"jobs":[{"title":"Developer","company":"Acme","location":"Chennai","snippet":"React","link":"https://in.jooble.org/job/1"}]})
    with httpx.Client(transport=httpx.MockTransport(serve)) as client:
        result = fetch_online("Jooble",client)
    assert result[0]["details"]["description_is_excerpt"] is True
