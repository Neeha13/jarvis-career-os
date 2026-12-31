"""Assisted applying: JARVIS fills the real application form in a browser window and the user presses Submit.

The user's standard answers (phone, notice period, CTC, work authorisation...) are saved once here and reused on
every form. When the company's thank-you page appears, the application is marked applied automatically.
"""
import asyncio
import base64
import json
import re
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlmodel import Session, select
from ..assistant import get_profile
from ..database import engine, get_session
from ..integrations import applier
from .. import progress, security
from ..models import Application, AuditEvent, Integration, Job
from urllib.parse import urlencode
from ..integrations.jobs import job_description
from ..models import Approval
from .intel import _json

router = APIRouter(prefix="/api")
MAX_UPLOAD_BYTES = 8_000_000

# key, label, hint. Shown as the one-time "application answers" form.
ANSWER_FIELDS = [
    ("first_name", "First name", ""), ("last_name", "Last name", ""), ("email", "Email", "you@example.com"),
    ("phone", "Phone", "+91 98xxxxxxxx"), ("location", "Current city", "Hyderabad"), ("country", "Country", "India"),
    ("linkedin", "LinkedIn URL", "https://linkedin.com/in/..."), ("github", "GitHub URL", "https://github.com/..."),
    ("portfolio", "Website / portfolio", "optional"), ("current_company", "Current company", ""), ("current_title", "Current job title", ""),
    ("years", "Years of experience", "e.g. 1"), ("notice_period", "Notice period", "e.g. 30 days / Immediate"),
    ("current_ctc", "Current CTC", "e.g. 6 LPA"), ("expected_ctc", "Expected CTC", "e.g. 10 LPA"),
    ("work_authorized", "Authorised to work in India?", "Yes / No"), ("needs_sponsorship", "Need visa sponsorship?", "Yes / No"),
    ("relocate", "Willing to relocate?", "Yes / No"), ("gender", "Gender (optional)", "leave blank to answer yourself"),
]
COVER_RE = re.compile(r"cover letter|additional information|anything else|why (do you want|are you interested|.*(join|this role|this position))", re.I)
FILL_SCHEMA = {"type": "object", "properties": {"answers": {"type": "array", "items": {"type": "object", "properties": {
    "key": {"type": "string"}, "value": {"type": "string", "description": "the answer; for choices, exactly one of the options; empty if unknown"},
    "sure": {"type": "boolean", "description": "true only if the answer is stated in or directly follows from the resume/answers"}},
    "required": ["key", "value", "sure"]}}}, "required": ["answers"]}

# application id -> what the browser is doing with it (shown on each card)
SESSIONS: dict[int, dict] = {}
# application id -> the form's questions and the values last seen on it (to learn from once it's submitted)
SNAPSHOTS: dict[int, dict] = {}
SHEETS: dict[int, list] = {}
PAGES: dict[int, object] = {}  # the open browser tab of each filled form, for spoken commands (submit, click, change an answer)   # what was in each form, so the user can apply in their own browser if the portal refuses

def now(): return datetime.now(timezone.utc).isoformat()

def _audit(session, kind, ident, detail):
    session.add(AuditEvent(event_type=kind, entity_type="application", entity_id=str(ident), detail=detail))

def load_answers(session) -> dict:
    row = session.get(Integration, "apply_answers")
    return json.loads(row.value) if row else {}

def known(p, saved: dict) -> dict:
    """Saved answers, with gaps filled from the profile where the profile clearly knows."""
    parts = (p.name or "").split()
    gh = saved.get("github") or (p.github and (p.github if p.github.startswith("http") else f"https://github.com/{p.github}"))
    yrs = re.search(r"\d+(\.\d+)?", p.years_experience or "")
    base = {"first_name": parts[0] if parts else "", "last_name": " ".join(parts[1:]) if len(parts) > 1 else "",
            "github": gh or "", "years": yrs.group(0) if yrs else "", "country": "India",
            "location": (p.target_locations or "").split(",")[0].strip() if p.target_locations else ""}
    out = {**base, **{k: v for k, v in saved.items() if str(v).strip()}}
    out["full_name"] = f"{out.get('first_name', '')} {out.get('last_name', '')}".strip() or p.name
    if not out.get("portfolio") and out.get("github"): out["portfolio"] = out["github"]
    return {k: str(v).strip() for k, v in out.items() if str(v).strip()}

