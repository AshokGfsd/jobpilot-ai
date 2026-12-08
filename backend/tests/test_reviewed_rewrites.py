from app.resume import reviewed_rewrites, resume_evidence, validate_resume, generate_resume
from app.evidence import profile_evidence

def test_rewrites_require_matching_source_and_approval():
    profile = {"name": "Test", "projects": [{"name": "App", "description": "Built React UI"}]}
    original = next(row for row in profile_evidence(profile) if row["section"] == "Projects")
    proposal = {"ref": original["ref"], "source": original["text"], "text": "App · Developed React UI", "approved": False}
    profile["approved_resume_rewrites"] = [proposal]
    assert not reviewed_rewrites(profile)
    assert not validate_resume(profile, "Projects\nApp · Developed React UI")["valid"]
    proposal["approved"] = True
    assert validate_resume(profile, "Projects\nApp · Developed React UI")["valid"]
    draft = generate_resume(profile, {"title": "Frontend", "description": "React"})
    assert "App · Developed React UI" in draft["text"]
    assert original["text"] not in draft["text"]
    profile["projects"][0]["description"] = "Built Vue UI"
    assert not reviewed_rewrites(profile)
    assert not validate_resume(profile, "Projects\nApp · Developed React UI")["valid"]
