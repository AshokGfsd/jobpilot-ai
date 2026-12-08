"""Deterministic resume-to-profile suggestions; no network or invented facts."""
import re
from .evidence import clean, normalized

HEADINGS = {
    "summary": "summary", "professional summary": "summary", "profile summary": "summary",
    "career objective": "summary", "objective": "summary", "about me": "summary",
    "skills": "skills", "technical skills": "skills", "core competencies": "skills",
    "technical expertise": "skills", "technologies": "skills",
    "experience": "experience", "work experience": "experience", "professional experience": "experience",
    "employment history": "experience", "employment": "experience", "work history": "experience",
    "internships": "internships", "internship": "internships",
    "projects": "projects", "personal projects": "projects", "professional projects": "projects",
    "key projects": "projects", "selected projects": "projects",
    "education": "education", "academic qualifications": "education",
    "certifications": "certifications", "certificates": "certifications", "training": "certifications",
    "achievements": "achievements", "awards": "achievements",
    "languages": "languages", "spoken languages": "languages", "soft skills": "soft_skills",
    "contact": "contact", "contact information": "contact", "references": "unmapped",
    "interests": "unmapped", "hobbies": "unmapped", "publications": "unmapped",
}
CATEGORY = re.compile(r"(?<![\w])(?P<label>programming languages|languages|front[\s-]?end|back[\s-]?end|databases?|payments?|tools(?:\s*&\s*platforms)?|frameworks(?:\s*&\s*libraries)?|libraries|cloud(?:\s*&\s*devops)?|devops|testing|apis?|version control|security|other(?: skills)?)\s*:",re.I)
MONTH = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
DATE = rf"(?:{MONTH}\.?\s*(?:19|20)\d{{2}}|(?:19|20)\d{{2}}[-/](?:0?[1-9]|1[0-2])|(?:19|20)\d{{2}})"
RANGE = re.compile(rf"(?P<start>{DATE})\s*(?:[–—-]|\bto\b)\s*(?P<end>{DATE}|Present|Current|Now)(?!\d)", re.I)
SINGLE_DATE = re.compile(rf"(?P<date>{MONTH}\.?\s*(?:19|20)\d{{2}}|(?:19|20)\d{{2}})\s*$",re.I)
BULLET = re.compile(r"^\s*(?:[•●▪◦‣∙·]|[-*]\s+|\d+[.)]\s+)\s*")
EMAIL = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")
LINK = re.compile(r"(?:https?://)?(?:www\.)?(?:github\.com/[A-Za-z0-9_.-]+|linkedin\.com/in/[A-Za-z0-9_%.-]+)(?:/)?",re.I)
PHONE = re.compile(r"(?<![\w\d])(?:\+\d{1,3}[- .]?)?(?:\(?\d{3,5}\)?[- .]?)?\d{5,10}(?![\w\d])")
MAX_RECORDS = 100


def nonempty(row):
    return {k:v for k,v in row.items() if v not in ("",None,[],{})}


def unique_skills(items):
    out, seen = [], set()
    for item in items:
        item = clean(item).strip("•●▪;")
        key = normalized(item)
        if item and len(item) <= 100 and key not in seen:
            out.append(item)
            seen.add(key)
    return out[:500]


def split_skills(value):
    # Parenthesized comma lists may be one named skill; avoid splitting them.
    return unique_skills(re.split(r"[,;|•]\s*(?![^()]*\))",value))


def sectioned(text):
    sections = {"contact":[]}
    section = "contact"
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            if sections[section] and sections[section][-1]:
                sections[section].append("")
            continue
        # Recognize whole-line headings, or a heading with an explicit colon.
        head, sep, body = line.partition(":")
        heading = HEADINGS.get(head.strip().casefold()) if sep else HEADINGS.get(line.casefold())
        if heading:
            # 'Languages: JavaScript' inside Skills is a category, not a spoken language section.
            if section == "skills" and sep and head.casefold() == "languages":
                sections[section].append(line)
                continue
            section = heading
            sections.setdefault(section,[])
            if sep and body.strip():
                sections[section].append(body.strip())
        else:
            sections[section].append(line)
    return sections


def date_parts(header):
    match = RANGE.search(header)
    if not match:
        return header.strip(" |–—"), {}
    remainder = (header[:match.start()].rstrip() + " " + header[match.end():].lstrip()).strip(" |–—")
    return remainder, {"start_date":clean(match.group("start")),"end_date":clean(match.group("end"))}


def split_pipe(text):
    return [clean(x) for x in text.split("|") if clean(x)]