@router.get("/apply/answers")
def get_answers(session: Session = Depends(get_session)):
    p, saved = get_profile(session), load_answers(session)
    r = applier.resume_path()
    return {"fields": [{"key": k, "label": l, "hint": h} for k, l, h in ANSWER_FIELDS], "answers": {**known(p, saved), **saved},
            "resume_file": r.name if r else "",
            "ready": bool(r) and all(known(p, saved).get(k) for k in ("first_name", "email", "phone"))}

@router.put("/apply/answers")
def put_answers(data: dict, session: Session = Depends(get_session)):
    allowed = {k for k, _, _ in ANSWER_FIELDS}
    saved = {k: str(v).strip()[:300] for k, v in data.get("answers", {}).items() if k in allowed}
    row = session.get(Integration, "apply_answers") or Integration(key="apply_answers")
    row.value, row.updated_at = json.dumps(saved), now()
    session.add(row); session.commit()
    return get_answers(session)

class FileUp(BaseModel):
    filename: str
    data: str

@router.post("/apply/resume-file")
def resume_file(up: FileUp, session: Session = Depends(get_session)):
    """Keep the actual resume file so it can be attached to applications (does not touch the profile)."""
    try: raw = base64.b64decode(up.data)
    except Exception: raise HTTPException(400, "data must be base64")
    if len(raw) > MAX_UPLOAD_BYTES: raise HTTPException(413, "File too large (max 8 MB)")
    if not up.filename.lower().endswith((".pdf", ".docx", ".doc")): raise HTTPException(415, "Attach a PDF or Word resume")
    applier.save_resume(up.filename, raw)
    return get_answers(session)

# ---------------- answer memory ----------------
# Answers the user gave on earlier forms (the pink fields they filled), reused when the same question comes up again.
def _kv(session, key) -> dict:
    row = session.get(Integration, key)
    return json.loads(row.value) if row else {}

def _put(session, key, value: dict):
    row = session.get(Integration, key) or Integration(key=key)
    row.value, row.updated_at = json.dumps(value), now()
    session.add(row); session.commit()

def remember_from(fields: list, read: list, company: str, answers: dict) -> dict:
    """Question -> answer pairs worth keeping from a submitted form. Skips consent, files, the cover note, things the
    saved answers already cover, and anything specific to this company ("Why Razorpay?")."""
    val = {r["key"]: r["value"] for r in read}
    co = (company or "").lower().split()[0] if company else ""
    out = {}
    for f in fields:
        lab = f.get("label") or ""
        if f["kind"] == "file" or not lab or NEVER(lab) or COVER_RE.search(lab): continue
        k = applier.rule_key(lab)
        if k and answers.get(k): continue
        if f["kind"] in ("radio", "checkbox"):
            picked = [o for o, key in zip(f["options"], f["keys"]) if val.get(key) == "checked"]
            if f["kind"] == "checkbox" or len(picked) != 1: continue
            v = picked[0]
        else:
            v = val.get(f["key"], "")
        if not v or len(v) > 400: continue
        if co and len(co) > 2 and (co in lab.lower() or co in v.lower()): continue
        out[applier.norm_label(lab)] = {"label": lab[:160], "value": v, "kind": f["kind"]}
    return out

def learn(app_id: int, company: str):
    """Save what the user's submitted form said, so the next form with the same questions is filled for them."""
    snap = SNAPSHOTS.pop(app_id, None)
    if not snap: return 0
    with Session(engine) as s:
        p = get_profile(s)
        new = remember_from(snap["fields"], snap["read"], company, known(p, load_answers(s)))
        mem = _kv(s, "answer_memory")
        for k, v in new.items():
            mem[k] = {**v, "uses": mem.get(k, {}).get("uses", 0), "from": company, "at": now()}
        _put(s, "answer_memory", mem)
    return len(new)

def recall(mem: dict, f: dict) -> str | None:
    m = mem.get(applier.norm_label(f.get("label", "")))
    if not m: return None
    if f["options"] and not applier.pick_option(m["value"], f["options"]): return None  # choices changed: don't force it
    return m["value"]

