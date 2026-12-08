from datetime import date
from difflib import unified_diff
from io import BytesIO
from pathlib import Path
import re

from docx import Document
from docx.shared import Mm, Pt
from jinja2 import Environment, FileSystemLoader, select_autoescape
from pydantic import BaseModel, Field
from .model_client import IntelligenceUnavailable, structured

from .evidence import SECTIONS, clean, labels, mentions, profile_evidence, words

DEFAULT_ORDER = ["Contact", "Summary", "Skills", "Experience", "Projects", "Education", "Certifications", "Achievements"]
TEMPLATES = {
    "fresher": ["Contact", "Summary", "Education", "Skills", "Projects", "Experience", "Certifications", "Achievements"],
    "experienced": ["Contact", "Summary", "Experience", "Skills", "Projects", "Education", "Certifications", "Achievements"],
    "software-engineer": DEFAULT_ORDER,
    "full-stack": DEFAULT_ORDER, "backend": DEFAULT_ORDER, "frontend": DEFAULT_ORDER,
    "ai-ml": ["Contact", "Summary", "Projects", "Experience", "Skills", "Education", "Certifications", "Achievements"],
    "custom": DEFAULT_ORDER,
}
TEMPLATE_KEYWORDS = {"full-stack": "frontend backend browser API database",
                     "frontend": "UI frontend browser accessibility performance React CSS",
                     "backend": "API backend SQL database integration service",
                     "ai-ml": "machine learning model training inference data evaluation"}
_environment = Environment(loader=FileSystemLoader(Path(__file__).resolve().parents[1] / "templates" / "resumes"),
                           autoescape=select_autoescape(["html"]))


def _text(sections):
    return "\n\n".join("\n".join([s["heading"], *s["lines"]]) for s in sections)


def _invalid_dates(profile):
    problems = []
    for field in ("education", "experience", "experiences", "internships"):
        records = profile.get(field, [])
        for i, row in enumerate(records if isinstance(records, list) else []):
            if not isinstance(row, dict):
                continue
            dates = []
            for key in ("start_date", "end_date"):
                raw = clean(row.get(key))
                if raw.casefold() in ("", "present", "current", "ongoing"):
                    continue
                try:
                    padded = raw + {4: "-01-01", 7: "-01"}.get(len(raw), "")
                    dates.append(date.fromisoformat(padded))
                except ValueError:
                    problems.append(f"{field}/{i}: invalid {key}")
            if len(dates) == 2 and dates[0] > dates[1]:
                problems.append(f"{field}/{i}: end precedes start")
    return problems


def validate_resume(profile, text):
    allowed = {(r["section"], r["text"]) for r in profile_evidence(profile)}
    section = None
    unsupported, used = [], set()
    for row in str(text).splitlines():
        row = row.strip()
        if not row:
            continue
        if row in SECTIONS:
            section = row
        elif (section, row) in allowed:
            used.add((section, row))
        else:
            unsupported.append(row)
    errors = _invalid_dates(profile)
    if not used:
        errors.append("Include at least one approved profile claim.")
    if not any(section in {"Skills", "Experience", "Projects", "Education", "Certifications", "Achievements"}
               for section, _ in used):
        errors.append("Include at least one approved qualification.")
    return {"valid": bool(used) and not errors and not unsupported, "unsupported": unsupported, "errors": errors}


class EvidenceOrder(BaseModel):
    refs: list[str] = Field(max_length=100)


