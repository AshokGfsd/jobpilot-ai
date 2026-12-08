from email.message import EmailMessage
from app.mail_ingest import parse_portal_alerts, portal_posting


def test_portal_alert_individual_jobs():
    msg = EmailMessage()
    msg["Subject"] = "Your daily job alerts"
    msg["Message-ID"] = "<synthetic@example.org>"
    msg.set_content("See HTML")
    msg.add_alternative("""<a href="https://www.linkedin.com/jobs/view/1234?trackingId=x">React Developer</a>
        <a href="https://in.indeed.com/viewjob?jk=123456789abcdef0&utm_source=email">Node.js Developer</a>
        <a href="https://www.naukri.com/job-listings-full-stack-123">Full Stack Engineer</a>
        <a href="https://www.linkedin.com/jobs/view/9999">View job</a>
        <a href="https://example.org/redirect">Ignore tracker</a>
        <a href="https://www.linkedin.com/jobs/view/1234?trackingId=y">React Developer</a>""", subtype="html")
    jobs = parse_portal_alerts(msg.as_bytes())
    assert len(jobs) == 3
    assert jobs[0].url == "https://www.linkedin.com/jobs/view/1234"
    assert [j.details["portal_source"] for j in jobs] == ["LinkedIn","Indeed","Naukri"]
    assert all(j.details["alert_review_required"] and j.company == "Unspecified employer" for j in jobs)


def test_rejects_fake_portal_and_tracking_links():
    assert portal_posting("https://linkedin.com.evil.example/jobs/view/1234") is None
    assert portal_posting("https://www.linkedin.com/redirect?url=example") is None
    assert portal_posting("javascript:alert(1)") is None
