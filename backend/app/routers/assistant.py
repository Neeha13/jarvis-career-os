"""Voice assistant, conversation history, profile/resume and speech endpoints."""
import base64
import io
import json
import re
import zipfile
from collections import Counter
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlmodel import Session, delete, select
from ..agents.agents import eligible, keywords, years_of
from ..assistant import PROFILE_FIELDS, get_profile, respond
from ..database import get_session
from ..gemini import GeminiUnavailable, call, speak, transcribe
from ..models import Approval, AuditEvent, Job, Message

router = APIRouter(prefix="/api")
MAX_UPLOAD_BYTES = 8_000_000

class Ask(BaseModel):
    message: str
    voice: bool = False
    english: str = ""     # English rendering when the user spoke Telugu/Hindi
    language: str = ""    # en | te | hi | mixed (from transcription; detected from the script if typed)

@router.post("/assistant")
async def assistant(data: Ask, session: Session = Depends(get_session)):
    text = data.message.strip()
    if not text:
        raise HTTPException(400, "message is empty")
    return await respond(text[:2000], session, voice=data.voice, english=data.english[:2000], language=data.language)

@router.get("/messages")
def messages(limit: int = 60, session: Session = Depends(get_session)):
    rows = session.exec(select(Message).order_by(Message.id.desc()).limit(min(limit, 300))).all()[::-1]
    return [{"id": m.id, "role": m.role, "text": m.text, "voice": m.voice, "created_at": m.created_at, **json.loads(m.data or "{}")} for m in rows]

@router.delete("/messages")
def clear_messages(session: Session = Depends(get_session)):
    session.exec(delete(Message)); session.commit()
    return {"ok": True}

# ---------------- profile & resume ----------------
def _roles(p) -> list:
    try: return [r for r in json.loads(p.suggested_roles or "[]") if isinstance(r, str) and r.strip()]
    except ValueError: return []

def profile_dict(p):
    return {**{f: getattr(p, f) for f in PROFILE_FIELDS}, "suggested_roles": _roles(p), "resume_filename": p.resume_filename,
            "resume_chars": len(p.resume_text or ""), "updated_at": p.updated_at}

@router.get("/profile")
def read_profile(session: Session = Depends(get_session)):
    return profile_dict(get_profile(session))

@router.patch("/profile")
def edit_profile(data: dict, session: Session = Depends(get_session)):
    p = get_profile(session)
    for f in PROFILE_FIELDS:
        if isinstance(data.get(f), str): setattr(p, f, data[f].strip())
    p.updated_at = datetime.now(timezone.utc).isoformat(); session.add(p); session.commit(); session.refresh(p)
    return profile_dict(p)

def extract_text(filename: str, raw: bytes) -> str:
    name = filename.lower()
    if name.endswith(".pdf") or raw[:4] == b"%PDF":
        from pypdf import PdfReader
        return "\n".join((pg.extract_text() or "") for pg in PdfReader(io.BytesIO(raw)).pages)
    if name.endswith(".docx"):
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            xml = z.read("word/document.xml").decode("utf8", "ignore")
        return re.sub(r"<[^>]+>", "", re.sub(r"</w:p>", "\n", xml))
    if name.endswith((".txt", ".md")):
        return raw.decode("utf8", "ignore")
    raise HTTPException(415, "Upload a PDF, DOCX or TXT resume")

ROLES_HINT = ("6-10 realistic, commonly posted job titles this candidate could apply for now, best fit first, "
              "matching their level (e.g. 'Software Engineer', 'Machine Learning Engineer', 'Data Analyst'). Plain titles, no company names.")
PROFILE_SCHEMA = {"type": "object", "properties": {
    "name": {"type": "string"}, "headline": {"type": "string", "description": "One-line professional headline"},
    "years_experience": {"type": "string"}, "skills": {"type": "array", "items": {"type": "string"}},
    "target_roles": {"type": "string", "description": "Roles this resume fits best, comma separated"},
    "summary": {"type": "string", "description": "2-3 sentence factual summary of education and experience"},
    "suggested_roles": {"type": "array", "items": {"type": "string"}, "description": ROLES_HINT}},
    "required": ["name", "skills", "summary", "suggested_roles"]}
