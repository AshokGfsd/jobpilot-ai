from app import interview


def test_explicit_interview_count_batched_system_design(monkeypatch):
    seen = []
    def fake(schema, instruction, data, settings):
        assert schema is interview.QuestionBatch
        cats = data["categories"]
        assert len(cats) <= 2
        questions = []
        for cat in cats:
            seen.append(cat)
            questions.append(dict(category=cat, difficulty="intermediate", question=f"{cat} question {len(seen)}",
                why="Practice", answer="Example", answer_structure="Structure", talking_points=["Topic"],
                common_mistakes=["Mistake"], follow_ups=["Follow up"], study_topics=["Topic"],
                evidence_refs=[], code_example=""))
        return schema(questions=questions, study_plan=["Review fundamentals"]), {"fixture": True}
    monkeypatch.setattr(interview, "structured", fake)
    pack = interview.prepare_interview({"name": "Fixture", "skills": ["Python"]}, {"title": "Developer",
        "description": "Python APIs", "company": "Fixture"}, {"text": "Skills\nPython"}, "tanglish", {"question_count": 10})
    assert len(pack["questions"]) == 10
    assert "system_design" in seen
    assert pack["metrics"]["batch_count"] == 5
