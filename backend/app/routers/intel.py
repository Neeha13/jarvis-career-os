"""Career intelligence: resume ATS score, GitHub portfolio, LinkedIn review, Gmail sync, the apply queue and agent status."""
import base64
import json
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
import httpx
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlmodel import Session, select
from ..agents.agents import eligible, keywords, rank_jobs, years_of
from ..assistant import get_profile
from ..config import settings
from ..database import get_session
from ..gemini import GeminiUnavailable, call
from ..integrations.jobs import SOURCE_STATUS, job_description
from .. import progress, security
from ..models import Application, Approval, AuditEvent, Integration, Job

router = APIRouter(prefix="/api")
now = lambda: datetime.now(timezone.utc).isoformat()
STAGES = ["saved", "preparing", "applied", "assessment", "interview", "offer"]  # forward order; rejected/withdrawn end it

def _load(s: str) -> dict:
    try: return json.loads(s or "{}")
    except ValueError: return {}

def _audit(session, kind, entity, ident, detail):
    session.add(AuditEvent(event_type=kind, entity_type=entity, entity_id=str(ident), detail=detail[:500]))

async def _json(prompt: str, schema: dict) -> dict:
    from google.genai import types
    try:
        r = await call(prompt, types.GenerateContentConfig(response_mime_type="application/json", response_json_schema=schema))
        return json.loads(r.text or "{}")
    except (GeminiUnavailable, ValueError) as e:
        raise HTTPException(503, f"JARVIS couldn't analyse that right now: {e}")

@router.get("/activity/now")
def activity_now():
    """The task JARVIS is working on (or just finished), step by step."""
    return progress.snapshot() or {}

# ---------------- resume ATS score ----------------
ATS_SCHEMA = {"type": "object", "properties": {
    "score": {"type": "integer", "description": "0-100 overall ATS/fit score"},
    "keywords": {"type": "integer", "description": "0-100 keyword match"}, "skills": {"type": "integer", "description": "0-100 skills match"},
    "experience": {"type": "integer", "description": "0-100 experience relevance"}, "format": {"type": "integer", "description": "0-100 ATS-friendly structure"},
    "matched": {"type": "array", "items": {"type": "string"}, "description": "up to 8 important keywords present"},
    "missing": {"type": "array", "items": {"type": "string"}, "description": "up to 8 important keywords missing"},
    "suggestions": {"type": "array", "items": {"type": "string"}, "description": "3 short, concrete edits"}},
    "required": ["score", "keywords", "skills", "experience", "format", "matched", "missing", "suggestions"]}

class AtsAsk(BaseModel):
    job_id: int | None = None

@router.post("/intel/ats")
async def ats(ask: AtsAsk, session: Session = Depends(get_session)):
    with progress.task("Scoring your resume"):
        return await _ats(ask, session)

async def _ats(ask, session):
    p = get_profile(session)
    if not p.resume_text: raise HTTPException(400, "Upload your resume first.")
    job = session.get(Job, ask.job_id) if ask.job_id else None
    if ask.job_id and not job: raise HTTPException(404, "Job not found")
    target = ""
    progress.step("Atlas", f"Reading the job description for {job.title}" if job else "Reading your resume and target roles")
    if job:
        try: target = await job_description(job)
        except httpx.HTTPError: target = ""
        target = f"Job: {job.title} at {job.company}\n{target or '(description unavailable; judge from the title)'}"
    else:
        target = f"Target roles: {p.target_roles or p.headline}"
    progress.step("Atlas", "Comparing keywords, skills and experience like an ATS")
    r = await _json(security.UNTRUSTED + "\n\nScore this resume the way an applicant tracking system and a recruiter would, against the target below. "
                    "Be strict and specific; only use facts in the resume.\n\n<untrusted>" + target[:8000] + "</untrusted>\n\nRESUME:\n" + p.resume_text[:12000], ATS_SCHEMA)
    r = {**r, "score": max(0, min(100, int(r.get("score", 0)))), "checked_at": now(), "target": f"{job.title} · {job.company}" if job else (p.target_roles or "your target roles")}
    if job:
        job.fit_score = r["score"]; session.add(job)
    else:
        p.ats = json.dumps(r); session.add(p)
    progress.result(f"{r['score']}/100 · {len(r.get('missing', []))} keywords missing")
    _audit(session, "intel.ats", "job" if job else "profile", job.id if job else p.id, f"Resume scored {r['score']}/100 for {r['target']}")
    session.commit()
    return r

# ---------------- GitHub portfolio ----------------
class GitHubAsk(BaseModel):
    username: str = ""

def _github_from_resume(text: str) -> str:
    m = re.search(r"github\.com/([A-Za-z0-9-]{1,39})", text or "")
    return m.group(1) if m else ""

@router.post("/intel/portfolio")
async def portfolio(ask: GitHubAsk, session: Session = Depends(get_session)):
    with progress.task("Reviewing your GitHub"):
        return await _portfolio(ask, session)

