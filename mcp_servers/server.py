"""Tools operate on an explicit snapshot supplied by a trusted caller; no database credentials."""
import base64
import hmac
import os
from typing import Any, Literal

import httpx
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import BaseModel, Field
from starlette.responses import JSONResponse

from app.evidence import profile_evidence, search_memory
from app.intelligence import evaluate_practice, generate_resume as draft_resume, prepare_interview, match_job
from app.providers import FEEDS, SLUG, fetch_board, normalize
from app.resume import export_resume, validate_resume as check_resume
from app.schemas import JobInput

server = FastMCP("JobPilot", stateless_http=True, json_response=True,
    transport_security=TransportSecuritySettings(allowed_hosts=["mcp-server:8001", "127.0.0.1:*","localhost:*"],
                                                 allowed_origins=[]))


class Snapshot(BaseModel):
    version: int = Field(ge=1)
    data: dict[str, Any]


class Board(BaseModel):
    provider: Literal["Greenhouse","Lever","Ashby","Remotive","Adzuna","Jobicy","Jooble","Google Jobs","Indeed","Youth4work","Workable","Himalayas","Dice","Headcount Labs","LinkedIn","Naukri","TheirStack","Foundit","JobSpy"]
    board: str = Field(pattern=SLUG)
    search: dict[str, list[str]] | None = None


@server.tool()
def get_profile(profile: Snapshot) -> Snapshot:
    """Read the provided approved profile snapshot."""
    return profile


@server.tool()
def get_profile_version(profile: Snapshot) -> int:
    return profile.version


@server.tool()
def search_profile_memory(profile: Snapshot, query: str) -> list[dict]:
    return search_memory(profile.data, query, 10)


@server.tool()
def validate_profile_claim(profile: Snapshot, claim: str) -> bool:
    return any(row["text"] == claim for row in profile_evidence(profile.data))


def section_tool(name, key):
    def read(profile: Snapshot) -> list:
        value = profile.data.get(key, [])
        return value if isinstance(value, list) else []
    server.tool(name=name, description=f"Read approved {key} from the provided snapshot.")(read)


for tool_name, field in [("get_skills","skills"),("get_projects","projects"),("get_work_experience","experience")]:
    section_tool(tool_name, field)


@server.tool()
def search_jobs(config: Board) -> list[JobInput]:
    """Read published jobs from one configured board."""
    with httpx.Client(timeout=15, trust_env=False) as client:
        return [JobInput(**item) for item in fetch_board(config.provider, config.board, client, config.search)]


@server.tool()
def normalize_job(config: Board, posting: dict) -> JobInput:
    return JobInput.model_validate(normalize(config.provider, config.board, posting))


@server.tool()
def get_job_details(job: JobInput) -> JobInput:
    return job


@server.tool()
def check_job_status(config: Board, job_url: str) -> str:
    jobs = search_jobs(config)
    return "listed" if any(job.url == job_url for job in jobs) else "absent_from_feed"


@server.tool()
def detect_duplicate_job(job: JobInput, existing: list[JobInput]) -> bool:
    return any((job.url and job.url == row.url) or job == row for row in existing)


@server.tool()
def get_company_information(job: JobInput) -> dict:
    return {"company": job.company, "location": job.location}


@server.tool()
def match_career_job(profile: Snapshot, job: dict, settings: dict) -> dict:
    return match_job(profile.data, job, settings)


@server.tool()
def generate_career_resume(profile: Snapshot, job: dict, template: str, pages: Literal[1, 2], settings: dict) -> dict:
    return draft_resume(profile.data, job, template, pages, settings)


@server.tool()
def generate_career_interview(profile: Snapshot, job: dict, submitted_resume: dict,
                              language: Literal["en", "ta", "tanglish"], settings: dict) -> dict:
    return prepare_interview(profile.data, job, submitted_resume, language, settings)