@router.get("/apply/memory")
def get_memory(session: Session = Depends(get_session)):
    mem = _kv(session, "answer_memory")
    return sorted(({"key": k, **v} for k, v in mem.items()), key=lambda x: x.get("at", ""), reverse=True)

class MemoryEdit(BaseModel):
    value: str

@router.patch("/apply/memory/{key:path}")
def edit_memory(key: str, edit: MemoryEdit, session: Session = Depends(get_session)):
    mem = _kv(session, "answer_memory")
    if key not in mem: raise HTTPException(404, "Not in memory")
    mem[key]["value"], mem[key]["at"] = edit.value.strip()[:400], now()
    _put(session, "answer_memory", mem); return get_memory(session)

@router.delete("/apply/memory/{key:path}")
def forget_memory(key: str, session: Session = Depends(get_session)):
    mem = _kv(session, "answer_memory"); mem.pop(key, None)
    _put(session, "answer_memory", mem); return get_memory(session)

# ---------------- recruiter contacts & outreach ----------------
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

def linkedin_search(company: str) -> str:
    return "https://www.linkedin.com/search/results/people/?" + urlencode({"keywords": f"{company} recruiter OR \"talent acquisition\""})

@router.get("/apply/{app_id}/contacts")
async def contacts(app_id: int, session: Session = Depends(get_session)):
    """Where to reach the hiring side: emails printed in the posting, people the user saved for this company,
    and a LinkedIn people-search link (opened in the user's own browser; JARVIS doesn't scrape LinkedIn)."""
    a = session.get(Application, app_id)
    job = session.get(Job, a.job_id) if a else None
    if not job: raise HTTPException(404, "Application not found")
    try: text = await job_description(job); session.add(job); session.commit()
    except Exception: text = job.description or ""
    posted = posted_emails(text)
    return {"company": job.company, "linkedin_search": linkedin_search(job.company), "posting_emails": posted,
            "people": _kv(session, "contacts").get(job.company.lower(), [])}

SKIP_EMAIL = re.compile(r"^(no-?reply|privacy|accommodation|accessibility|dpo|legal|gdpr|security|abuse|support)", re.I)

# words just before an address that mean it isn't for applicants (e.g. "need an accommodation? contact hr@...")
NOT_FOR_APPLYING = re.compile(r"accommodat|disabilit|privacy|personal data|data protection|fraud|scam|phishing|"
                              r"equal (employment )?opportunit|\beeo|report (any|a|this)|grievance|whistle", re.I)

def posted_emails(text: str) -> list[str]:
    """Addresses a posting gives for applying or questions; skips ones meant for accommodations, privacy or fraud reports."""
    found = set()
    for m in EMAIL_RE.finditer(text or ""):
        e = m.group(0).lower().rstrip(".")
        if SKIP_EMAIL.match(e) or NOT_FOR_APPLYING.search(text[max(0, m.start() - 200):m.start()]): continue
        found.add(e)
    return sorted(found)

def role_search(company: str, title: str) -> str:
    """People at the company doing this kind of work (likely the hiring team)."""
    core = re.sub(r"\b(senior|sr|junior|jr|i{1,3}|\d)\b|[,(].*$", "", title, flags=re.I).strip()
    return "https://www.linkedin.com/search/results/people/?" + urlencode({"keywords": f"{company} {core or title}"})

