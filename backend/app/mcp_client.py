"""Private application-to-tool transport. Remote content cannot choose a tool or target URL."""
import asyncio
import json
import os
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client


async def _call(name, arguments):
    headers = {"Authorization": "Bearer " + os.environ["MCP_TOKEN"]}
    async with streamablehttp_client(os.environ["MCP_URL"], headers=headers, timeout=30) as (reader, writer, _):
        async with ClientSession(reader, writer) as session:
            await session.initialize()
            result = await session.call_tool(name, arguments)
            if result.isError:
                raise ValueError("Private MCP tool failed")
            if result.structuredContent is not None:
                return result.structuredContent.get("result", result.structuredContent)
            items = [json.loads(item.text) for item in result.content if item.type == "text"]
            return items if name == "search_jobs" else items[0] if len(items) == 1 else None


def discover(provider, board, search=None):
    try:
        config = {"provider": provider, "board": board}
        if search is not None:
            config["search"] = search
        return asyncio.run(_call("search_jobs", {"config": config}))
    except Exception as exc:
        raise ValueError("Private discovery tool unavailable") from exc


def workflow_enabled():
    return os.getenv("MCP_WORKFLOW_ENABLED") == "1" and bool(os.getenv("MCP_URL"))


def workflow(name, arguments):
    """Only fixed career operations may be invoked; no model-selected execution."""
    if name not in {"match_career_job", "generate_career_resume", "generate_career_interview",
                    "validate_resume", "prepare_application"}:
        raise ValueError("Unsupported workflow tool")
    try:
        result = asyncio.run(_call(name, arguments))
        if not isinstance(result, dict):
            raise ValueError("Invalid structured tool result")
        return result
    except Exception as exc:
        raise ValueError("Private career workflow unavailable") from exc


def snapshot(profile):
    # Never serialize arbitrary profile extensions such as credentials or screening answers.
    from .evidence import SECTIONS
    allowed = {key for fields in SECTIONS.values() for key in fields}
    allowed.update({"preferences", "preferred_roles", "preferred_locations", "experience_years",
                    "work_authorization", "licenses", "expected_salary", "salary_currency",
                    "salary_period", "resume_section_order", "approved_resume_rewrites"})
    return {"version": profile.version, "data": {k: v for k, v in profile.data.items() if k in allowed}}


def job_snapshot(job):
    from .services import job_data
    return job_data(job)


def model_settings(settings):
    return {k: v for k, v in settings.items() if k in {
        "ollama_model", "ollama_embedding_model", "scoring_weights", "use_models", "question_count", "semantic_evidence_refs"}}
