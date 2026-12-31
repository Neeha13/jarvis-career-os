"""Security & permissions: what JARVIS may do, actions waiting for the user's OK, emergency stop, and the
execute-level actions themselves (they only run from here, after an exact approval)."""
import asyncio
import hashlib
import json
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlmodel import Session, select
from .. import progress, security
from ..database import get_session
from ..integrations import applier
from ..models import Application, Approval, AuditEvent, Job
from .intel import _gmail, _public_gmail, gmail_create_draft, gmail_send, wanted_scopes, COMPOSE_SCOPE

router = APIRouter(prefix="/api")

@router.get("/security")
def overview(session: Session = Depends(get_session)):
    g = _public_gmail(_gmail(session))
    perm = security.permissions(session)
    log = session.exec(select(AuditEvent).where(AuditEvent.event_type.startswith("security.")).order_by(AuditEvent.id.desc()).limit(8)).all()
    return {
        "autonomy": {"model": "Semi-autonomous", "approval": "Every outside action approved individually", "level": 2},
        "paused": security.paused(session),
        "permissions": [{"key": k, "label": security.PERMISSION_TEXT[k][0], "detail": security.PERMISSION_TEXT[k][1], "on": v,
                         "level": 3 if k in ("gmail_send", "browser_fill") else 1 if k == "gmail_read" else 2} for k, v in perm.items()],
        "fixed": [{"label": "Submit applications", "state": "You press Submit", "level": 3},
                  {"label": "LinkedIn connection requests and messages", "state": "You send them", "level": 3},
                  {"label": "Delete or forward email, change settings, manage contacts", "state": "Never", "level": 4}],
        "accounts": [
            {"name": "Gmail", "state": "Connected" if g["connected"] else "Not connected", "email": g["email"], "configured": g["configured"],
             "detail": ("Read job emails" + (" + drafts/send" if g["can_compose"] else " only")) if g["connected"] else "Read job emails and create drafts",
             "reconnect": g["connected"] and (COMPOSE_SCOPE in wanted_scopes(session)) != g["can_compose"]},
            {"name": "LinkedIn", "state": "Manual", "detail": "You pick recruiters and send notes; JARVIS writes and tracks them"},
            {"name": "Browser", "state": "Restricted", "detail": "Only " + ", ".join(security.ALLOWED_HOSTS)},
        ],
        "pending": security.pending_actions(session),
        "log": [{"id": e.id, "type": e.event_type, "detail": e.detail, "at": e.created_at} for e in log],
    }

@router.put("/security/permissions")
def put_permissions(changes: dict, session: Session = Depends(get_session)):
    security.set_permissions(session, changes)
    return overview(session)

@router.post("/security/stop")
async def stop(session: Session = Depends(get_session)):
    """Emergency stop: block everything except reading, and close the JARVIS browser."""
    security.set_paused(session, True)
    if applier._ctx is not None:
        try: await applier._ctx.close()
        except Exception: pass
    return overview(session)

@router.post("/security/resume")
def resume(session: Session = Depends(get_session)):
    security.set_paused(session, False)
    return overview(session)

# ---------------- execute-level actions ----------------
def allowed_recipients(session, job_id: int | None) -> set[str]:
    """People the user approved to receive email: recruiters they saved, and addresses the job post lists."""
    from .apply import EMAIL_RE, _kv
    out = {p["email"].lower() for people in _kv(session, "contacts").values() for p in people if p.get("email")}
    job = session.get(Job, job_id) if job_id else None
    if job and job.description:
        out |= {e.lower() for e in EMAIL_RE.findall(job.description)}
    return out

def _draft(session, draft_id: int) -> tuple[Approval, dict]:
    d = session.get(Approval, draft_id)
    if not d or d.action_type not in ("email_draft",) : raise HTTPException(404, "Email draft not found")
    return d, json.loads(d.payload or "{}")

class SendAsk(BaseModel):
    to: str = ""

