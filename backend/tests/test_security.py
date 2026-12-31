"""Permission & security layer: levels, user-only approvals, exact single-use approvals, emergency stop,
recipient checks, encrypted tokens, OAuth state, and no Gmail updates from ambiguous emails."""
import asyncio, json, os, pathlib, sys, tempfile
from datetime import datetime, timedelta, timezone
os.environ["JARVIS_NO_FEED"] = "1"
os.environ.setdefault("DATABASE_URL", f"sqlite:///{tempfile.mkdtemp()}/test.db")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlmodel import Session, select
from app.main import app
from app.database import engine
from app import security
from app.models import Application, Approval, AuditEvent, Job
from app.routers import intel, security as sec_router
client = TestClient(app, headers={"X-Jarvis": "1"}); client.__enter__()

@pytest.fixture(autouse=True)
def _key(tmp_path, monkeypatch):  # never touch the real encryption key
    monkeypatch.setattr(security, "KEY_FILE", tmp_path / "secret.key")
    yield
    with Session(engine) as s:
        security.set_permissions(s, security.DEFAULT_PERMISSIONS)
        if security.paused(s): security.set_paused(s, False)

def _job_app(company="Secco", title="Engineer", description=""):
    with Session(engine) as s:
        j = Job(title=title, company=company, url="https://jobs.lever.co/x/1", description=description); s.add(j); s.commit(); s.refresh(j)
        a = Application(job_id=j.id, status="preparing"); s.add(a); s.commit(); s.refresh(a)
        return j.id, a.id

def test_levels():
    with Session(engine) as s:
        assert security.check(s, "search_jobs").allowed and not security.check(s, "search_jobs").needs_approval
        assert security.check(s, "save_draft").allowed and not security.check(s, "save_draft").needs_approval
        assert security.check(s, "fill_applications").needs_approval and security.check(s, "send_email").needs_approval
        assert not security.check(s, "delete_email").allowed and not security.check(s, "rm_rf_home").allowed  # unknown = refused

def test_permission_off_blocks_even_a_click():
    client.put("/api/security/permissions", json={"gmail_read": False})
    r = client.post("/api/gmail/sync"); assert r.status_code == 403 and "turned off" in r.json()["detail"]
    assert client.get("/api/security").json()["permissions"][0]["on"] is False

def test_emergency_stop_blocks_everything_but_reading():
    _, aid = _job_app()
    assert client.post("/api/security/stop").json()["paused"]
    assert client.post("/api/apply/fill", json={"application_ids": [aid]}).status_code == 403
    assert client.post("/api/autopilot", json={"limit": 3}).status_code == 403
    assert client.post("/api/drafts", json={"kind": "email"}).status_code == 403
    assert client.get("/api/jobs/recommended").status_code == 200  # reading still works
    assert not client.post("/api/security/resume").json()["paused"]

def test_voice_agent_cannot_execute_or_approve():
    from app.assistant import run_tool
    _, aid = _job_app(company="Voiceco")
    ui = {"jobs": [], "actions": [], "show": None, "agents": set()}
    with Session(engine) as s:
        r = asyncio.run(run_tool("fill_applications", {"count": 1}, s, ui))
        assert "waiting_for_approval" in r and any("Waiting for your OK" in x for x in ui["actions"])
        pending = security.pending_actions(s)
        mine = next(p for p in pending if p["action"] == "fill_applications")
        assert asyncio.run(run_tool("decide_approval", {"approval_id": mine["id"], "decision": "approved"}, s, ui))["error"]
        d = Approval(action_type="email_draft", summary="x", payload="{}"); s.add(d); s.commit(); s.refresh(d)
        assert "Only the user" in asyncio.run(run_tool("decide_approval", {"approval_id": d.id, "decision": "approved"}, s, ui))["error"]
        assert asyncio.run(run_tool("delete_everything", {}, s, ui))["error"]
    # and the generic approvals endpoint can't approve an action either
    assert client.post(f"/api/approvals/{mine['id']}/decision", json={"decision": "approved"}).status_code == 403