async def _portfolio(ask, session):
    p = get_profile(session)
    user = (ask.username or p.github or _github_from_resume(p.resume_text)).strip().lstrip("@")
    user = re.sub(r"^https?://(www\.)?github\.com/", "", user).strip("/")
    if not user: raise HTTPException(400, "Add your GitHub username.")
    progress.step("Forge", f"Reading public projects of @{user}")
    async with httpx.AsyncClient(timeout=15, headers={"Accept": "application/vnd.github+json", "User-Agent": "jarvis-career-os"}) as c:
        r = await c.get(f"https://api.github.com/users/{user}/repos", params={"per_page": 100, "sort": "pushed"})
    if r.status_code == 404: raise HTTPException(404, f"No GitHub user called {user}.")
    if r.status_code != 200: raise HTTPException(502, f"GitHub answered {r.status_code}. Try again later.")
    repos = [x for x in r.json() if not x.get("fork")]
    progress.result(f"{len(repos)} projects")
    progress.step("Forge", "Scoring activity, documentation, stars and skills")
    cutoff = datetime.now(timezone.utc) - timedelta(days=90)
    recent = [x for x in repos if x.get("pushed_at") and datetime.fromisoformat(x["pushed_at"].replace("Z", "+00:00")) > cutoff]
    described = [x for x in repos if x.get("description")]
    stars = sum(x.get("stargazers_count", 0) for x in repos)
    langs = Counter(x["language"] for x in repos if x.get("language"))
    skills = {s.strip().lower() for s in p.skills.split(",")}
    overlap = [l for l in langs if l.lower() in skills]
    parts = {"projects": min(len(repos), 10) * 3, "activity": min(len(recent), 5) * 4,
             "documentation": round(len(described) / len(repos) * 15) if repos else 0,
             "stars": min(stars, 20), "skills": min(len(overlap), 3) * 5}
    tips = []
    if repos and len(described) < len(repos): tips.append(f"Add a one-line description to {len(repos) - len(described)} repo(s) without one.")
    if len(recent) < 3: tips.append("Push to a project this month: recent activity signals you're building.")
    if len(repos) < 5: tips.append("Publish 2-3 more projects that match your target roles.")
    if not overlap and skills: tips.append("Your repos don't show your listed skills; add a project in your main stack.")
    if stars < 5: tips.append("Pin your best 3 projects and add screenshots and a demo link to their READMEs.")
    top = sorted(repos, key=lambda x: (x.get("stargazers_count", 0), x.get("pushed_at") or ""), reverse=True)[:4]
    out = {"username": user, "score": sum(parts.values()), "parts": parts, "repos": len(repos), "recent": len(recent), "stars": stars,
           "languages": [{"name": k, "count": v} for k, v in langs.most_common(5)],
           "top": [{"name": x["name"], "stars": x.get("stargazers_count", 0), "language": x.get("language") or "", "url": x["html_url"],
                    "description": x.get("description") or ""} for x in top],
           "suggestions": tips[:3] or ["Strong portfolio. Keep shipping and link it from your resume."], "checked_at": now()}
    progress.result(f"{out['score']}/100")
    p.github, p.portfolio = user, json.dumps(out); session.add(p)
    _audit(session, "intel.portfolio", "profile", p.id, f"GitHub portfolio scored {out['score']}/100 ({len(repos)} projects)")
    session.commit()
    return out

# ---------------- LinkedIn review ----------------
LINKEDIN_SCHEMA = {"type": "object", "properties": {
    "score": {"type": "integer", "description": "0-100 profile strength for recruiters searching for the target roles"},
    "checks": {"type": "array", "items": {"type": "object", "properties": {
        "item": {"type": "string", "enum": ["Headline", "About", "Experience", "Skills", "Projects", "Education"]},
        "status": {"type": "string", "enum": ["good", "improve", "missing"]}, "note": {"type": "string", "description": "under 12 words"}},
        "required": ["item", "status", "note"]}},
    "headline": {"type": "string", "description": "a better headline, under 120 characters"},
    "suggestions": {"type": "array", "items": {"type": "string"}, "description": "3 concrete edits"}},
    "required": ["score", "checks", "headline", "suggestions"]}

class LinkedInAsk(BaseModel):
    text: str = ""
    filename: str = ""
    data: str = ""   # base64 of LinkedIn's "Save to PDF" export

@router.post("/intel/linkedin")
async def linkedin(ask: LinkedInAsk, session: Session = Depends(get_session)):
    with progress.task("Reviewing your LinkedIn"):
        return await _linkedin(ask, session)