@server.tool()
def generate_resume(profile: Snapshot, job: JobInput, template: str = "software-engineer") -> dict:
    return draft_resume(profile.data, job.model_dump(), template)


@server.tool()
def validate_resume(profile: Snapshot, text: str) -> dict:
    return check_resume(profile.data, text)


@server.tool()
def calculate_keyword_coverage(profile: Snapshot, job: JobInput) -> dict:
    draft = generate_resume(profile, job)
    return {"estimate": draft["keyword_coverage"], "label": draft["coverage_label"]}


@server.tool()
def generate_cover_letter(profile: Snapshot, job: JobInput) -> str:
    return generate_resume(profile, job)["cover_letter"]


def export_tool(fmt):
    def render(profile: Snapshot, text: str) -> str:
        if not validate_resume(profile, text)["valid"]:
            raise ValueError("Resume contains unsupported claims")
        return base64.b64encode(export_resume({"text": text, "pages": 2}, fmt)).decode("ascii")
    server.tool(name=f"export_resume_{fmt}", description="Export validated resume as base64.")(render)


for fmt in ("pdf", "docx"):
    export_tool(fmt)


@server.tool()
def check_provider_capabilities(provider: str) -> dict:
    from app.providers import enabled
    return {"discovery": enabled(provider), "submission": "manual"}


@server.tool()
def prepare_application(profile: Snapshot, job: JobInput) -> dict:
    resume = generate_resume(profile, job)
    return {"job": job, "profile_version": profile.version, "resume": resume, "status":"pending_approval"}


@server.tool()
def get_screening_questions(job: JobInput) -> list[str]:
    return [q for q in job.details.get("screening_questions", []) if isinstance(q, str)]


@server.tool()
def prepare_screening_answers(questions: list[str], approved_answers: dict[str,str]) -> dict:
    return {q: approved_answers.get(q) for q in questions}


@server.tool()
def request_application_approval(application_id: int) -> dict:
    return {"review_url": f"/applications/{application_id}", "requires_user_action": True}


@server.tool()
def submit_authorized_application(provider: str) -> dict:
    return {"status":"manual_action_required", "reason":"No submission adapter has employer authorization."}


@server.tool()
def verify_application_submission(provider: str) -> dict:
    return {"status":"submission_unverified", "reason":"Record the provider receipt in the application."}


def interview_tool(name, category):
    def generate(profile: Snapshot, job: JobInput, submitted_resume: dict, language: Literal["en","ta","tanglish"]="en") -> dict:
        pack = prepare_interview(profile.data, job.model_dump(), submitted_resume, language)
        if category == "study_plan":
            return {"study_plan": pack["study_plan"]}
        return {"questions": [q for q in pack["questions"] if not category or q["category"] == category],
                "label": pack["label"]}
    server.tool(name=name, description="Generate practice material from the submitted resume and job.")(generate)


for name, category in [("generate_hr_questions","hr"),("generate_technical_questions","technical"),
        ("generate_coding_questions","coding"),("generate_project_questions","project"),
        ("generate_managerial_questions","managerial"),
        ("generate_sample_answers",""),("generate_interview_study_plan","study_plan")]:
    interview_tool(name, category)


@server.tool()
def evaluate_practice_answer(question: dict, answer: str, language: Literal["en","ta","tanglish"]="en") -> dict:
    return evaluate_practice(question, answer, language)


@server.tool()
def open_application_page(job: JobInput) -> dict:
    """Return the verified-format link for the user to open in their browser."""
    return {"url":job.url, "permission":"manual_navigation"}


inner = server.streamable_http_app()


async def app(scope, receive, send):
    if scope["type"] == "http":
        token = os.getenv("MCP_TOKEN", "")
        supplied = dict(scope["headers"]).get(b"authorization", b"")
        if len(token) < 32 or not hmac.compare_digest(supplied, ("Bearer " + token).encode()):
            await JSONResponse({"error":"Service authentication required"}, 401)(scope, receive, send)
            return
    await inner(scope, receive, send)