def generate_resume(profile, job, template="software-engineer", pages=2, settings=None):
    if template not in TEMPLATES or pages not in (1, 2):
        raise ValueError("Select a supported resume template and one or two pages.")
    rows = profile_evidence(profile)
    keywords = labels(job.get("skills") or job.get("required_skills"))
    if not keywords:
        from .matching import COMMON_SKILLS
        known = [row["text"] for row in rows if row["section"] == "Skills"]
        keywords = list({term.casefold(): term for term in (*COMMON_SKILLS, *known)
                         if mentions(clean(job.get("description")), term)}.values())
    query = words(clean(job.get("description")) + " " + clean(job.get("title")) + " " + " ".join(keywords))
    focus = words(TEMPLATE_KEYWORDS.get(template, ""))
    semantic_refs = (settings or {}).get("semantic_evidence_refs", [])
    semantic_priority = {ref: len(semantic_refs) - pos for pos, ref in enumerate(semantic_refs)}
    priority, ai_status = {}, "deterministic"
    if settings and settings.get("use_models") is True:
        candidates = sorted((row for row in rows if row["section"] != "Contact"),
                            key=lambda row: semantic_priority.get(row["ref"], 0), reverse=True)[:100]
        try:
            result, _ = structured(EvidenceOrder, "Rank approved evidence reference IDs for the job. Return IDs only; never write or change candidate facts.",
                                    {"job": clean(job.get("description"))[:3500], "title": clean(job.get("title"))[:200],
                                     "evidence": [{**row, "text": row["text"][:300]} for row in candidates]}, settings)
            allowed = {row["ref"] for row in candidates}
            if any(ref not in allowed for ref in result.refs):
                raise ValueError("Unknown evidence reference")
            priority = {ref: len(result.refs) - index for index, ref in enumerate(dict.fromkeys(result.refs))}
            ai_status = "model_ranked_approved_evidence"
        except (IntelligenceUnavailable, ValueError):
            ai_status = "deterministic_fallback"
    def rank(row):
        tokens = words(row["text"])
        return (len(query & tokens), priority.get(row["ref"], 0), semantic_priority.get(row["ref"], 0), len(focus & tokens))
    order = TEMPLATES[template]
    if template == "custom":
        custom = profile.get("resume_section_order", [])
        if isinstance(custom, list):
            order = list(dict.fromkeys(["Contact", *(s for s in custom if isinstance(s, str) and s in SECTIONS), *order]))
    base, sections, evidence = [], [], []
    budget = pages * 2350
    for heading in order:
        items = [r for r in rows if r["section"] == heading]
        if not items:
            continue
        base.append({"heading": heading, "lines": [r["text"] for r in items]})
        ranked = items if heading == "Contact" else sorted(items, key=rank, reverse=True)
        chosen = []
        for item in ranked:
            cost = len(item["text"]) + 48
            if cost > budget or item["text"] in chosen:
                continue
            chosen.append(item["text"])
            evidence.append(item)
            budget -= cost
        if chosen:
            sections.append({"heading": heading, "lines": chosen})
    text = _text(sections)
    validation = validate_resume(profile, text)
    if not validation["valid"]:
        raise ValueError("Review the profile before generating a resume. " + " ".join(validation["errors"]))
    role, company = clean(job.get("title")), clean(job.get("company"))
    support = sorted([r for r in evidence if r["section"] in {"Experience", "Projects", "Skills"}], key=rank, reverse=True)[:2]
    letter = _environment.get_template("cover-letter.txt").render(role=role, company=company,
                         items=[r["text"] for r in support], name=clean(profile.get("name")))
    coverage = round(100 * sum(mentions(text, k) for k in keywords) / len(keywords)) if keywords else None
    return {"title": role + " resume", "template": template, "pages": pages, "sections": sections,
            "evidence": evidence, "text": text, "cover_letter": letter.strip(), "validation": validation,
            "changes": "\n".join(unified_diff(_text(base).splitlines(), text.splitlines(), fromfile="Base",
                                                tofile="Tailored", lineterm="")),
            "keyword_coverage": coverage, "coverage_label": "Internal keyword coverage estimate",
            "generation_method": ai_status, "semantic_evidence_used": bool(semantic_priority)}


def export_resume(resume, format):
    text = resume["text"]
    if format == "txt":
        return text.encode("utf-8")
    lines = [line for line in text.splitlines() if line]
    if format == "docx":
        document = Document()
        section = document.sections[0]
        section.page_width, section.page_height = Mm(210), Mm(297)
        section.top_margin = section.bottom_margin = Mm(17)
        section.left_margin = section.right_margin = Mm(19)
        normal = document.styles["Normal"]
        normal.font.name = "Calibri"
        normal.font.size = Pt(10)
        normal.paragraph_format.space_after = Pt(2)
        normal.paragraph_format.line_spacing = 1.15
        for line in lines:
            if line in SECTIONS:
                document.add_heading(line, level=2)
            else:
                document.add_paragraph(line)
        output = BytesIO()
        document.save(output)
        return output.getvalue()
    if format == "pdf":
        from .model_client import IntelligenceUnavailable
        try:
            from weasyprint import HTML
        except (ImportError, OSError):
            raise IntelligenceUnavailable("PDF export requires the WeasyPrint native libraries. Use the backend container.") from None
        template = _environment.get_template("single-column.html")
        for size in (10, 9):
            html = template.render(lines=lines, headings=SECTIONS, size=size)
            pdf = HTML(string=html).render()
            if len(pdf.pages) <= resume.get("pages", 2):
                return pdf.write_pdf()
        raise ValueError("The selected evidence exceeds the page limit. Shorten the resume or select two pages.")
    raise ValueError("Supported export formats are txt, pdf and docx.")