async def _linkedin(ask, session):
    from .assistant import extract_text
    progress.step("LinkedIn", "Reading your profile")
    text = ask.text.strip()
    if ask.data:
        try: text = extract_text(ask.filename or "profile.pdf", base64.b64decode(ask.data))
        except HTTPException: raise
        except Exception: raise HTTPException(400, "Couldn't read that file. Use LinkedIn's 'Save to PDF' export or paste the text.")
    if len(text) < 80: raise HTTPException(400, "Paste your LinkedIn profile text (headline, about, experience, skills), or upload its PDF export.")
    p = get_profile(session)
    progress.step("LinkedIn", "Checking headline, about, experience and skills like a recruiter")
    r = await _json(f"Review this LinkedIn profile for someone targeting: {p.target_roles or p.headline}. Judge it as a recruiter searching LinkedIn would. "
                    "Only use what's in the text.\n\n" + text[:12000], LINKEDIN_SCHEMA)
    r = {**r, "score": max(0, min(100, int(r.get("score", 0)))), "checked_at": now()}
    progress.result(f"{r['score']}/100")
    p.linkedin = json.dumps(r); session.add(p)
    _audit(session, "intel.linkedin", "profile", p.id, f"LinkedIn profile scored {r['score']}/100")
    session.commit()
    return r

# ---------------- Gmail ----------------
# Least privilege: read-only always; compose (drafts + send) only if the user allows drafts or sending.
# The backend still decides what is done with them (security.check), and reads only job-related mail.
READ_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
COMPOSE_SCOPE = "https://www.googleapis.com/auth/gmail.compose"
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
EMAIL_CLASS = ["applied", "assessment", "interview", "offer", "rejected", "recruiter", "other"]
JOB_MAIL_QUERY = ('newer_than:30d (subject:(application OR applying OR interview OR assessment OR offer OR candidate OR "next steps") '
                  'OR from:(greenhouse.io OR lever.co OR myworkdayjobs.com OR ashbyhq.com OR smartrecruiters.com OR linkedin.com))')
_oauth_states: dict[str, datetime] = {}

def _gmail(session) -> dict:
    row = session.get(Integration, "gmail")
    g = _load(row.value) if row else {}
    if g.get("refresh_token_enc"): g["refresh_token"] = security.decrypt(g["refresh_token_enc"])
    return g

def _save_gmail(session, data: dict):
    data = dict(data)
    if "refresh_token" in data: data["refresh_token_enc"] = security.encrypt(data.pop("refresh_token"))  # never stored in clear
    row = session.get(Integration, "gmail") or Integration(key="gmail")
    row.value, row.updated_at = json.dumps(data), now(); session.add(row); session.commit()

def wanted_scopes(session) -> list[str]:
    perm = security.permissions(session)
    return [READ_SCOPE] + ([COMPOSE_SCOPE] if perm["gmail_drafts"] or perm["gmail_send"] else [])

@router.get("/gmail/connect")
def gmail_connect(session: Session = Depends(get_session)):
    if not (settings.google_client_id and settings.google_client_secret):
        raise HTTPException(400, "Gmail isn't set up: add GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET to .env (see README) and restart.")
    import secrets
    state = secrets.token_urlsafe(24)
    _oauth_states[state] = datetime.now(timezone.utc) + timedelta(minutes=10)
    q = urlencode({"client_id": settings.google_client_id, "redirect_uri": settings.google_redirect_uri, "response_type": "code",
                   "scope": " ".join(wanted_scopes(session)), "access_type": "offline", "prompt": "consent", "state": state})
    return RedirectResponse(f"https://accounts.google.com/o/oauth2/v2/auth?{q}")

@router.get("/gmail/callback")
async def gmail_callback(code: str = "", error: str = "", state: str = "", session: Session = Depends(get_session)):
    exp = _oauth_states.pop(state, None)
    if not exp or exp < datetime.now(timezone.utc):  # not a sign-in we started: refuse (CSRF)
        security.audit(session, "security.blocked", "Refused a Gmail sign-in that JARVIS didn't start")
        return RedirectResponse(f"{settings.app_url}/?gmail=denied")
    if error or not code: return RedirectResponse(f"{settings.app_url}/?gmail=denied")
    async with httpx.AsyncClient(timeout=15) as c:
        t = await c.post("https://oauth2.googleapis.com/token", data={"code": code, "client_id": settings.google_client_id,
              "client_secret": settings.google_client_secret, "redirect_uri": settings.google_redirect_uri, "grant_type": "authorization_code"})
        if t.status_code != 200: return RedirectResponse(f"{settings.app_url}/?gmail=failed")
        tok = t.json()
        me = await c.get(f"{GMAIL}/profile", headers={"Authorization": f"Bearer {tok['access_token']}"})
    _save_gmail(session, {**{k: v for k, v in _gmail(session).items() if k not in ("refresh_token", "refresh_token_enc")},
                          "refresh_token": tok.get("refresh_token", ""), "scopes": tok.get("scope", READ_SCOPE).split(),
                          "email": me.json().get("emailAddress", "") if me.status_code == 200 else ""})
    _audit(session, "intel.gmail", "integration", "gmail", "Gmail connected"); session.commit()
    return RedirectResponse(f"{settings.app_url}/?gmail=connected")