@router.get("/outreach")
async def outreach_list(session: Session = Depends(get_session)):
    """One row per company you're applying to: people you saved, hiring emails the company published in its postings,
    LinkedIn searches to find the recruiter and hiring team, and whether the note/email were written or sent.
    Names and personal emails are never scraped or guessed: they come from the company's postings or from you."""
    apps = session.exec(select(Application).where(Application.status.in_(["preparing", "applied", "assessment", "interview"]))).all()
    jobs = {j.id: j for j in session.exec(select(Job).where(Job.id.in_([a.job_id for a in apps]))).all()} if apps else {}
    need = [j for j in jobs.values() if not j.description and j.source == "Greenhouse"][:25]
    if need:  # read full postings of tracked roles once, to find published hiring emails
        progress.step("LinkedIn", f"Reading {len(need)} job posts for published hiring contacts")
        for j in need:
            try: await job_description(j); session.add(j)
            except Exception: pass
        session.commit(); progress.result("done")
    book = _kv(session, "contacts")
    drafts = [json.loads(x.payload or "{}") | {"status": x.status} for x in session.exec(select(Approval)).all() if x.action_type in ("email_draft", "linkedin_draft")]
    by_co: dict[str, dict] = {}
    for a in apps:
        j = jobs.get(a.job_id)
        if not j: continue
        key = j.company.lower()
        row = by_co.setdefault(key, {"company": j.company, "roles": [], "people": book.get(key, []), "emails": set(),
                                     "linkedin_recruiters": linkedin_search(j.company), "note": "none", "email": "none"})
        row["roles"].append({"application_id": a.id, "job_id": j.id, "title": j.title, "status": a.status,
                             "linkedin_team": role_search(j.company, j.title)})
        row["emails"] |= set(posted_emails(j.description))
        for d in drafts:
            if d.get("job_id") == j.id:
                k = "note" if d.get("kind") == "linkedin" else "email"
                row[k] = "sent" if d["status"] == "approved" else "drafted" if row[k] != "sent" and d["status"] == "pending" else row[k]
    # published addresses in any other stored posting of the same company
    for j in session.exec(select(Job).where(Job.description != "")).all():
        if j.company.lower() in by_co: by_co[j.company.lower()]["emails"] |= set(posted_emails(j.description))
    rows = [{**r, "emails": sorted(r["emails"])} for r in by_co.values()]
    rows.sort(key=lambda r: (-len(r["people"]) - len(r["emails"]), r["company"].lower()))
    return {"companies": rows, "people": sum(len(r["people"]) for r in rows), "emails": sum(len(r["emails"]) for r in rows)}

class Contact(BaseModel):
    company: str
    name: str = ""
    title: str = ""
    linkedin: str = ""
    email: str = ""

@router.post("/apply/contacts")
def add_contact(c: Contact, session: Session = Depends(get_session)):
    if not (c.name.strip() or c.email.strip()): raise HTTPException(400, "Add at least a name or an email")
    if c.email and not EMAIL_RE.fullmatch(c.email.strip()): raise HTTPException(400, "That email doesn't look right")
    book = _kv(session, "contacts"); key = c.company.strip().lower()
    people = [x for x in book.get(key, []) if not (x["name"] == c.name.strip() and x["email"] == c.email.strip())]
    people.insert(0, {k: v.strip()[:200] for k, v in c.model_dump().items() if k != "company"})
    book[key] = people[:10]; _put(session, "contacts", book)
    return people

async def outreach(session, a, job) -> int:
    """Write a LinkedIn note and an email for this role (once), addressed to a saved recruiter if there is one.
    They wait in Messages for the user to review and send."""
    from .assistant import DraftAsk, write_draft
    have = {json.loads(x.payload or "{}").get("kind") for x in session.exec(select(Approval)).all()
            if json.loads(x.payload or "{}").get("job_id") == job.id}
    person = (_kv(session, "contacts").get(job.company.lower()) or [{}])[0]
    made = 0
    for kind in ("linkedin", "email"):
        if kind in have: continue
        try:
            d = await write_draft(DraftAsk(kind=kind, job_id=job.id, recipient=person.get("name", ""),
                                           notes="I am applying for this role through the careers site; ask to be considered and offer a short call."), session)
        except HTTPException:
            continue
        extra = {"to": person.get("email", "")} if kind == "email" else {"profile": person.get("linkedin", "") or linkedin_search(job.company)}
        d.payload = json.dumps({**json.loads(d.payload), **{k: v for k, v in extra.items() if v}}); session.add(d); session.commit()
        made += 1
    return made

@router.post("/apply/{app_id}/outreach")
async def write_outreach(app_id: int, session: Session = Depends(get_session)):
    a = session.get(Application, app_id)
    job = session.get(Job, a.job_id) if a else None
    if not job: raise HTTPException(404, "Application not found")
    security.guard(session, "write_outreach")
    with progress.task("Writing outreach"):
        progress.step("LinkedIn", f"Writing a LinkedIn note and email for {job.company}")
        n = await outreach(session, a, job)
        progress.result(f"{n} drafts" if n else "already drafted")
    return {"drafts": n}

@router.get("/apply/sessions")
def sessions():
    return SESSIONS