ROLES_SCHEMA = {"type": "object", "properties": {"suggested_roles": {"type": "array", "items": {"type": "string"}, "description": ROLES_HINT}},
                "required": ["suggested_roles"]}

class Upload(BaseModel):
    filename: str
    data: str  # base64

@router.post("/profile/resume")
async def upload_resume(up: Upload, session: Session = Depends(get_session)):
    try: raw = base64.b64decode(up.data)
    except Exception: raise HTTPException(400, "data must be base64")
    if len(raw) > MAX_UPLOAD_BYTES: raise HTTPException(413, "File too large (max 8 MB)")
    text = re.sub(r"[ \t]+", " ", extract_text(up.filename, raw)).strip()
    if len(text) < 40: raise HTTPException(422, "Couldn't read text from this file. Is it a scanned image? Try a text-based PDF or DOCX.")
    p = get_profile(session)
    p.resume_filename, p.resume_text = up.filename, text[:30000]
    if up.filename.lower().endswith((".pdf", ".docx", ".doc")):
        from ..integrations.applier import save_resume
        save_resume(up.filename, raw)  # kept so JARVIS can attach it to applications
    extracted = {}
    try:
        from google.genai import types
        r = await call(f"Extract the candidate's details from this resume. Use only facts stated in it.\n\n{text[:20000]}",
                       types.GenerateContentConfig(response_mime_type="application/json", response_json_schema=PROFILE_SCHEMA))
        extracted = json.loads(r.text or "{}")
    except (GeminiUnavailable, ValueError):
        pass  # resume text is still saved; fields can be filled by voice
    for f in ("name", "headline", "years_experience", "target_roles", "summary"):
        if extracted.get(f): setattr(p, f, str(extracted[f]).strip())
    if extracted.get("suggested_roles"): p.suggested_roles = json.dumps(_clean_roles(extracted["suggested_roles"]))
    if extracted.get("skills"): p.skills = ", ".join(dict.fromkeys(s.strip() for s in extracted["skills"] if s.strip()))
    p.updated_at = datetime.now(timezone.utc).isoformat(); session.add(p); session.commit(); session.refresh(p)
    return {**profile_dict(p), "extracted": bool(extracted)}

def _clean_roles(roles) -> list:
    return list(dict.fromkeys(str(r).strip() for r in roles if str(r).strip()))[:10]

def _matcher(role: str):
    """Does a listing's title contain every keyword of the role?"""
    pats = [re.compile(rf"\b{re.escape(t)}(s|es)?\b") for t in keywords(role)]
    return lambda j: bool(pats) and all(p.search(j.title.lower()) for p in pats)

PLACES = ["Hyderabad", "Bengaluru", "Remote", "Elsewhere in India", "Outside India"]
OTHER_INDIA = ("india", "pune", "chennai", "mumbai", "gurugram", "gurgaon", "noida", "delhi", "kolkata", "ahmedabad")

def _place(location: str) -> str:
    l = (location or "").lower()
    if "hyderabad" in l: return "Hyderabad"
    if "bengaluru" in l or "bangalore" in l: return "Bengaluru"
    if "remote" in l and ("india" in l or "," not in l and "-" not in l): return "Remote"
    if any(h in l for h in OTHER_INDIA): return "Elsewhere in India"
    return "Outside India"

def _openings(role: str, jobs) -> int:
    match = _matcher(role)
    return sum(match(j) for j in jobs)