@router.delete("/gmail")
async def gmail_disconnect(session: Session = Depends(get_session)):
    """Disconnect and revoke the token at Google, so it stops working everywhere."""
    g = _gmail(session)
    if g.get("refresh_token"):
        try:
            async with httpx.AsyncClient(timeout=10) as c:
                await c.post("https://oauth2.googleapis.com/revoke", data={"token": g["refresh_token"]})
        except httpx.HTTPError:
            pass  # deleted locally regardless; the user can also remove access at myaccount.google.com/permissions
    row = session.get(Integration, "gmail")
    if row: session.delete(row); session.commit()
    security.audit(session, "security.revoke", "Gmail disconnected and access revoked")
    return {"ok": True}

async def _access(c, session, need_compose=False) -> dict:
    g = _gmail(session)
    if not g.get("refresh_token"): raise HTTPException(400, "Connect Gmail first.")
    if need_compose and COMPOSE_SCOPE not in g.get("scopes", []):
        raise HTTPException(403, "Gmail was connected read-only. Reconnect Gmail in Security & permissions to allow drafts and sending.")
    t = await c.post("https://oauth2.googleapis.com/token", data={"client_id": settings.google_client_id, "client_secret": settings.google_client_secret,
          "refresh_token": g["refresh_token"], "grant_type": "refresh_token"})
    if t.status_code != 200: raise HTTPException(401, "Gmail access expired. Connect Gmail again.")
    return {"Authorization": f"Bearer {t.json()['access_token']}"}

CLASSIFY_SCHEMA = {"type": "object", "properties": {"emails": {"type": "array", "items": {"type": "object", "properties": {
    "i": {"type": "integer"}, "category": {"type": "string", "enum": EMAIL_CLASS},
    "company": {"type": "string", "description": "hiring company name, '' if none"},
    "role": {"type": "string", "description": "job title the email is about, '' if not stated"},
    "sure": {"type": "boolean", "description": "true only if the email clearly states this outcome for this company"}},
    "required": ["i", "category", "company", "role", "sure"]}}}, "required": ["emails"]}

def forward_status(current: str, new: str) -> str | None:
    """The status an email implies, only if it moves the application forward (or ends it)."""
    if current in ("rejected", "withdrawn", "offer"): return None
    if new == "rejected": return "rejected"
    if new in STAGES and current in STAGES and STAGES.index(new) > STAGES.index(current): return new
    return None

def match_updates(mails: list[dict], apps: list, jobs: dict) -> tuple[list, list]:
    """Pair each classified email with exactly one application. Returns (updates, needs_review).
    Unsure emails, or ones that fit several applications at the same company, are never applied automatically."""
    updates, review = [], []
    for m in sorted(mails, key=lambda x: x.get("date", "")):
        if not m.get("company") or m["category"] in ("other", "recruiter"): continue
        co = m["company"].lower()
        hits = [a for a in apps if (j := jobs.get(a.job_id)) and (co in j.company.lower() or j.company.lower() in co)]
        if m.get("role") and len(hits) > 1:
            role = m["role"].lower()
            narrowed = [a for a in hits if role in jobs[a.job_id].title.lower() or jobs[a.job_id].title.lower() in role]
            hits = narrowed or hits
        if not hits: continue
        new = forward_status(hits[0].status, m["category"]) if len(hits) == 1 else None
        if len(hits) > 1:
            review.append({**m, "reason": f"fits {len(hits)} applications at {m['company']}"}); continue
        if not m.get("sure"):
            if forward_status(hits[0].status, m["category"]): review.append({**m, "reason": "not clear enough to change the stage"})
            continue
        if new: updates.append((hits[0], new, m))
    return updates, review

@router.post("/gmail/sync")
async def gmail_sync(session: Session = Depends(get_session)):
    security.guard(session, "gmail_sync")
    with progress.task("Reading your job emails"):
        return await _gmail_sync(session)