class FillAsk(BaseModel):
    application_ids: list[int]   # exactly which applications the user OK'd (max 5)
    outreach: bool = True        # also draft a LinkedIn note + recruiter email for each role

def all_waiting(session) -> list[int]:
    """Prepared applications whose form isn't already open, oldest first."""
    busy = {i for i, s in SESSIONS.items() if s["state"] in ("filling", "waiting", "submitting")}
    rows = session.exec(select(Application).where(Application.status == "preparing").order_by(Application.id)).all()
    return [a.id for a in rows if a.id not in busy]

def next_waiting(session, n: int) -> list[int]:
    return all_waiting(session)[:max(1, min(n, 5))]

@router.post("/apply/fill")
async def fill(ask: FillAsk, session: Session = Depends(get_session)):
    """Open and fill exactly these applications in the browser, one tab each. The user's click on them is the approval
    (execute level: it puts their details and resume into a company's form). Submit is pressed only by the user,
    or by JARVIS when the user says to (submit_now)."""
    security.guard(session, "fill_applications")
    if not ask.application_ids: raise HTTPException(400, "Choose which applications to fill.")
    ask.application_ids = ask.application_ids[:5]
    with progress.task("Filling applications"):
        return await _fill(ask, session)

def fill_setup_missing(session) -> str:
    """What the one-time setup still lacks before any form can be filled ('' when ready)."""
    answers = known(get_profile(session), load_answers(session))
    missing = [l for k, l, _ in ANSWER_FIELDS if k in ("first_name", "email", "phone") and not answers.get(k)]
    if not applier.resume_path(): missing.insert(0, "your resume file")
    return f"Add {', '.join(missing)} in Application answers first." if missing else ""

async def _fill(ask, session):
    if (why := fill_setup_missing(session)): raise HTTPException(400, why)
    p, saved = get_profile(session), load_answers(session)
    answers = known(p, saved)
    resume = applier.resume_path()
    apps = [a for a in (session.get(Application, i) for i in ask.application_ids) if a]
    if not apps: return {"results": [], "message": "Nothing waiting to apply. Prepare more applications first."}
    progress.step("Tracker", "Opening the browser")
    try: ctx = await applier.browser()
    except Exception as e:
        progress.result("Couldn't start Chrome", failed=True)
        raise HTTPException(500, f"Couldn't open the browser. {e}")
    progress.result("Chrome ready")
    results = []
    for a in apps:
        job = session.get(Job, a.job_id)
        if not job: continue
        results.append(await _fill_one(ctx, a, job, p, answers, resume, _kv(session, "answer_memory")))
        if ask.outreach and results[-1]["state"] != "failed":
            progress.step("LinkedIn", f"Writing a LinkedIn note and email for {job.company}")
            n = await outreach(session, a, job)
            results[-1]["drafts"] = n
            progress.result(f"{n} drafts in Messages" if n else "already drafted")
    n_wait = sum(r["state"] in ("waiting", "submitting") for r in results)
    msg = (f"Filled {n_wait} application{'s' if n_wait != 1 else ''}. Check the pink fields in the browser, then press Submit. "
           "I'll mark each one applied when the thank-you page appears.") if n_wait else "Couldn't fill these forms; open them from the list instead."
    return {"results": results, "message": msg}

