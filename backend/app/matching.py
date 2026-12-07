from collections import Counter
import math
import re

from pydantic import BaseModel, Field

from .evidence import clean, labels, mentions, normalized, profile_evidence, words
from .model_client import IntelligenceUnavailable, cosine, embed_texts, structured


WEIGHTS = {"skills": 35, "experience": 20, "role": 15, "projects": 10, "location": 10, "education": 5, "salary": 5}
COMMON_SKILLS = ("Python", "Java", "C#", "C++", "C", "Go", "Rust", "TypeScript", "JavaScript", "React",
                 "Next.js", "Vue", "Angular", "Node.js", "FastAPI", "Django", "Spring", ".NET", "PostgreSQL",
                 "MySQL", "SQL", "Redis", "MongoDB", "Docker", "Kubernetes", "AWS", "GCP", "Azure",
                 "Terraform", "Linux", "Git", "GraphQL", "HTML", "CSS", "PyTorch", "TensorFlow", "Figma")


class Requirements(BaseModel):
    skill_phrases: list[str] = Field(max_length=30)


def numeric(value):
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
        return number if math.isfinite(number) and number >= 0 else None
    except (ValueError, TypeError):
        return None


def _eligibility(profile, job):
    checks = {}
    for requirement, key in (("required_work_authorization", "work_authorization"), ("required_license", "licenses")):
        required = labels(job.get(requirement))
        if not required:
            continue
        supplied = {normalized(s) for s in labels(profile.get(key))}
        checks[key] = ("unknown" if not supplied else
                       "pass" if all(normalized(s) in supplied for s in required) else "fail")
    if job.get("eligibility_requirements"):
        checks["other_requirements"] = "unknown"
    state = "fail" if "fail" in checks.values() else "unknown" if "unknown" in checks.values() or not checks else "pass"
    return {"status": state, "checks": checks, "automatic_submission_eligible": state == "pass"}


def match_job(profile, job, settings=None):
    settings = settings or {}
    weights = settings.get("weights") or settings.get("scoring_weights") or WEIGHTS
    if (not isinstance(weights, dict) or set(weights) != set(WEIGHTS)
            or any(numeric(v) is None or float(v) > 100 for v in weights.values())
            or not math.isclose(sum(map(float, weights.values())), 100)):
        raise ValueError("Matching weights must specify the seven categories and total 100.")
    weights = {k: float(v) for k, v in weights.items()}
    rows = profile_evidence(profile)
    actual = [r["text"] for r in rows if r["section"] == "Skills"]
    description = clean(job.get("description"))
    needed = labels(job.get("skills") or job.get("required_skills"))
    signals, warnings, metrics = [], [], {}
    use_models = settings.get("use_models", True)
    if not needed:
        needed = [s for s in (*COMMON_SKILLS, *actual) if mentions(description, s)]
        if use_models and description:
            try:
                identified, metrics = structured(Requirements, "Extract technical skill names required by the job as exact "
                        "short quotations. Each must occur verbatim in the supplied description.", {"job": description[:6000]}, settings)
                needed += [s for s in identified.skill_phrases if 0 < len(s.strip()) <= 45 and mentions(description, s)]
                signals.append("Structured skill extraction")
            except IntelligenceUnavailable as exc:
                warnings.append(str(exc))
    needed = list({normalized(s): s for s in reversed(needed)}.values())[::-1]
    actual_terms = {normalized(s) for s in actual}
    matched = [s for s in needed if normalized(s) in actual_terms]
    missing = [s for s in needed if normalized(s) not in actual_terms]
    components = {k: None for k in WEIGHTS}
    if needed:
        components["skills"] = len(matched) / len(needed)
    prefs = profile.get("preferences") or {}
    if not isinstance(prefs, dict):
        prefs = {}
    target = clean(job.get("title"))
    preferred = labels(prefs.get("preferred_roles") or profile.get("preferred_roles"))
    experience = [r["text"] for r in rows if r["section"] == "Experience"]
    targets = preferred or experience
    if target and targets:
        tokens = words(target)
        if tokens:
            components["role"] = max(len(words(s) & tokens) / len(tokens) for s in targets)
    projects = [r["text"] for r in rows if r["section"] == "Projects"]
    if projects and needed:
        components["projects"] = sum(any(mentions(p, s) for p in projects) for s in needed) / len(needed)
    semantic_text = " ".join([*preferred, *experience[:2], *projects[:2]])
    if use_models and description and semantic_text:
        try:
            a, b = embed_texts([target + " " + description, semantic_text], settings)
            similarity = cosine(a, b)
            if components["role"] is None:
                components["role"] = similarity
            else:
                components["role"] = (components["role"] + similarity) / 2
            signals.append("Semantic role similarity")
        except IntelligenceUnavailable as exc:
            warnings.append(str(exc))
    required = numeric(job.get("min_experience_years"))
    if required is None:
        match = re.search(r"(?:at least|minimum(?: of)?)\s+(\d+(?:\.\d+)?)\+?\s+years?", description, re.I)
        required = numeric(match.group(1)) if match else None
    available = numeric(profile.get("experience_years"))
    if required is not None and available is not None:
        components["experience"] = min(1, available/required) if required else 1
    locations = labels(prefs.get("preferred_locations") or profile.get("preferred_locations"))
    mode = labels(prefs.get("work_mode") or profile.get("work_mode"))
    location_signals = []
    for expected, value in ((locations, job.get("location")), (mode, job.get("work_mode"))):
        if expected and clean(value):
            location_signals.append(float(any(mentions(clean(value), s) for s in expected)))
    if location_signals:
        components["location"] = sum(location_signals) / len(location_signals)
    education = " ".join(r["text"] for r in rows if r["section"] == "Education")
    quals = labels(job.get("required_education"))
    if education and quals:
        components["education"] = sum(mentions(education, e) for e in quals) / len(quals)
    salary = numeric(prefs.get("expected_salary") or profile.get("expected_salary"))
    offered = numeric(job.get("salary_max"))
    currency = clean(prefs.get("salary_currency") or profile.get("salary_currency"))
    if salary is not None and offered is not None and currency and currency.casefold() == clean(job.get("salary_currency")).casefold():
        components["salary"] = float(offered >= salary)
    considered = sum(weights[k] for k in weights if components[k] is not None)
    score = round(100*sum(weights[k]*v for k, v in components.items() if v is not None)/considered) if considered else 0
    label = "Excellent match" if score >= 90 else "Strong match" if score >= 80 else "Review required" if score >= 65 else "Skip"
    unknown = [k for k, v in components.items() if v is None]
    readable = f"{len(matched)} of {len(needed)} identified skills match. Available signals cover {considered:g}% of configured weight."
    if unknown:
        readable += " Unknown: " + ", ".join(unknown) + "."
    return {"score": score, "label": label, "matched_skills": matched, "missing_skills": missing,
            "components": {k: {"score": None if v is None else round(100*v), "weight": weights[k]} for k, v in components.items()},
            "explanation": readable, "eligibility": _eligibility(profile, job), "evidence_coverage": considered,
            "signals": ["Deterministic profile comparison", *signals], "warnings": list(dict.fromkeys(warnings)), "metrics": metrics}


def skill_roadmap(matches):
    gaps = Counter()
    for match in matches:
        gaps.update({normalized(s) for s in labels(match.get("missing_skills"))})
    return [{"skill": skill, "jobs": count, "priority": i + 1,
             "project": f"Build a small demonstrable feature using {skill}, test it and document one design decision."}
            for i, (skill, count) in enumerate(sorted(gaps.items(), key=lambda pair: (-pair[1], pair[0])))]