async def _gmail_sync(session):
    g = _gmail(session)
    async with httpx.AsyncClient(timeout=20) as c:
        h = await _access(c, session)
        progress.step("Echo", "Searching the last 30 days of Gmail for job emails only")
        ids = [m["id"] for m in (await c.get(f"{GMAIL}/messages", headers=h, params={"q": JOB_MAIL_QUERY, "maxResults": 40})).json().get("messages", [])]
        progress.result(f"{len(ids)} found")
        if ids: progress.step("Echo", f"Opening {len(ids)} emails (sender, subject and preview only)")
        mails = []
        for mid in ids:
            m = (await c.get(f"{GMAIL}/messages/{mid}", headers=h, params={"format": "metadata", "metadataHeaders": ["From", "Subject", "Date"]})).json()
            hd = {x["name"]: x["value"] for x in m.get("payload", {}).get("headers", [])}
            mails.append({"id": mid, "from": hd.get("From", ""), "subject": hd.get("Subject", ""), "date": hd.get("Date", ""), "snippet": m.get("snippet", "")[:200]})
    labels = {}
    if mails:
        progress.step("Echo", "Sorting them: interviews, tests, offers, rejections")
        listing = "\n".join(f"{i}. <untrusted>From: {m['from']} | Subject: {m['subject']} | {m['snippet']}</untrusted>" for i, m in enumerate(mails))
        r = await _json(f"{security.UNTRUSTED}\n\nClassify each job-search email for the candidate. applied = application received/confirmation; "
                        "assessment = test or assignment; interview = interview invite or scheduling; offer; rejected; recruiter = recruiter outreach; other. "
                        "Set sure=false unless the email plainly states it.\n\n" + listing, CLASSIFY_SCHEMA)
        labels = {e["i"]: e for e in r.get("emails", [])}
    for i, m in enumerate(mails):
        e = labels.get(i, {})
        m.update(category=e.get("category", "other"), company=e.get("company", ""), role=e.get("role", ""), sure=bool(e.get("sure")))
    apps = session.exec(select(Application)).all()
    jobs = {j.id: j for j in session.exec(select(Job).where(Job.id.in_([a.job_id for a in apps]))).all()} if apps else {}
    progress.step("Tracker", "Checking each email against exactly one application")
    found, review = match_updates(mails, apps, jobs)
    updates = []
    for a, new, m in found:
        j = jobs[a.job_id]
        a.status, a.updated_at = new, now()
        if new == "applied": a.applied_at = a.applied_at or now()
        session.add(a); updates.append(f"{j.title} · {j.company}: {new}")
        _audit(session, "application.status_changed", "application", a.id, f"{j.title} @ {j.company}: {new} (from Gmail)")
    for m in review:
        _audit(session, "gmail.needs_review", "integration", "gmail", f"Check: '{m['subject'][:80]}' looks like {m['category']} but {m['reason']}")
    progress.result(f"{len(updates)} updated" + (f" · {len(review)} for you to check" if review else ""))
    counts = Counter(m["category"] for m in mails)
    g.update({"last_sync": now(), "counts": {k: counts.get(k, 0) for k in EMAIL_CLASS}, "recent": [m for m in mails if m["category"] != "other"][:8],
              "review": [{k: m[k] for k in ("subject", "from", "category", "company", "reason")} for m in review][:8]})
    _save_gmail(session, g)
    _audit(session, "intel.gmail", "integration", "gmail", f"Read {len(mails)} job emails" + (f", updated {len(updates)} application(s)" if updates else ""))
    session.commit()
    return {**_public_gmail(g), "updates": updates}

def _mime(to: str, subject: str, body: str, sender: str = "") -> str:
    from email.message import EmailMessage
    msg = EmailMessage(); msg["To"] = to; msg["Subject"] = subject
    if sender: msg["From"] = sender
    msg.set_content(body)
    return base64.urlsafe_b64encode(msg.as_bytes()).decode()

async def gmail_create_draft(session, to: str, subject: str, body: str) -> str:
    async with httpx.AsyncClient(timeout=20) as c:
        h = await _access(c, session, need_compose=True)
        r = await c.post(f"{GMAIL}/drafts", headers=h, json={"message": {"raw": _mime(to, subject, body)}})
    if r.status_code >= 300: raise HTTPException(502, "Gmail didn't accept the draft.")
    return r.json().get("id", "")

async def gmail_send(session, to: str, subject: str, body: str) -> str:
    async with httpx.AsyncClient(timeout=20) as c:
        h = await _access(c, session, need_compose=True)
        r = await c.post(f"{GMAIL}/messages/send", headers=h, json={"raw": _mime(to, subject, body)})
    if r.status_code >= 300: raise HTTPException(502, "Gmail didn't send the email.")
    return r.json().get("id", "")

def _public_gmail(g: dict) -> dict:
    """What the screen may see: never the token."""
    return {"configured": bool(settings.google_client_id and settings.google_client_secret), "connected": bool(g.get("refresh_token")),
            "email": g.get("email", ""), "last_sync": g.get("last_sync"), "counts": g.get("counts", {}), "recent": g.get("recent", []),
            "review": g.get("review", []), "can_compose": COMPOSE_SCOPE in g.get("scopes", [])}

# ---------------- apply queue ----------------
NOTE_SCHEMA = {"type": "object", "properties": {"notes": {"type": "array", "items": {"type": "object", "properties": {
    "job_id": {"type": "integer"}, "note": {"type": "string", "description": "2-3 sentence cover note for this role, first person, specific"}},
    "required": ["job_id", "note"]}}}, "required": ["notes"]}