async def _fill_one(ctx, a, job, p, answers, resume, memory=None):
    label = f"{job.title} · {job.company}"
    S = SESSIONS[a.id] = {"state": "filling", "title": job.title, "company": job.company, "filled": 0, "unsure": [], "at": now(), "note": "", "remembered": 0}
    url = applier.form_url(job)
    progress.step("Tracker", f"Opening {job.company}'s form for {job.title}")
    if not security.host_allowed(url):
        S.update(state="failed", note="JARVIS can fill Greenhouse, Lever and Ashby forms; this one is elsewhere, so use Apply in my browser")
        progress.result("Not an approved job portal", failed=True)
        return {"application_id": a.id, "title": job.title, "company": job.company, **S}
    page = await ctx.new_page()
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=45000)
        await page.wait_for_timeout(2500)
        fields = await page.evaluate(applier.COLLECT_JS)
        if not [f for f in fields if f["kind"] != "file"]:
            raise RuntimeError("no application form on this page (the role may have closed)")
        progress.result(f"{len(fields)} fields")

        progress.step("Tracker", "Attaching your resume")
        ok = await applier.upload_resume(page, fields, resume)
        progress.result(resume.name if ok else "No resume slot on this form", failed=not ok and any(f["kind"] == "file" for f in fields))
        if ok: await page.wait_for_timeout(3000)  # Lever re-fills fields from the resume; let it finish first
        await applier.open_cover_letter_box(page)
        fields = await page.evaluate(applier.COLLECT_JS)  # re-read: uploading can change the form
        await applier.combobox_options(page, fields)

        progress.step("Echo", f"Answering {sum(f['kind'] != 'file' for f in fields)} questions")
        values, sure = {}, set()
        for f in fields:
            if f["kind"] == "file" or (f["filled"] and f["kind"] != "text"): continue
            if NEVER(f["label"]): continue
            k = applier.rule_key(f["label"])
            if k and answers.get(k): values[f["key"]] = answers[k]; sure.add(f["key"]); continue
            if f["kind"] == "textarea" and a.notes and COVER_RE.search(f["label"]): values[f["key"]] = a.notes; sure.add(f["key"]); continue
            m = recall(memory or {}, f) if not f["filled"] else None
            if m: values[f["key"]] = m; sure.add(f["key"]); S["remembered"] = S.get("remembered", 0) + 1
        rest = [f for f in fields if f["kind"] != "file" and f["key"] not in values and not f["filled"] and f["label"] and not NEVER(f["label"])]
        if rest:
            try:
                r = await _json(
                    "Fill in this job application form for the candidate. Use ONLY facts from the resume and saved answers below; never invent "
                    "employers, dates, degrees, numbers or personal details. For a choice question, the value must be exactly one of its options. "
                    "For voluntary demographic questions (race, ethnicity, veteran, disability) choose the 'decline / prefer not to say' option if there "
                    "is one, else leave empty. Leave value empty when the answer isn't known. Mark sure=false for anything you inferred.\n\n"
                    f"Job: {job.title} at {job.company} ({job.location})\nCover note: {a.notes}\nSaved answers: {json.dumps(_for_model(answers))}\n"
                    f"Profile: {p.headline}; {p.years_experience} experience; skills {p.skills[:500]}\nResume:\n{(p.resume_text or '')[:9000]}\n\n"
                    f"{security.UNTRUSTED}\nQuestions (from the company's web page):\n<untrusted>\n" + "\n".join(f"key {f['key']} [{f['kind']}{', required' if f['required'] else ''}]: {f['label'][:200]}"
                                               + (f" options: {f['options'][:40]}" if f["options"] else "") for f in rest) + "\n</untrusted>", FILL_SCHEMA)
                for x in r.get("answers", []):
                    if x.get("value", "").strip() and any(f["key"] == x["key"] for f in rest):
                        values[x["key"]] = x["value"].strip()
                        if x.get("sure"): sure.add(x["key"])
            except Exception:
                pass  # model busy or failing: rule/memory answers still go in, the rest is left for the user
        progress.result(f"{len(values)} answered")

        progress.step("Tracker", "Filling the form")
        done, need = await applier.fill(page, values, fields)
        key_of = {f["key"]: f for f in fields} | {k: f for f in fields for k in f.get("keys", [])}
        unsure = list(dict.fromkeys(need + [k for k in done if k not in sure and key_of.get(k, {}).get("required")]))
        S.update(filled=len(done), unsure=[key_of[k]["label"][:80] for k in unsure if k in key_of])
        if unsure: msg = f"filled <b>{len(done)}</b> fields. <i>{len(unsure)} pink one{'s' if len(unsure) > 1 else ''} need you.</i> Then press Submit."
        else: msg = f"filled all <b>{len(done)}</b> fields. Review them, then press Submit, and I'll mark it applied."
        await page.evaluate(applier.MARK_JS, [[k for k in done if k not in unsure], unsure, msg, False])
        progress.result(f"{len(done)} filled · {len(unsure)} for you" if unsure else f"All {len(done)} filled")
        S["state"] = "waiting"
        await page.bring_to_front()  # submitting stays with the user (execute level, approved one by one)
        SNAPSHOTS[a.id] = {"fields": fields, "read": []}
        PAGES[a.id] = page
        asyncio.create_task(_watch(a.id, page, label, job.company))
    except Exception as e:
        S.update(state="failed", note=str(e)[:160])
        progress.result(f"Couldn't fill: {str(e)[:60]}", failed=True)
        try: await page.evaluate(applier.MARK_JS, [[], [], "couldn't fill this form. Please fill it yourself; your cover note is in the Applications list.", False])
        except Exception: pass
    return {"application_id": a.id, "title": job.title, "company": job.company, **S}

