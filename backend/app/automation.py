from datetime import datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select, update
from .auth import current_user
from .db import get_db
from .operations import AutomationRule, AutomationRun, utcnow
from .providers import FEEDS, ONLINE, enabled
from .operations import Provider
from .resume import TEMPLATES

router = APIRouter()
WORK = ("discovery", "matching", "resumes", "interviews", "applications")


class Rules(BaseModel):
    model_config = ConfigDict(extra="forbid")
    interval_hours: int = Field(6, ge=1, le=168)
    providers: list[str] = Field(default_factory=list, max_length=20)
    minimum_score: int = Field(85, ge=0, le=100)
    daily_limit: int = Field(5, ge=0, le=100)
    mode: Literal["approval", "manual", "automatic"] = "approval"
    timezone: str = "UTC"
    start_hour: int = Field(0, ge=0, le=23)
    end_hour: int = Field(24, ge=1, le=24)
    actions: list[Literal["discovery","matching","resumes","interviews","applications"]] = Field(default_factory=lambda: ["discovery","matching","resumes","applications","interviews"], max_length=5)
    company_blacklist: list[str] = Field(default_factory=list, max_length=100)
    title_blacklist: list[str] = Field(default_factory=list, max_length=100)
    preferred_roles: list[str] = Field(default_factory=list, max_length=100)
    preferred_locations: list[str] = Field(default_factory=list, max_length=100)
    resume_template: str = Field("software-engineer", max_length=100)

    @field_validator("providers")
    @classmethod
    def allowed_providers(cls, value):
        if any(name not in FEEDS for name in value):
            raise ValueError("Only configured discovery feeds can be scheduled")
        return list(dict.fromkeys(value))

    @field_validator("timezone")
    @classmethod
    def valid_zone(cls, value):
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Choose an IANA timezone")
        return value

    @field_validator("resume_template")
    @classmethod
    def valid_template(cls, value):
        if value not in TEMPLATES:
            raise ValueError("Select a supported resume template")
        return value

    @model_validator(mode="after")
    def valid_window(self):
        if self.start_hour >= self.end_hour:
            raise ValueError("End hour must follow start hour")
        return self


def rule_for(db, uid, lock=False):
    stmt = select(AutomationRule).where(AutomationRule.user_id == uid)
    return db.scalar(stmt.with_for_update() if lock else stmt)


def ensure_rule(db, uid):
    # Serialize initial creation with concurrent API requests.
    from .models import User
    db.execute(select(User.id).where(User.id == uid).with_for_update())
    rule = rule_for(db, uid, lock=True)
    if rule is None:
        rule = AutomationRule(user_id=uid, state="stopped", rules=Rules().model_dump())
        db.add(rule)
        db.flush()
    return rule


def queue(db, uid, action):
    existing = db.scalar(select(AutomationRun).where(AutomationRun.user_id == uid,
        AutomationRun.action == action, AutomationRun.status.in_(["queued","running"])))
    if existing:
        return existing
    run = AutomationRun(user_id=uid, action=action)
    db.add(run)
    db.flush()
    return run


def configure_online(db, uid, rule):
    from .oauth_mcp import has_account
    disabled = set(db.scalars(select(Provider.name).where(Provider.user_id == uid, Provider.board == "disconnected")))
    names = [name for name in ONLINE if (enabled(name) or has_account(db,uid,name)) and name not in disabled and (name != "TheirStack" or has_account(db,uid,name))]
    for name in names:
        row = db.scalar(select(Provider).where(Provider.user_id == uid, Provider.name == name))
        if row is None:
            db.add(Provider(user_id=uid, name=name, board="profile"))
    cfg = Rules(**rule.rules)
    cfg.providers = list(dict.fromkeys([*[n for n in cfg.providers if n not in disabled and (n not in ONLINE or enabled(n) or has_account(db,uid,n))], *names]))
    if "discovery" not in cfg.actions:
        cfg.actions = [*cfg.actions, "discovery"]
    rule.rules = cfg.model_dump()
    return names


def bootstrap_online(db, uid):
    # Never overwrite an existing stopped or paused user schedule.
    rule = rule_for(db, uid)
    if rule is not None:
        return rule
    rule = ensure_rule(db, uid)
    rule.rules = Rules(actions=["discovery"], mode="approval", interval_hours=6).model_dump()
    configure_online(db, uid, rule)
    rule.state = "running"
    rule.next_run = utcnow()
    return rule