def paragraph(lines):
    return clean(" ".join(x for x in lines if x))


def contact_fields(lines):
    profile = {}
    header = "\n".join(lines)
    first = next((x for x in lines if x),"")
    if 2 <= len(first.split()) <= 7 and len(first) < 90 and not any(c.isdigit() for c in first) and not re.search(r"[@|:/]",first):
        profile["name"] = clean(first)
    if email := EMAIL.search(header):
        profile["email"] = email.group()
    for link in LINK.finditer(header):
        url = link.group()
        key = "linkedin" if "linkedin.com/" in url.lower() else "github"
        profile.setdefault(key,url if url.startswith(("http://","https://")) else "https://"+url)
    # Restrict phone detection to the contact header, outside email/URL substrings.
    rest = LINK.sub(" ",EMAIL.sub(" ",header))
    for match in PHONE.finditer(rest):
        digits = re.sub(r"\D","",match.group())
        if 10 <= len(digits) <= 15:
            profile["phone"] = clean(match.group())
            break
    return profile


def skill_fields(lines):
    categories = {}
    flat = []
    raw = " ".join(x for x in lines if x)
    markers = list(CATEGORY.finditer(raw))
    if markers:
        flat.extend(split_skills(raw[:markers[0].start()]))
        for i, marker in enumerate(markers):
            label = marker.group("label").strip()
            label = {"languages":"Programming languages","programming languages":"Programming languages",
                     "frontend":"Frontend","front-end":"Frontend","front end":"Frontend",
                     "backend":"Backend","back-end":"Backend","back end":"Backend",
                     "database":"Databases","databases":"Databases"}.get(label.casefold(),label[:80])
            value = raw[marker.end():markers[i+1].start() if i+1<len(markers) else len(raw)]
            items = split_skills(value)
            categories[label] = unique_skills([*categories.get(label,[]),*items])
            flat.extend(items)
    else:
        for line in lines:
            flat.extend(split_skills(BULLET.sub("",line)))
    return unique_skills(flat),nonempty(categories)


def record_blocks(lines, kind):
    """Group wrapped lines and bullets before splitting record headers."""
    blocks, header, body = [], [], []
    has_bullet = False
    after_blank = False
    def flush():
        nonlocal header,body,has_bullet
        if header or body:
            blocks.append((header,body))
        header,body,has_bullet = [],[],False
    for line in lines:
        if not line:
            after_blank = True
            continue
        if BULLET.match(line):
            if not header:
                # Keep bullet-only evidence rather than inventing a role/title.
                body.append(BULLET.sub("",line))
            else:
                body.append(BULLET.sub("",line))
            has_bullet=True
            after_blank=False
            continue
        pipe = "|" in line
        is_continuation = bool(header and (header[-1].rstrip().endswith(",") or
                           (kind=="projects" and line.startswith((",", ";")))))
        is_header = pipe and not is_continuation
        if kind in {"experience","internships","education","certifications"} and RANGE.search(line) and not is_continuation:
            # Dates alone can be a continuation of an existing title/company header.
            before,_ = date_parts(line)
            is_header = is_header or bool(before and (after_blank or body or not header))
        if kind == "certifications" and header and not has_bullet and (RANGE.search(" ".join(header)) or after_blank):
            is_header = True
        if header and (is_header or (after_blank and not has_bullet and not is_continuation)):
            flush()
        if not header and not body:
            header.append(line)
        elif has_bullet or body:
            if body:
                body[-1] = clean(body[-1]+" "+line)
            else:
                body.append(line)
        else:
            header.append(line)
        after_blank=False
    flush()
    return blocks[:MAX_RECORDS]


def description(body):
    return "\n".join("• "+clean(x) for x in body if clean(x))


def parse_experience(header,body):
    raw, dates = date_parts(paragraph(header))
    parts = split_pipe(raw)
    row = dict(dates)
    if parts:
        row["title"] = parts[0]
    if len(parts)>1:
        row["company"] = parts[1]
    elif raw:
        # Do not guess company from a title-only line.
        row["title"] = raw
    if len(parts)>2:
        row["description"] = " | ".join(parts[2:])
    desc = description(body)
    if desc:
        row["description"] = "\n".join(x for x in (row.get("description",""),desc) if x)
    return nonempty(row)


def parse_project(header,body):
    parts = split_pipe(paragraph(header))
    row = {}
    if parts:
        row["name"] = parts[0]
    if len(parts)>1:
        row["technologies"] = split_skills(", ".join(parts[1:]))
    if body:
        row["description"] = description(body)
    return nonempty(row)


