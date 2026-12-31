"""Read-only endpoints that feed the command-centre dashboard."""
import time
import psutil
from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlmodel import Session, select
from ..config import settings
from ..database import get_session
from ..gemini import MODEL_STATUS
from ..integrations.jobs import SOURCE_STATUS
from ..models import AgentTask, Application, Approval, AuditEvent, Job, Message
from ..orchestrator import plan

router = APIRouter(prefix="/api")
_started = time.time()

@router.get("/system")
def system():
    disk = psutil.disk_usage("/")
    return {"cpu": psutil.cpu_percent(interval=0.2), "ram": psutil.virtual_memory().percent,
            "disk": disk.percent, "uptime_s": int(time.time() - _started)}

@router.get("/sources")
def sources(session: Session = Depends(get_session)):
    """Every configured job board with its last check; boards not checked since the server started
    show the listings already stored for that company."""
    stored = dict(session.exec(select(Job.board, func.count()).where(Job.status != "closed").group_by(Job.board)).all())
    boards = [("Greenhouse", settings.greenhouse_list), ("Lever", settings.lever_list), ("Ashby", settings.ashby_list),
              ("SmartRecruiters", settings.smartrecruiters_list)]
    if settings.himalayas: boards.append(("Himalayas", ["remote"]))
    if settings.adzuna_app_id and settings.adzuna_app_key: boards.append(("Adzuna", ["India"]))
    rows = []
    for kind, slugs in boards:
        for slug in slugs:
            st = SOURCE_STATUS.get(f"{kind} {slug}")
            key = kind.lower() if kind in ("Himalayas", "Adzuna") else slug
            rows.append({"name": slug, "kind": kind, "stored": stored.get(key, 0),
                         "state": ("online" if st["ok"] else "error") if st else "not_checked",
                         "listings": st["listings"] if st else None, "checked_at": st["checked_at"] if st else None,
                         "error": st["error"] if st else ""})
    return rows

@router.get("/llm")
def llm():
    out = []
    for role, model in (("Primary", settings.gemini_model), ("Fallback", settings.gemini_fallback_model), ("Voice", settings.gemini_tts_model)):
        if not model:
            continue
        st = MODEL_STATUS.get(model)
        state = "not_configured" if not settings.gemini_api_key else ("ready" if not st else "connected" if st["ok"] else "error")
        out.append({"role": role, "model": model, "state": state, **(st or {})})
    return out

@router.get("/stats")
def stats(session: Session = Depends(get_session)):
    count = lambda m: session.exec(select(func.count()).select_from(m)).one()
    return {"jobs": count(Job), "applications": count(Application), "agent_tasks": count(AgentTask),
            "audit_events": count(AuditEvent), "approvals": count(Approval), "messages": count(Message),
            "companies": session.exec(select(func.count(func.distinct(Job.company)))).one()}

@router.get("/plan")
def plan_route(message: str):
    return {"agents": plan(message)}