@router.post("/automation/start-online-discovery")
def start_online_discovery(user=Depends(current_user), db=Depends(get_db)):
    rule = ensure_rule(db, user.id)
    if rule.state in ("paused","emergency-stop"):
        raise HTTPException(409,"Resume automation explicitly before starting discovery")
    if rule.state != "running":
        cfg = Rules(**rule.rules)
        cfg.actions = ["discovery"]
        cfg.mode = "approval"
        rule.rules = cfg.model_dump()
    names = configure_online(db, user.id, rule)
    if not names:
        raise HTTPException(409,"No online search provider is enabled")
    rule.state = "running"
    rule.next_run = utcnow() + timedelta(hours=Rules(**rule.rules).interval_hours)
    run = queue(db, user.id, "discovery")
    db.commit()
    return {"id":run.id,"status":run.status,"providers":names}


@router.post("/automation/start-preparation")
def start_preparation(user=Depends(current_user), db=Depends(get_db)):
    from .services import require_profile
    require_profile(db,user.id)
    rule = ensure_rule(db,user.id)
    if rule.state in ("paused","emergency-stop"):
        raise HTTPException(409,"Resume automation explicitly before starting preparation")
    if db.scalar(select(AutomationRun.id).where(AutomationRun.user_id==user.id,AutomationRun.status.in_(["queued","running"])).limit(1)):
        raise HTTPException(409,"Finish or stop the current workflow before changing the schedule")
    names = configure_online(db,user.id,rule)
    cfg = Rules(**rule.rules)
    if not cfg.providers:
        raise HTTPException(409,"Connect at least one supported discovery source")
    cfg.actions = ["discovery","matching","resumes"]
    cfg.mode = "approval"
    rule.rules = cfg.model_dump()
    rule.state = "running"
    rule.next_run = utcnow()+timedelta(hours=cfg.interval_hours)
    runs = [queue(db,user.id,action).id for action in cfg.actions]
    db.commit()
    return {"run_ids":runs,"providers":cfg.providers,"mode":"approval","scheduled_actions":cfg.actions}


@router.get("/automation")
def status(user=Depends(current_user), db=Depends(get_db)):
    row = rule_for(db, user.id)
    runs = db.scalars(select(AutomationRun).where(AutomationRun.user_id == user.id)
                      .order_by(AutomationRun.id.desc()).limit(100))
    return {"state": row.state if row else "stopped", "rules": Rules(**(row.rules if row else {})),
            "next_run": row.next_run if row else None,
            "runs": [{"id": r.id, "action": r.action, "status": r.status, "result": r.result,
                      "created_at": r.created_at} for r in runs]}


@router.put("/automation/rules")
def update_rules(body: Rules, user=Depends(current_user), db=Depends(get_db)):
    from .external_mcp import SOURCES
    from .oauth_mcp import has_account
    if any(name in SOURCES and not (enabled(name) or has_account(db,user.id,name)) for name in body.providers):
        raise HTTPException(422, "Selected MCP source requires authorization")
    rule = ensure_rule(db, user.id)
    rule.rules = body.model_dump()
    db.commit()
    return rule.rules


@router.post("/automation/retry/{run_id}")
def retry(run_id: int, user=Depends(current_user), db=Depends(get_db)):
    rule = ensure_rule(db, user.id)
    old = db.get(AutomationRun, run_id)
    if not old or old.user_id != user.id:
        raise HTTPException(404, "Run not found")
    if rule.state in ("emergency-stop", "paused") or old.status != "failed" or old.action == "applications":
        raise HTTPException(409, "Run cannot be retried in the current state")
    new = queue(db, user.id, old.action)
    db.commit()
    return {"id": new.id}


@router.post("/automation/{action}")
def control(action: str, user=Depends(current_user), db=Depends(get_db)):
    rule = ensure_rule(db, user.id)
    if action in ("start","pause","stop","emergency-stop"):
        rule.state = {"start":"running","pause":"paused","stop":"stopped","emergency-stop":"emergency-stop"}[action]
        if action == "start":
            rule.next_run = utcnow()
        else:
            rule.next_run = None
        if action in ("stop","emergency-stop"):
            db.execute(update(AutomationRun).where(AutomationRun.user_id == user.id,
                AutomationRun.status.in_(["queued","running"])).values(status="cancelled", updated_at=utcnow()))
        db.commit()
        return {"state": rule.state}
    if action not in WORK:
        raise HTTPException(404, "Unknown action")
    if rule.state in ("paused","emergency-stop"):
        raise HTTPException(409, "Resume or start automation before requesting a run")
    run = queue(db, user.id, action)
    db.commit()
    return {"id": run.id, "status": run.status}