# Contact details are filled by exact rules; the model never needs them.
PRIVATE = ("email", "phone", "linkedin", "github", "portfolio", "first_name", "last_name", "full_name", "gender", "current_ctc")
def _for_model(answers: dict) -> dict:
    return {k: v for k, v in answers.items() if k not in PRIVATE}

def NEVER(label: str) -> bool:
    return bool(applier.NEVER_GUESS.search(label or ""))

async def _watch(app_id: int, page, label: str, company: str = "", minutes: int = 45):
    """Mark the application applied when the company's confirmation page shows up, and remember the answers
    the user gave (read every 2s, because the form is gone once the thank-you page loads)."""
    for _ in range(minutes * 30):
        if page.is_closed():
            SNAPSHOTS.pop(app_id, None); PAGES.pop(app_id, None)
            if SESSIONS.get(app_id, {}).get("state") in ("waiting", "submitting"): SESSIONS[app_id]["state"] = "closed"
            return  # a 'blocked' state stays, so the card still offers help
        if await applier.submitted(page):
            mark_applied(app_id, label)
            n = learn(app_id, company)
            if app_id in SESSIONS: SESSIONS[app_id]["learned"] = n
            return
        try:
            read = await page.evaluate(applier.READ_JS)
            if read and app_id in SNAPSHOTS:
                SNAPSHOTS[app_id]["read"] = read
                SHEETS[app_id] = sheet_from(SNAPSHOTS[app_id]["fields"], read) or SHEETS.get(app_id, [])
            why = await applier.blocked(page)
            S = SESSIONS.get(app_id, {})
            if why and S.get("state") in ("waiting", "submitting"):
                S.update(state="blocked", note=why)
                _note_stuck(app_id, why)
        except Exception:
            pass  # mid-navigation
        await asyncio.sleep(2)
    if SESSIONS.get(app_id, {}).get("state") == "waiting": SESSIONS[app_id]["state"] = "closed"

# ---------- spoken commands on a form JARVIS filled ----------
def open_form(app_id: int):
    page = PAGES.get(app_id)
    if page is None or page.is_closed():
        raise HTTPException(409, "That form isn't open any more. Ask me to fill it again.")
    return page

async def submit_now(app_id: int) -> dict:
    """Press Submit on the filled form because the user said so. Reports what the site did."""
    page = open_form(app_id); S = SESSIONS.get(app_id, {})
    if await applier.submitted(page):  # an earlier press already went through: never press twice
        mark_applied(app_id, f"{S.get('title', '')} · {S.get('company', '')}")
        return {"submitted": True, "note": "It was already submitted. Marked applied."}
    with progress.task("Submitting application"):
        progress.step("Tracker", f"Pressing Submit on {S.get('company', 'the')} form")
        S["state"] = "submitting"
        r = await applier.press_submit(page)
        progress.result(r[:60], failed=r != "sent")
    with Session(engine) as s: _audit(s, "form.submit_pressed", app_id, f"{S.get('company', '')}: {r[:120]}"); s.commit()
    if r == "sent":
        mark_applied(app_id, f"{S.get('title', '')} · {S.get('company', '')}"); learn(app_id, S.get("company", ""))
        return {"submitted": True, "note": "The site confirmed it. Marked applied."}
    S["state"] = "waiting"
    if r == "captcha": return {"submitted": False, "note": "The site showed a CAPTCHA. The user must solve it in that window, then say submit again."}
    if r.startswith("blocked"):
        S.update(state="blocked", note=r[9:]); _note_stuck(app_id, r[9:])
        return {"submitted": False, "note": f"The site refused: {r[9:]}. Suggest Apply in my browser on the card."}
    if r.startswith("needs"): return {"submitted": False, "note": f"The form still needs: {r[7:]}. Ask the user for these answers."}
    if r == "no-button": return {"submitted": False, "note": "Couldn't find a Submit button on that page."}
    return {"submitted": False, "note": "Pressed Submit but saw no confirmation yet. Ask the user to look at the window."}

