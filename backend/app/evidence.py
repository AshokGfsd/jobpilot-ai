"""Public resume evidence is allowlisted. Preferences and screening answers stay private."""
import re
from collections.abc import Mapping


SECTIONS = {
    "Contact": {"name": (), "email": (), "phone": (), "location": (), "portfolio": (), "github": (), "linkedin": ()},
    "Summary": {"summary": ()},
    "Skills": {"skills": ("name",), "technical_skills": ("name",), "soft_skills": ("name",),
               "languages": ("name",), "frameworks": ("name",), "tools": ("name",)},
    "Experience": {"experience": ("title", "role", "company", "start_date", "end_date", "description"),
                   "experiences": ("title", "role", "company", "start_date", "end_date", "description"),
                   "internships": ("title", "role", "company", "start_date", "end_date", "description")},
    "Projects": {"projects": ("name", "title", "description", "technologies", "url", "github")},
    "Education": {"education": ("degree", "field", "institution", "start_date", "end_date", "year", "gpa", "description")},
    "Certifications": {"certifications": ("name", "issuer", "date", "start_date", "end_date", "description")},
    "Achievements": {"achievements": ("name", "description")},
}
ALIASES = {"js": "javascript", "ts": "typescript", "postgres": "postgresql", "nodejs": "node.js",
           "reactjs": "react", "react.js": "react", "node": "node.js", "nextjs": "next.js", "expressjs": "express.js", "express": "express.js", "mongo": "mongodb", "k8s": "kubernetes", "dotnet": ".net", "c sharp": "c#"}


def clean(value):
    if type(value) not in (str, int, float):
        return ""
    return " ".join(str(value).split())


def labels(value):
    if isinstance(value, str):
        value = re.split(r"[,;\n]", value)
    if not isinstance(value, list):
        return []
    return list(dict.fromkeys(s for item in value if (s := clean(item.get("name") if isinstance(item, dict) else item))))


def normalized(value):
    word = clean(value).casefold()
    return ALIASES.get(word, word)


def words(value):
    return {normalized(w) for w in re.findall(r"[\w+#.]+", value.casefold()) if len(w) > 1}


def mentions(text, term):
    variants = {term, normalized(term)} | {a for a, b in ALIASES.items() if b == normalized(term)}
    return any(re.search(r"(?<![\w+#.])" + re.escape(v) + r"(?![\w+#])", text, re.I)
               for v in variants if v)


def profile_evidence(profile):
    rows = []
    for section, fields in SECTIONS.items():
        for field, keys in fields.items():
            values = profile.get(field, [])
            if not isinstance(values, list):
                values = [values]
            for index, value in enumerate(values):
                if isinstance(value, Mapping):
                    cells = [", ".join(labels(value[key])) if isinstance(value[key], list) else clean(value[key])
                             for key in keys if key in value]
                    line = " · ".join(dict.fromkeys(cell for cell in cells if cell))
                else:
                    line = clean(value)
                if line:
                    rows.append({"ref": f"{field}/{index}", "section": section, "text": line})
    return rows


def search_memory(profile, query, limit=5):
    tokens = words(clean(query))
    rows = profile_evidence(profile)
    def relevance(row):
        return len(tokens.intersection(words(row["text"])))
    return sorted((r for r in rows if not tokens or relevance(r)), key=relevance, reverse=True)[:max(0, min(100, limit))]