def parse_education(header,body):
    raw = paragraph(header)
    # PDF extraction can concatenate GPA and the following four-digit year.
    glued = re.search(r"\b(CGPA|GPA)\s*:\s*(\d{1,2}(?:\.\d{1,2})?)(?=\s*(?:19|20)\d{2}\s*[–—-])",raw,re.I)
    if glued:
        raw = raw[:glued.end()]+" "+raw[glued.end():]
    raw, dates = date_parts(raw)
    row = dict(dates)
    gpa = re.search(r"\b(CGPA|GPA)\s*:\s*(\d{1,3}(?:\.\d{1,3})?(?:\s*/\s*\d+(?:\.\d+)?)?)",raw,re.I)
    if gpa:
        row["gpa"] = clean(gpa.group(2))
        raw = (raw[:gpa.start()]+" "+raw[gpa.end():]).strip(" |")
    parts = split_pipe(raw)
    degree_pattern = re.compile(r"\b(?:B\.?\s?E\.?|B\.?\s?Tech|M\.?\s?Tech|B\.?\s?Sc|M\.?\s?Sc|B\.?\s?A\.?|M\.?\s?A\.?|MBA|BCA|MCA|Bachelor|Master|Diploma|Ph\.?D)\b",re.I)
    if len(parts)>1:
        index = next((i for i,p in enumerate(parts) if degree_pattern.search(p)),None)
        if index is not None:
            row["degree"] = parts[index]
            other = [p for i,p in enumerate(parts) if i!=index]
            if other:
                row["institution"] = other[0]
            if len(other)>1:
                row["description"] = " | ".join(other[1:])
        else:
            row["institution"],row["degree"] = parts[0],parts[1]
            if len(parts)>2:
                row["description"] = " | ".join(parts[2:])
    elif parts:
        row["degree" if degree_pattern.search(parts[0]) else "institution"] = parts[0]
    if body:
        row["description"] = "\n".join(x for x in (row.get("description",""),description(body)) if x)
    return nonempty(row)


def parse_certification(header,body):
    raw,dates = date_parts(paragraph(header))
    row = dict(dates)
    if not dates and (match := SINGLE_DATE.search(raw)):
        row["date"] = clean(match.group("date"))
        raw = raw[:match.start()].strip(" |–—")
    parts = split_pipe(raw)
    if len(parts)==1:
        parts = re.split(r"\s+[–—-]\s+",parts[0],maxsplit=1)
    if parts:
        row["name"] = parts[0]
    if len(parts)>1:
        row["issuer"] = " | ".join(parts[1:])
    if body:
        row["description"] = description(body)
    return nonempty(row)


def extract_profile(text, fallback_skills=()):
    sections = sectioned(text)
    profile = contact_fields(sections["contact"])
    warnings = []
    if sections.get("summary"):
        profile["summary"] = paragraph(sections["summary"])
    if "skills" in sections:
        skills,categories = skill_fields(sections["skills"])
        if skills:
            profile["skills"] = skills
        if categories:
            profile["skill_categories"] = categories
    else:
        # Existing fallback supports resumes without a recognizable skills section.
        if fallback_skills:
            profile["skills"] = unique_skills(fallback_skills)
            warnings.append("No explicit skills section found; review keyword-based suggestions.")
    for key in ("languages","soft_skills"):
        if sections.get(key):
            profile[key] = unique_skills([s for l in sections[key] for s in split_skills(BULLET.sub("",l))])
    for key,parser in (("experience",parse_experience),("internships",parse_experience),
                       ("projects",parse_project),("education",parse_education),("certifications",parse_certification)):
        if key not in sections:
            continue
        records = [row for h,b in record_blocks(sections[key],key) if (row:=parser(h,b))]
        if records:
            profile[key] = records
        expected = {"experience":("title","company"),"internships":("title","company"),
                    "projects":("name","description"),"education":("institution","degree"),
                    "certifications":("name","issuer")}[key]
        if not records or any(not all(row.get(k) for k in expected) for row in records):
            warnings.append(f"Review {key}: one or more fields could not be separated confidently.")
    if sections.get("achievements"):
        profile["achievements"] = [{"name":clean(BULLET.sub("",x))} for x in sections["achievements"] if clean(x)][:MAX_RECORDS]
    if sections.get("unmapped"):
        warnings.append("Additional sections were retained in the extracted text; review them manually.")
    if not profile.get("name"):
        warnings.append("Review candidate name; it could not be identified confidently.")
    return profile,warnings