async def click_now(app_id: int, text: str) -> dict:
    page = open_form(app_id)
    await page.bring_to_front()
    ok = await applier.click_text(page, text)
    with Session(engine) as s: _audit(s, "form.clicked", app_id, f"'{text[:60]}': {'clicked' if ok else 'not found'}"); s.commit()
    return {"clicked": ok, "note": "" if ok else f"No button, link or choice saying '{text}' on that form."}

async def set_now(app_id: int, question: str, answer: str) -> dict:
    """Put the user's spoken answer into the form question that best matches."""
    import difflib
    page = open_form(app_id); snap = SNAPSHOTS.get(app_id) or {}
    fields = [f for f in snap.get("fields", []) if f["kind"] != "file" and f.get("label")]
    labels = [f["label"].lower() for f in fields]
    hit = next((f for f in fields if question.lower() in f["label"].lower()), None)
    if not hit:
        m = difflib.get_close_matches(question.lower(), labels, n=1, cutoff=0.35)
        hit = fields[labels.index(m[0])] if m else None
    if not hit: return {"set": False, "note": f"No question like '{question}' on that form."}
    done, _ = await applier.fill(page, {hit["key"]: answer}, [hit])
    with Session(engine) as s: _audit(s, "form.answer_set", app_id, f"{hit['label'][:80]} = {answer[:60]}"); s.commit()
    return {"set": bool(done), "question": hit["label"][:120], "answer": answer}

def sheet_from(fields: list, read: list) -> list[dict]:
    """Question -> answer pairs as they stand in the form (for copying into the same form in another browser)."""
    val = {r["key"]: r["value"] for r in read}
    out = []
    for f in fields:
        if f["kind"] == "file" or not f.get("label"): continue
        if f["kind"] in ("radio", "checkbox"):
            v = ", ".join(o for o, k in zip(f["options"], f["keys"]) if val.get(k) == "checked")
        else: v = val.get(f["key"], "")
        if v: out.append({"question": f["label"][:160], "answer": v[:4000]})
    return out

def _note_stuck(app_id: int, why: str):
    with Session(engine) as s:
        a = s.get(Application, app_id)
        if a and a.status == "preparing":
            a.next_action, a.updated_at = f"Not submitted: {why}. Use Apply in my browser.", now()
            s.add(a); _audit(s, "application.blocked", app_id, why); s.commit()

@router.get("/apply/{app_id}/sheet")
def answer_sheet(app_id: int, session: Session = Depends(get_session)):
    """Everything to paste into the application when applying in your own browser: the answers from JARVIS's form
    (if it was filled), else your saved answers, plus the cover note and the form link."""
    a = session.get(Application, app_id); job = session.get(Job, a.job_id) if a else None
    if not job: raise HTTPException(404, "Application not found")
    mine = known(get_profile(session), load_answers(session))
    rows = SHEETS.get(app_id) or [{"question": l, "answer": v} for k, l, _ in ANSWER_FIELDS if isinstance(v := mine.get(k), str) and v]
    if a.notes and not any("cover" in r["question"].lower() or "additional" in r["question"].lower() for r in rows):
        rows.append({"question": "Cover note / Additional information", "answer": a.notes})
    return {"url": applier.form_url(job), "posting": job.url, "title": job.title, "company": job.company,
            "resume": bool(applier.resume_path()), "from_form": app_id in SHEETS, "rows": rows,
            "problem": SESSIONS.get(app_id, {}).get("note", "") if SESSIONS.get(app_id, {}).get("state") in ("blocked", "failed") else ""}

def mark_applied(app_id: int, label: str):
    with Session(engine) as s:
        a = s.get(Application, app_id)
        if a and a.status in ("saved", "preparing"):
            a.status, a.applied_at, a.updated_at = "applied", now(), now()
            a.next_action = "Wait for a reply; Gmail sync moves it forward"
            s.add(a); _audit(s, "application.status_changed", app_id, f"{label}: applied (submitted)"); s.commit()
    if app_id in SESSIONS: SESSIONS[app_id]["state"] = "submitted"