def test_approvals_are_exact_single_use_and_expire():
    with Session(engine) as s:
        a = security.request_approval(s, "fill_applications", {"application_ids": [1]}, "Fill one")
        assert security.request_approval(s, "fill_applications", {"application_ids": [1]}, "Fill one").id == a.id  # no duplicates
        assert security.consume_approval(s, a.id) == ("fill_applications", {"application_ids": [1]})
        with pytest.raises(HTTPException) as e: security.consume_approval(s, a.id)
        assert e.value.status_code == 409  # used once
        b = security.request_approval(s, "fill_applications", {"application_ids": [2]}, "Fill two")
        p = json.loads(b.payload); p["args"] = {"application_ids": [2, 3, 4]}; b.payload = json.dumps(p); s.add(b); s.commit()
        with pytest.raises(HTTPException) as e: security.consume_approval(s, b.id)
        assert e.value.status_code == 409  # changed after it was requested
        c = security.request_approval(s, "fill_applications", {"application_ids": [5]}, "Fill five")
        p = json.loads(c.payload); p["expires_at"] = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(); c.payload = json.dumps(p); s.add(c); s.commit()
        with pytest.raises(HTTPException) as e: security.consume_approval(s, c.id)
        assert e.value.status_code == 410

def test_send_only_to_approved_recipients_once(monkeypatch):
    jid, aid = _job_app(company="Mailco", description="Apply questions: talent@mailco.test")
    with Session(engine) as s:
        d = Approval(action_type="email_draft", summary="Hello Mailco", payload=json.dumps({"draft": "Hi", "kind": "email", "subject": "Hello", "job_id": jid}))
        s.add(d); s.commit(); s.refresh(d); did = d.id
    r = client.post(f"/api/drafts/{did}/send-request", json={"to": "stranger@evil.test"})
    assert r.status_code == 403
    sent = []
    async def fake_send(session, to, subject, body): sent.append(to); return "m1"
    monkeypatch.setattr(sec_router, "gmail_send", fake_send)
    q = client.post(f"/api/drafts/{did}/send-request", json={"to": "talent@mailco.test"}).json()  # listed in the job post
    assert not sent  # requesting sends nothing
    assert client.post(f"/api/security/actions/{q['approval_id']}/approve").json()["sent"] and sent == ["talent@mailco.test"]
    q2 = client.post(f"/api/drafts/{did}/send-request", json={"to": "talent@mailco.test"}).json()
    assert client.post(f"/api/security/actions/{q2['approval_id']}/approve").status_code == 409 and len(sent) == 1  # duplicate

def test_tokens_encrypted_and_oauth_state_required(monkeypatch):
    with Session(engine) as s:
        intel._save_gmail(s, {"refresh_token": "1//secret-refresh", "email": "me@example.test", "scopes": [intel.READ_SCOPE]})
        raw = s.get(intel.Integration, "gmail").value
        assert "secret-refresh" not in raw and intel._gmail(s)["refresh_token"] == "1//secret-refresh"
    assert "secret" not in json.dumps(client.get("/api/intel/summary").json())  # never sent to the screen
    r = client.get("/api/gmail/callback", params={"code": "x", "state": "forged"}, follow_redirects=False)
    assert r.status_code in (302, 307) and "denied" in r.headers["location"]
    with Session(engine) as s:
        s.delete(s.get(intel.Integration, "gmail")); s.commit()

def test_gmail_never_guesses_between_applications():
    apps = [Application(id=1, job_id=1, status="applied"), Application(id=2, job_id=2, status="applied"), Application(id=3, job_id=3, status="applied")]
    jobs = {1: Job(id=1, title="Backend Engineer", company="Stripe", url="u"), 2: Job(id=2, title="Data Analyst", company="Stripe", url="u"),
            3: Job(id=3, title="Engineer", company="Okta", url="u")}
    mails = [{"company": "Stripe", "category": "interview", "role": "", "sure": True, "subject": "Next steps"},
             {"company": "Stripe", "category": "assessment", "role": "Data Analyst", "sure": True, "subject": "Your test"},
             {"company": "Okta", "category": "rejected", "role": "", "sure": False, "subject": "Update"}]
    updates, review = intel.match_updates(mails, apps, jobs)
    assert [(a.id, new) for a, new, _ in updates] == [(2, "assessment")]  # only the one that names the role
    assert {m["subject"] for m in review} == {"Next steps", "Update"}  # ambiguous and unsure go to the user