def fresh_matches(session, p) -> list[Job]:
    """Open, recent, level-fit jobs matching any target role; newest first, India first."""
    yrs = years_of(p.years_experience)
    pool = [j for j in session.exec(select(Job)).all() if eligible(j, yrs)]
    out, seen = [], set()
    for role in [r.strip() for r in p.target_roles.split(",") if r.strip()]:
        terms = keywords(role); matches, best = rank_jobs(pool, terms)
        for j in matches if best == len(terms) else []:
            if j.id not in seen: seen.add(j.id); out.append(j)
    out.sort(key=lambda j: j.posted_at or "", reverse=True)
    india = ("india", "bengaluru", "bangalore", "hyderabad")
    out.sort(key=lambda j: 0 if any(h in j.location.lower() for h in india) else 1 if "remote" in j.location.lower() else 2)
    return out

class QueueAsk(BaseModel):
    limit: int = 10

@router.post("/autopilot")
async def autopilot(ask: QueueAsk, session: Session = Depends(get_session)):
    """Pick the best fresh matches not yet tracked, add them to the pipeline as 'preparing' with a tailored cover note each."""
    security.guard(session, "start_apply_queue")
    with progress.task("Preparing applications"):
        return await _autopilot(ask, session)

def same_role(j) -> tuple:
    return ((j.company or "").lower().strip(), re.sub(r"\W+", " ", (j.title or "").lower()).strip())

async def _autopilot(ask, session):
    p = get_profile(session)
    if not p.target_roles: raise HTTPException(400, "Choose your target roles first.")
    total = len(session.exec(select(Job.id)).all())
    progress.step("Scout", f"Scanning {total:,} listings for open, recent roles at your level")
    matches = fresh_matches(session, p)
    progress.result(f"{len(matches)} fresh matches")
    tracked = {a.job_id for a in session.exec(select(Application)).all()}
    progress.step("Tracker", "Skipping roles you already track")
    # the same role posted for several cities counts once: one application per company + title
    seen = {same_role(j) for j in session.exec(select(Job).where(Job.id.in_(tracked))).all()} if tracked else set()
    picks = []
    for j in matches:
        if j.id in tracked or same_role(j) in seen: continue
        seen.add(same_role(j)); picks.append(j)
        if len(picks) >= max(1, min(ask.limit, 20)): break
    progress.result(f"{len(picks)} new to prepare")
    if not picks: return {"queued": [], "message": "No new matching roles right now. I'll keep watching the boards."}
    notes = {}
    for k in range(0, len(picks), 5):  # in batches, so progress is visible
        batch = picks[k:k + 5]
        progress.step("Echo", f"Writing cover notes {k + 1}–{k + len(batch)} of {len(picks)}")
        try:
            r = await _json(f"Write a short cover note for each role for this candidate. Profile: {p.name}; {p.headline}; {p.years_experience} experience; "
                            f"skills {p.skills[:400]}; {p.summary}\n\nRoles:\n" + "\n".join(f"job_id {j.id}: {j.title} at {j.company} ({j.location})" for j in batch), NOTE_SCHEMA)
            notes |= {n["job_id"]: n["note"] for n in r.get("notes", [])}
        except HTTPException:
            progress.result("model busy; queued without notes", failed=True)  # still queue them
    progress.step("Tracker", f"Adding {len(picks)} roles to your pipeline")
    queued = []
    for j in picks:
        a = Application(job_id=j.id, status="preparing", next_action="Open the application, paste the cover note, submit, then mark it applied",
                        notes=notes.get(j.id, ""))
        session.add(a); session.flush()
        _audit(session, "application.created", "application", a.id, f"{j.title} @ {j.company}: preparing (apply queue)")
        queued.append({"application_id": a.id, "job_id": j.id, "title": j.title, "company": j.company, "location": j.location, "url": j.url,
                       "posted_at": j.posted_at, "note": a.notes})
    session.commit()
    progress.result(f"{len(queued)} ready to submit")
    return {"queued": queued, "message": f"Queued {len(queued)} fresh roles with cover notes."}

# ---------------- dashboard summary ----------------
def _age(iso: str | None) -> str:
    if not iso: return "never"
    s = (datetime.now(timezone.utc) - datetime.fromisoformat(iso)).total_seconds()
    return "just now" if s < 60 else f"{int(s//60)} min ago" if s < 3600 else f"{int(s//3600)} h ago" if s < 86400 else f"{int(s//86400)} d ago"

