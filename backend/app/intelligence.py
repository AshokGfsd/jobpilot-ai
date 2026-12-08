"""Synchronous, database-independent entry points. Callers own identity and transactions."""
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from . import interview, matching, resume
from .evidence import profile_evidence, search_memory
from .import_resume import parse_resume
from .model_client import IntelligenceUnavailable, available_models, embed_texts
from .resume import TEMPLATES, export_resume, validate_resume
from .matching import skill_roadmap


class CareerState(TypedDict, total=False):
    action: str
    profile: dict
    job: dict
    resume: dict
    question: dict | str
    answer: str
    settings: dict
    language: str
    template: str
    pages: int
    result: dict


def _check_profile(state):
    if state["action"] in {"match", "resume", "interview"} and not isinstance(state.get("profile"), dict):
        raise ValueError("Select an approved profile.")
    return {"action": state["action"]}


def _matching_node(state):
    return {"result": matching.match_job(state["profile"], state["job"], state["settings"])}


def _resume_node(state):
    return {"result": resume.generate_resume(state["profile"], state["job"], state["template"], state["pages"], state.get("settings"))}


def _validate_node(state):
    result = state["result"]
    validation = validate_resume(state["profile"], result["text"])
    if not validation["valid"]:
        raise ValueError("Resume claims did not pass validation.")
    return {"result": {**result, "validation": validation}}


def _interview_node(state):
    return {"result": interview.prepare_interview(state["profile"], state["job"], state["resume"],
                                                   state["language"], state["settings"])}


def _practice_node(state):
    return {"result": interview.evaluate_practice(state["question"], state["answer"], state["language"], state["settings"])}


def _build_graph():
    graph = StateGraph(CareerState)
    nodes = {"profile_agent": _check_profile, "matching_agent": _matching_node, "resume_agent": _resume_node,
             "validation_agent": _validate_node, "interview_agent": _interview_node, "practice_agent": _practice_node}
    for name, node in nodes.items():
        graph.add_node(name, node)
    graph.add_edge(START, "profile_agent")
    graph.add_conditional_edges("profile_agent", lambda s: s["action"],
        {"match": "matching_agent", "resume": "resume_agent", "interview": "interview_agent", "practice": "practice_agent"})
    graph.add_edge("resume_agent", "validation_agent")
    for name in ("matching_agent", "validation_agent", "interview_agent", "practice_agent"):
        graph.add_edge(name, END)
    return graph.compile()


_graph = _build_graph()


def match_job(profile, job, settings=None):
    return _graph.invoke({"action": "match", "profile": profile, "job": job, "settings": settings or {}})["result"]


def generate_resume(profile, job, template="software-engineer", pages=2, settings=None):
    return _graph.invoke({"action": "resume", "profile": profile, "job": job, "template": template, "pages": pages, "settings": settings or {}})["result"]


def prepare_interview(profile, job, resume, language="en", settings=None):
    return _graph.invoke({"action": "interview", "profile": profile, "job": job, "resume": resume,
                          "language": language, "settings": settings or {}})["result"]


def evaluate_practice(question, answer, language="en", settings=None):
    return _graph.invoke({"action": "practice", "question": question, "answer": answer,
                          "language": language, "settings": settings or {}})["result"]