@router.get("/profile/roles")
def profile_roles(session: Session = Depends(get_session)):
    """Role options for the user: suggestions from the resume plus anything they already target, with live opening counts."""
    p = get_profile(session)
    selected = [r.strip() for r in p.target_roles.split(",") if r.strip()]
    chosen = {r.lower() for r in selected}
    yrs = years_of(p.years_experience)
    jobs = [j for j in session.exec(select(Job)).all() if eligible(j, yrs)]  # open, recent, right level
    names = list(dict.fromkeys([*_roles(p), *selected]))
    matchers = [_matcher(r) for r in selected]
    hits = [j for j in jobs if any(m(j) for m in matchers)]
    places = Counter(_place(j.location) for j in hits)
    companies = Counter(j.company for j in hits)
    return {"roles": [{"role": r, "openings": _openings(r, jobs), "selected": r.lower() in chosen} for r in names],
            "matching": len(hits), "has_resume": bool(p.resume_text),
            "locations": [{"name": n, "count": places[n]} for n in PLACES if places[n]],
            "companies": [{"name": n, "count": c} for n, c in companies.most_common(5)]}

@router.post("/profile/roles/suggest")
async def suggest_roles(session: Session = Depends(get_session)):
    p = get_profile(session)
    source = p.resume_text or f"{p.headline}\nSkills: {p.skills}\n{p.summary}"
    try:
        from google.genai import types
        r = await call(f"Suggest job titles this candidate can apply for, based only on this profile.\n\n{source[:20000]}",
                       types.GenerateContentConfig(response_mime_type="application/json", response_json_schema=ROLES_SCHEMA))
        roles = _clean_roles(json.loads(r.text or "{}").get("suggested_roles", []))
    except (GeminiUnavailable, ValueError) as e:
        raise HTTPException(503, f"Couldn't suggest roles right now: {e}")
    p.suggested_roles = json.dumps(roles); session.add(p); session.commit()
    return profile_roles(session)

# ---------------- messages JARVIS writes ----------------
class DraftAsk(BaseModel):
    kind: str = "email"          # email | linkedin
    job_id: int | None = None
    recipient: str = ""
    notes: str = ""              # what the user wants to say

@router.post("/drafts")
async def write_draft(ask: DraftAsk, session: Session = Depends(get_session)):
    """JARVIS writes a recruiter email or LinkedIn note from the profile and job; it waits for review, never sent."""
    from .. import security
    security.guard(session, "save_draft")
    if ask.kind not in ("email", "linkedin"): raise HTTPException(400, "kind must be email or linkedin")
    p = get_profile(session)
    job = session.get(Job, ask.job_id) if ask.job_id else None
    limit = "under 300 characters (LinkedIn connection note limit), no subject line" if ask.kind == "linkedin" else \
            "under 150 words, starting with a line 'Subject: ...'"
    prompt = (f"Write a {'LinkedIn connection note' if ask.kind == 'linkedin' else 'short email to a recruiter'} for this job seeker, {limit}. "
              "Warm, specific and plain; use only facts from the profile; no placeholders like [Company] except the recipient's name if unknown "
              "(then greet with 'Hi there'). Return only the message text.\n\n"
              f"Profile: {p.name}; {p.headline}; experience {p.years_experience}; skills {p.skills[:400]}; {p.summary}\n"
              + (f"Job: {job.title} at {job.company} ({job.location})\n" if job else "")
              + (f"Recipient: {ask.recipient}\n" if ask.recipient else "")
              + (f"What they want to say: {ask.notes}\n" if ask.notes else ""))
    try:
        r = await call(prompt)
        text = (r.text or "").strip()
    except GeminiUnavailable as e:
        raise HTTPException(503, f"Couldn't write the message right now: {e}")
    if not text: raise HTTPException(503, "Couldn't write the message right now. Try again.")
    subject = ""
    if ask.kind == "email" and text.lower().startswith("subject:"):
        subject, _, text = text.partition("\n"); subject = subject.split(":", 1)[1].strip(); text = text.strip()
    what = ("LinkedIn note" if ask.kind == "linkedin" else "Email") + (f" to {ask.recipient}" if ask.recipient else "") + (f" · {job.title}, {job.company.title() if job.company.islower() else job.company}" if job else "")
    payload = {"draft": text, "kind": ask.kind, **({"subject": subject} if subject else {}), **({"recipient": ask.recipient} if ask.recipient else {}),
               **({"job_id": job.id} if job else {})}
    a = Approval(action_type=f"{ask.kind}_draft", summary=(subject or what)[:200], payload=json.dumps(payload))
    session.add(a); session.commit(); session.refresh(a)
    session.add(AuditEvent(event_type="approval.requested", entity_type="approval", entity_id=str(a.id), detail=a.summary)); session.commit(); session.refresh(a)
    return a