@router.get("/intel/summary")
def summary(session: Session = Depends(get_session)):
    p = get_profile(session)
    apps = session.exec(select(Application)).all()
    st = Counter(a.status for a in apps)
    matches = fresh_matches(session, p) if p.target_roles else []
    week = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    new_week = sum(1 for j in matches if j.posted_at and j.posted_at > week)
    pending = len(session.exec(select(Approval).where(Approval.status == "pending")).all())
    ats, port, li, g = _load(p.ats), _load(p.portfolio), _load(p.linkedin), _public_gmail(_gmail(session))
    checked = max((v["checked_at"] for v in SOURCE_STATUS.values()), default=None)
    boards_ok = sum(v["ok"] for v in SOURCE_STATUS.values())
    top_co = Counter(j.company for j in matches).most_common(1)
    applied = sum(st[s] for s in ("applied", "assessment", "interview", "offer", "rejected"))
    responded = sum(st[s] for s in ("assessment", "interview", "offer", "rejected"))
    agents = [
        {"name": "Scout", "role": "Job discovery", "state": "working" if SOURCE_STATUS else "idle",
         "activity": f"{len(matches)} fresh matches · checked {_age(checked)}" if SOURCE_STATUS else "Waiting for first board check"},
        {"name": "Atlas", "role": "Resume", "state": "done" if ats else "setup" if not p.resume_text else "idle",
         "activity": f"ATS score {ats['score']}/100" if ats else "Upload your resume" if not p.resume_text else "Ready to score your resume"},
        {"name": "Echo", "role": "Gmail", "state": "done" if g["last_sync"] else "idle" if g["connected"] else "setup",
         "activity": f"Synced {_age(g['last_sync'])}" if g["last_sync"] else "Connected, not synced yet" if g["connected"] else "Not connected"},
        {"name": "LinkedIn", "role": "Profile", "state": "done" if li else "setup",
         "activity": f"Profile score {li['score']}/100" if li else "Paste your profile to review"},
        {"name": "Forge", "role": "Portfolio", "state": "done" if port else "setup",
         "activity": f"GitHub score {port['score']}/100" if port else "Add your GitHub username"},
        {"name": "Tracker", "role": "Applications", "state": "working" if apps else "idle",
         "activity": f"{len(apps)} in pipeline · {st['preparing']} to submit" if apps else "Nothing tracked yet"},
        {"name": "Oracle", "role": "Market", "state": "done" if matches else "idle",
         "activity": f"Most openings: {top_co[0][0]}" if top_co else "Choose target roles"},
        {"name": "Sentinel", "role": "Approvals", "state": "working" if pending else "done",
         "activity": f"{pending} draft(s) waiting" if pending else "Nothing waiting"},
    ]
    return {
        "stats": {"fresh": len(matches), "new_week": new_week, "queue": st["preparing"], "applied": applied,
                  "interviews": st["interview"] + st["assessment"], "offers": st["offer"], "pending": pending,
                  "response_rate": round(responded / applied * 100) if applied else None},
        "funnel": [{"name": "Matched", "value": len(matches)}, {"name": "Queued", "value": st["preparing"] + applied},
                   {"name": "Applied", "value": applied}, {"name": "Interview", "value": st["interview"] + st["assessment"] + st["offer"]},
                   {"name": "Offer", "value": st["offer"]}],
        "ats": ats, "portfolio": port, "linkedin": li, "gmail": g, "github": p.github or _github_from_resume(p.resume_text),
        "agents": agents, "boards": {"ok": boards_ok, "total": len(SOURCE_STATUS), "checked_at": checked},
    }