def test_users_own_words_approve_and_run_the_action(monkeypatch):
    """A command in the user's own message, or their 'yes' to the action JARVIS asked about, runs it. Nothing else does."""
    from app import assistant
    from app.routers import security as sec_router
    ran = []
    async def fake_execute(session, action, args, background=False): ran.append((action, args)); return {"started": True}
    monkeypatch.setattr(sec_router, "execute", fake_execute)
    _, a1 = _job_app(company="Saidco"); _, a2 = _job_app(company="Otherco")
    with Session(engine) as s:
        for x in s.exec(select(Approval).where(Approval.action_type == "action", Approval.status == "pending")).all():
            x.status = "rejected"; s.add(x)  # earlier tests' requests
        s.commit()
        # the user's own words commanded it: runs now, for the company they named
        ui = {"jobs": [], "actions": [], "show": None, "agents": set(), "said": "fill the Saidco application please"}
        r = asyncio.run(assistant.run_tool("fill_applications", {"company": "Saidco"}, s, ui))
        assert r.get("done") and ran[-1] == ("fill_applications", {"application_ids": [a1]})
        # the model asks on its own (user didn't command it): it waits
        ui = {"jobs": [], "actions": [], "show": None, "agents": set(), "said": "what's new this week?"}
        r = asyncio.run(assistant.run_tool("fill_applications", {"company": "Otherco"}, s, ui))
        assert "waiting_for_approval" in r and len(ran) == 1
        # "no, wait" doesn't approve; "yes go ahead" does, exactly that action, once
        assert asyncio.run(assistant._spoken_ok(s, "no wait")) == "" and len(ran) == 1
        note = asyncio.run(assistant._spoken_ok(s, "yes go ahead"))
        assert "just did" in note and ran[-1] == ("fill_applications", {"application_ids": [a2]})
        assert asyncio.run(assistant._spoken_ok(s, "yes")) == ""  # nothing left waiting
        # stopped means stopped, even with a command
        security.set_paused(s, True)
        ui = {"jobs": [], "actions": [], "show": None, "agents": set(), "said": "fill the Saidco application"}
        assert asyncio.run(assistant.run_tool("fill_applications", {"company": "Saidco"}, s, ui))["error"]
        security.set_paused(s, False)
    assert len(ran) == 2

def test_reply_notes_never_reach_the_user():
    from app.assistant import _NOTE_RE
    assert _NOTE_RE.sub("", "Opened the Security panel for you. [Reply in English.]").strip() == "Opened the Security panel for you."
    assert _NOTE_RE.sub("", "సరే. [Reply in Telugu, in Telugu script (keep job titles).]").strip() == "సరే."

def test_questions_are_not_commands():
    from app.assistant import _commanded
    for q in ["how do I apply to Google?", "should I submit my resume to Meesho?", "what does clicking Apply with LinkedIn do"]:
        assert not any(_commanded(q, a) for a in ("fill_applications", "submit_application", "form_click")), q
    assert _commanded("fill the Razorpay one", "fill_applications") and _commanded("submit it", "submit_application")

def test_other_websites_cannot_use_the_api():
    """A page on another site can post to localhost (CSRF) or point its domain at 127.0.0.1 (DNS rebinding)."""
    from fastapi.testclient import TestClient
    raw = TestClient(app)
    evil = {"Origin": "https://evil.example", "Content-Type": "application/x-www-form-urlencoded"}
    for path in ("/api/security/stop", "/api/security/resume", "/api/security/actions/1/approve"):
        assert raw.post(path, headers=evil).status_code == 403, path
    assert raw.post("/api/security/stop", headers={"X-Jarvis": "1", "Origin": "https://evil.example"}).status_code == 403
    assert raw.get("/api/profile", headers={"Host": "attacker.example:8010"}).status_code == 403
    assert client.get("/api/profile").status_code == 200  # the app itself still works

def test_every_agent_step_is_traced():
    from app.assistant import run_tool
    with Session(engine) as s:
        asyncio.run(run_tool("list_applications", {}, s, {"jobs": [], "actions": [], "show": None, "agents": set(), "said": ""}))
        assert s.exec(select(AuditEvent).where(AuditEvent.event_type == "agent.step")).all()

def test_spoken_fill_without_setup_says_why(monkeypatch, tmp_path):
    """Filling by voice before Application answers are set up must fail out loud, not silently in the background."""
    from app.integrations import applier
    from app.routers.security import execute
    monkeypatch.setattr(applier, "RESUME_DIR", tmp_path / "none")
    _, aid = _job_app(company="Setupco")
    with Session(engine) as s:
        r = asyncio.run(execute(s, "fill_applications", {"application_ids": [aid]}, background=True))
    assert r["started"] is False and "Application answers" in r["error"] and r["open_panel"] == "answers"