class DraftEdit(BaseModel):
    draft: str

@router.patch("/drafts/{approval_id}")
def edit_draft(approval_id: int, edit: DraftEdit, session: Session = Depends(get_session)):
    a = session.get(Approval, approval_id)
    if not a: raise HTTPException(404, "Draft not found")
    payload = json.loads(a.payload or "{}"); payload["draft"] = edit.draft.strip()
    a.payload = json.dumps(payload); session.add(a); session.commit(); session.refresh(a)
    return a

# ---------------- speech ----------------
class Clip(BaseModel):
    audio: str  # base64
    mime_type: str = "audio/webm"

@router.post("/voice/transcribe")
async def voice_transcribe(clip: Clip, session: Session = Depends(get_session)):
    from ..nlp import normalize, vocabulary
    try: data = base64.b64decode(clip.audio)
    except Exception: raise HTTPException(400, "audio must be base64")
    if len(data) > MAX_UPLOAD_BYTES: raise HTTPException(413, "Clip too long")
    p = get_profile(session)
    companies = list(session.exec(select(Job.company).distinct()).all())
    titles = list(session.exec(select(Job.title).where(Job.status != "closed").limit(1500)).all())
    vocab = vocabulary(companies, titles, [s.strip() for s in p.skills.split(",") if s.strip()])
    try:
        r = await transcribe(data, clip.mime_type.split(";")[0], vocab, voice_prefs(session)["language"])
    except GeminiUnavailable as e:
        raise HTTPException(503, str(e))
    r["english"] = normalize(r["english"])
    if r["language"] in ("en", "none"): r["text"] = normalize(r["text"])
    return r

def voice_prefs(session) -> dict:
    from ..models import Integration
    row = session.get(Integration, "voice_prefs")
    return {"language": "auto", "reply": "same", **(json.loads(row.value) if row else {})}

class VoicePrefs(BaseModel):
    language: str = "auto"   # what you speak: auto | en | te | hi
    reply: str = "same"      # what JARVIS answers in: same | en | te | hi

@router.get("/voice/prefs")
def get_voice_prefs(session: Session = Depends(get_session)):
    return voice_prefs(session)

@router.put("/voice/prefs")
def put_voice_prefs(p: VoicePrefs, session: Session = Depends(get_session)):
    from ..models import Integration
    if p.language not in ("auto", "en", "te", "hi") or p.reply not in ("same", "en", "te", "hi"): raise HTTPException(400, "Unknown language")
    row = session.get(Integration, "voice_prefs") or Integration(key="voice_prefs")
    row.value = json.dumps(p.model_dump()); session.add(row); session.commit()
    return voice_prefs(session)

class Say(BaseModel):
    text: str

class Lines(BaseModel):
    texts: list[str]
    lang: str

@router.post("/voice/translate")
async def voice_translate(b: Lines):
    """JARVIS's fixed spoken lines (alerts, progress) in the language the user is speaking."""
    from ..assistant import translate
    return {"texts": await translate([t[:400] for t in b.texts[:20]], b.lang)}

@router.post("/voice/speak")
async def voice_speak(s: Say):
    text = s.text.strip()[:600]
    if not text: raise HTTPException(400, "text is empty")
    try:
        return Response(content=await speak(text), media_type="audio/wav")
    except GeminiUnavailable as e:
        raise HTTPException(503, str(e))