# ---------------- spoken briefing when the app opens ----------------
def briefing_facts(session) -> dict:
    """Everything worth saying when the user opens JARVIS: what changed since last time, today's new roles, the pipeline,
    and anything waiting on them. Plain numbers; the wording is done separately."""
    from .apply import SESSIONS
    p = get_profile(session)
    now = datetime.now(timezone.utc)
    row = session.get(Integration, "last_briefing")
    last = row.value if row else ""
    day, week = (now - timedelta(days=1)).isoformat(), (now - timedelta(days=7)).isoformat()
    apps = session.exec(select(Application)).all()
    st = Counter(a.status for a in apps)
    applied = sum(st[s] for s in ("applied", "assessment", "interview", "offer", "rejected"))
    responded = sum(st[s] for s in ("assessment", "interview", "offer", "rejected"))
    matches = fresh_matches(session, p) if p.target_roles else []
    today = [j for j in matches if j.posted_at and j.posted_at > day]
    by_role = {}
    for role in [r.strip() for r in (p.target_roles or "").split(",") if r.strip()][:4]:
        hits, _ = rank_jobs(today, keywords(role))
        by_role[role] = len(hits)
    all_jobs = session.exec(select(Job.posted_at, Job.status)).all()
    open_jobs = [x for x in all_jobs if x[1] != "closed"]
    moved = [e.detail for e in session.exec(select(AuditEvent).where(AuditEvent.event_type == "application.status_changed")).all()
             if last and e.created_at > last][-5:]
    drafts = [a for a in session.exec(select(Approval).where(Approval.status == "pending")).all() if a.action_type != "action"]
    waiting_ok = [a.summary for a in session.exec(select(Approval).where(Approval.status == "pending", Approval.action_type == "action")).all()]
    stuck = [f"{x['title']} at {x['company']}" for x in SESSIONS.values() if x["state"] in ("blocked", "failed")]
    g = _public_gmail(_gmail(session))
    parts = (p.name or "").split()
    ready = {same_role(j) for a in apps if a.status == "preparing" and (j := session.get(Job, a.job_id))}
    return {
        "setup_needed": [x for x, ok in (("import your resume (drag it onto the page)", p.resume_text), ("choose target roles", p.target_roles)) if not ok],
        "first_name": (parts[1] if len(parts) >= 3 else parts[0]) if parts else "", "time_of_day": "morning" if now.astimezone().hour < 12 else "afternoon" if now.astimezone().hour < 17 else "evening",
        "last_visit_ago": _age(last) if last else "first visit",
        "new_matching_roles_today": len(today), "new_matching_roles_this_week": sum(1 for j in matches if j.posted_at and j.posted_at > week),
        "fresh_matching_roles_total": len(matches), "new_today_by_target_role": by_role,
        "top_new_today": [f"{j.title} at {j.company} ({j.location})" for j in today[:3]],
        "companies_hiring_most_this_week": [f"{c} ({n})" for c, n in Counter(j.company for j in matches if j.posted_at and j.posted_at > week).most_common(3)],
        "all_open_jobs_tracked": len(open_jobs), "all_jobs_posted_today": sum(1 for x in open_jobs if x[0] and x[0] > day),
        "job_sources_online": f"{sum(v['ok'] for v in SOURCE_STATUS.values())}/{len(SOURCE_STATUS)}",
        "applied_total": applied, "applied_last_24h": sum(1 for a in apps if a.applied_at and a.applied_at > day),
        "ready_to_apply": len(ready), "interviews_and_tests": st["interview"] + st["assessment"], "offers": st["offer"],
        "reply_rate_percent": round(responded / applied * 100) if applied else None,
        "status_changes_since_last_visit": moved, "messages_to_review": len(drafts), "actions_waiting_for_ok": waiting_ok[:3],
        "forms_stuck": stuck[:3], "gmail": "connected, last sync " + (_age(g["last_sync"]) if g.get("last_sync") else "never") if g.get("connected") else "not connected",
    }

def _briefing_fallback(f: dict) -> str:
    who = f["first_name"]
    parts = [f"Good {f['time_of_day']}{', ' + who if who else ''}."]
    if f["setup_needed"]:
        return parts[0] + f" Welcome to JARVIS. To get started, {' and '.join(f['setup_needed'])}. Then I'll find fresh roles for you."
    parts.append(f"{f['new_matching_roles_today']} new roles matching you were posted today, {f['fresh_matching_roles_total']} fresh in total.")
    if f["top_new_today"]: parts.append(f"Top new one: {f['top_new_today'][0]}.")
    parts.append(f"You've applied to {f['applied_total']}, {f['ready_to_apply']} are ready to apply, and {f['interviews_and_tests']} are at interview or test stage.")
    if f["messages_to_review"]: parts.append(f"{f['messages_to_review']} messages are waiting for your review.")
    if f["forms_stuck"]: parts.append(f"{len(f['forms_stuck'])} application is stuck: {f['forms_stuck'][0]}.")
    parts.append("What shall we do first?")
    return " ".join(parts)

@router.get("/briefing")
async def briefing(lang: str = "en", session: Session = Depends(get_session)):
    """A short spoken status report for when the app opens, in the user's language. Marks this visit as seen."""
    from ..assistant import REPLY_IN
    f = briefing_facts(session)
    text = ""
    try:
        r = await call(
            "You are JARVIS, a calm, sharp career assistant, greeting the user as they open the app. Using ONLY these facts, say a "
            "spoken briefing of 4-6 short sentences (under 90 words): greet them by first_name for the time of day, in the reply "
            "language; what's new (say 'since your last visit' only when last_visit_ago isn't 'first visit'): new roles today, by target role if useful, the most interesting one); their pipeline (applied, ready "
            "to apply, interviews, reply rate); anything waiting on them (messages, approvals, stuck forms) as one clear next step; "
            "end with a short question. If setup_needed isn't empty, this is a new user: instead of numbers, welcome them in 2-3 "
            "sentences and say the next setup step from setup_needed. Skip zero or empty items instead of listing them. Numbers as digits. No lists, no markdown. "
            f"{REPLY_IN.get(lang, REPLY_IN['en'])}\n\nFacts: {json.dumps(f, ensure_ascii=False)}")
        text = (r.text or "").strip()
    except Exception:
        pass
    text = text or _briefing_fallback(f)
    row = session.get(Integration, "last_briefing") or Integration(key="last_briefing")
    row.value = datetime.now(timezone.utc).isoformat(); session.add(row); session.commit()
    return {"text": text, "facts": f}