@router.post("/drafts/{draft_id}/send-request")
def send_request(draft_id: int, ask: SendAsk, session: Session = Depends(get_session)):
    """Ask to send one reviewed draft. Nothing is sent until the user approves this exact email."""
    security.guard(session, "send_email")
    d, p = _draft(session, draft_id)
    to = (ask.to or p.get("to", "")).strip().lower()
    if not to: raise HTTPException(400, "Add the recipient's email first (save the recruiter on the application card).")
    if to not in allowed_recipients(session, p.get("job_id")):
        security.audit(session, "security.blocked", f"Blocked sending to {to}: not a saved recruiter or listed in the job post")
        raise HTTPException(403, f"{to} isn't a recruiter you saved or an address in the job post. Save them on the application card first.")
    args = {"draft_id": draft_id, "to": to, "subject": p.get("subject") or d.summary, "body": p.get("draft", "")}
    a = security.request_approval(session, "send_email", args, f"Send email to {to}: {args['subject'][:80]}")
    return {"approval_id": a.id, **args}

@router.post("/drafts/{draft_id}/gmail-draft")
async def to_gmail_drafts(draft_id: int, session: Session = Depends(get_session)):
    """Prepare-level: put a reviewed draft in the user's Gmail Drafts folder (not sent)."""
    security.guard(session, "gmail_draft")
    d, p = _draft(session, draft_id)
    gid = await gmail_create_draft(session, p.get("to", ""), p.get("subject") or d.summary, p.get("draft", ""))
    p["gmail_draft_id"] = gid; d.payload = json.dumps(p); session.add(d); session.commit()
    security.audit(session, "security.prepared", f"Saved to Gmail drafts: {d.summary[:80]}")
    return {"ok": True}

@router.post("/security/actions/{approval_id}/approve")
async def approve(approval_id: int, session: Session = Depends(get_session)):
    """The user's OK for one exact action (a click here, or their own spoken 'yes'): verified, used once, then executed."""
    action, args = security.consume_approval(session, approval_id)
    return await execute(session, action, args)

async def execute(session, action: str, args: dict, background: bool = False):
    """Run one approved action. Filling forms takes a while, so a spoken OK runs it in the background."""
    from . import apply as ap
    if action == "send_email": return await _send(session, args)
    if action == "fill_applications":
        if background:
            if (why := ap.fill_setup_missing(session)):  # fail now, out loud, not later in a log
                return {"started": False, "error": why, "open_panel": "answers"}
            asyncio.create_task(_fill_later(args["application_ids"]))
            return {"started": True, "note": "A Chrome window is opening and filling the form; it takes about 20 seconds. It is NOT "
                    "open yet: say it's starting, and that the card will say 'In your browser' when it's ready."}
        return await ap.fill(ap.FillAsk(application_ids=args["application_ids"]), session)
    if action == "submit_application": return await ap.submit_now(args["application_id"])
    if action == "form_click": return await ap.click_now(args["application_id"], args["text"])
    raise HTTPException(400, f"No executor for {action}")

async def _fill_later(ids: list[int]):
    from ..database import engine
    from . import apply as ap
    with Session(engine) as s:
        try:
            with progress.task("Filling applications"):
                await ap._fill(ap.FillAsk(application_ids=ids), s)
        except Exception as e:
            security.audit(s, "security.failed", f"Couldn't fill: {str(e)[:150]}")

@router.post("/security/actions/{approval_id}/reject")
def reject(approval_id: int, session: Session = Depends(get_session)):
    a = session.get(Approval, approval_id)
    if not a or a.action_type != "action" or a.status != "pending": raise HTTPException(404, "Nothing to decline")
    a.status = "rejected"; session.add(a); session.commit()
    security.audit(session, "security.declined", f"You declined: {a.summary}", "approval", a.id)
    return {"ok": True}

async def _send(session, args: dict):
    to = args["to"]
    d, p = _draft(session, args["draft_id"])
    if to not in allowed_recipients(session, p.get("job_id")): raise HTTPException(403, "Recipient is no longer approved.")
    digest = hashlib.sha256(f"{to}\n{args['subject']}\n{args['body']}".encode()).hexdigest()
    security.may_send(session, digest)
    with progress.task("Sending email"):
        progress.step("Echo", f"Sending to {to}")
        mid = await gmail_send(session, to, args["subject"], args["body"])
        progress.result("sent")
    security.record_send(session, digest, to)
    d.status = "approved"; p["sent_id"] = mid; d.payload = json.dumps(p); session.add(d); session.commit()
    security.audit(session, "security.executed", f"Sent email to {to}: {args['subject'][:80]}")
    return {"sent": True, "to": to}
