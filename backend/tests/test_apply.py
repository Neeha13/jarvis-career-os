"""Assisted applying, run against a local fake application form (headless; no real company sites, nothing sent)."""
import asyncio, base64, os, pathlib, sys, tempfile
os.environ["JARVIS_NO_FEED"] = "1"
os.environ.setdefault("DATABASE_URL", f"sqlite:///{tempfile.mkdtemp()}/test.db")
os.environ["JARVIS_HEADLESS"] = "1"
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from sqlmodel import Session
from app.main import app
from app.database import engine
from app.integrations import applier
from app.models import Application, Job
from app.routers import apply as apply_router
client = TestClient(app, headers={"X-Jarvis": "1"}); client.__enter__()

FORM = """<!doctype html><html><body><form action="thanks.html" method="get">
<div class="application-question"><label>Resume/CV ✱ <input type="file" name="resume"></label></div>
<div class="application-question"><label>Full name ✱ <input name="name" required></label></div>
<div class="application-question"><label>Email ✱ <input type="email" name="email" required></label></div>
<div class="application-question"><label>Phone ✱ <input name="phone" required></label></div>
<div class="application-question"><label>Current company ✱ <input name="org" required></label></div>
<div class="application-question"><label>LinkedIn URL <input name="urls[LinkedIn]"></label></div>
<div class="application-question"><label>Notice period ✱ <input name="np" required></label></div>
<li class="application-question"><div class="application-label">Will you need visa sponsorship? ✱</div>
  <label><input type="radio" name="spons" value="Yes" required> Yes</label><label><input type="radio" name="spons" value="No"> No</label></li>
<div class="application-question"><label>Highest degree ✱ <select name="deg" required><option value="">Select</option><option>Bachelor's</option><option>Master's</option></select></label></div>
<div class="application-question"><label>What was your team size at your last job? ✱ <input name="team" required></label></div>
<div class="application-question"><label>Additional information <textarea name="comments"></textarea></label></div>
<div class="application-question"><label><input type="checkbox" name="consent" required> I agree to the privacy policy</label></div>
<button type="submit">Submit application</button></form></body></html>"""

def test_rules_and_options():
    assert applier.rule_key("First Name*") == "first_name" and applier.rule_key("Email ✱") == "email"
    assert applier.rule_key("Expected CTC - Please mention number") == "expected_ctc"
    assert applier.rule_key("Will you require visa sponsorship?") == "needs_sponsorship"
    assert applier.rule_key("Total Years of Experience*") == "years" and applier.rule_key("Why us?") is None
    assert applier.pick_option("no", ["Yes, I will", "No, I won't"]) == "No, I won't"
    assert applier.pick_option("India", ["Indonesia", "India", "Iceland"]) == "India"
    assert applier.pick_option("maybe", ["Yes", "No"]) is None
    assert apply_router.NEVER("I agree to the privacy policy") and not apply_router.NEVER("Phone")

def test_form_urls():
    gh = Job(title="t", company="c", url="https://stripe.com/jobs?gh_jid=1", source="Greenhouse", board="stripe", external_id="1")
    lv = Job(title="t", company="c", url="https://jobs.lever.co/meesho/bb950ba6-dd50-4caf-9c52-00d5168a59a5", source="Lever", board="meesho",
             external_id="bb950ba6-dd50-4caf-9c52-00d5168a59a5")
    assert applier.form_url(gh) == "https://job-boards.greenhouse.io/embed/job_app?for=stripe&token=1"
    assert applier.form_url(lv).endswith("/bb950ba6-dd50-4caf-9c52-00d5168a59a5/apply")
    ab = Job(title="t", company="c", url="https://jobs.ashbyhq.com/sarvam/f46a00ea-a25b-478d-92b9-7a2deb129f5b", source="Ashby")
    sr = Job(title="t", company="c", url="https://jobs.smartrecruiters.com/LinkedIn3/744000166598816", source="SmartRecruiters")
    from app import security
    assert applier.form_url(ab) == "https://jobs.ashbyhq.com/sarvam/f46a00ea-a25b-478d-92b9-7a2deb129f5b/application"
    assert security.host_allowed(applier.form_url(ab)) and not security.host_allowed(applier.form_url(sr))
    from app.routers.intel import same_role
    assert same_role(Job(title="Software Engineer", company="Coinbase", url="a")) == same_role(Job(title="software  engineer", company="coinbase ", url="b"))

def test_fill_needs_answers_first(monkeypatch, tmp_path):
    monkeypatch.setattr(applier, "RESUME_DIR", tmp_path / "resume")
    r = client.post("/api/apply/fill", json={"application_ids": [999]})
    assert r.status_code == 400 and "resume file" in r.json()["detail"]

def test_fill_form_then_mark_applied_on_thank_you(monkeypatch, tmp_path):
    site = tmp_path / "site"; site.mkdir()
    (site / "form.html").write_text(FORM); (site / "thanks.html").write_text("<h1>Thank you for applying!</h1>")
    monkeypatch.setattr(applier, "RESUME_DIR", tmp_path / "resume"); monkeypatch.setattr(applier, "BROWSER_DIR", tmp_path / "browser")
    up = client.post("/api/apply/resume-file", json={"filename": "cv.pdf", "data": base64.b64encode(b"%PDF-1.4 test").decode()})
    assert up.status_code == 200 and up.json()["resume_file"] == "cv.pdf"
    client.patch("/api/profile", json={"name": "Asha Rao"})
    a = client.put("/api/apply/answers", json={"answers": {"email": "asha@example.test", "phone": "+91 90000 00000", "notice_period": "30 days",
                                                         "needs_sponsorship": "No", "current_company": "Acme"}})
    assert a.json()["ready"] and a.json()["answers"]["first_name"] == "Asha"

    async def model(prompt, schema):  # Gemini stand-in: knows the degree from the resume, guesses team size
        keys = dict(l.split("]: ")[::-1] for l in prompt.splitlines() if l.startswith("key "))
        k = lambda word: next(v.split()[1] for lab, v in keys.items() if word in lab)
        return {"answers": [{"key": k("degree"), "value": "Bachelor's", "sure": True}, {"key": k("team size"), "value": "6", "sure": False}]}
    monkeypatch.setattr(apply_router, "_json", model)

    async def run():
        with Session(engine) as s:
            j = Job(title="Engineer", company="Fakeco", url=(site / "form.html").as_uri()); s.add(j); s.commit(); s.refresh(j)
            app_ = Application(job_id=j.id, status="preparing", notes="I would love to build Fakeco's platform."); s.add(app_); s.commit(); s.refresh(app_)
            r = await apply_router._fill(apply_router.FillAsk(application_ids=[app_.id], outreach=False), s)
        res = r["results"][0]
        assert res["state"] == "waiting", res
        page = applier._ctx.pages[-1]
        vals = await page.evaluate("() => Object.fromEntries([...new FormData(document.forms[0])].filter(([k]) => k !== 'resume'))")
        assert vals["name"] == "Asha Rao" and vals["email"] == "asha@example.test" and vals["np"] == "30 days"
        assert vals["spons"] == "No" and vals["deg"] == "Bachelor's" and vals["team"] == "6" and vals["org"] == "Acme"
        assert vals["comments"].startswith("I would love") and "consent" not in vals  # never ticks consent for the user
        assert await page.evaluate("() => document.querySelector('[name=resume]').files[0].name") == "cv.pdf"
        assert any("team size" in u for u in res["unsure"]) and any("privacy" in u for u in res["unsure"])
        assert await page.locator("#jv-bar").count() == 1
        with Session(engine) as s: assert s.get(Application, app_.id).status == "preparing"  # nothing submitted by JARVIS
        await page.check("[name=consent]"); await page.click("text=Submit application")  # the user presses Submit
        for _ in range(20):
            await asyncio.sleep(0.5)
            with Session(engine) as s:
                if s.get(Application, app_.id).status == "applied": break
        with Session(engine) as s: assert s.get(Application, app_.id).status == "applied"
        assert apply_router.SESSIONS[app_.id]["state"] == "submitted"
        # it remembered what was on the form when submitted: the team size the user confirmed, not consent or the cover note
        mem = {m["label"]: m["value"] for m in client.get("/api/apply/memory").json()}
        assert mem.get("What was your team size at your last job?") == "6" and mem.get("Highest degree") == "Bachelor's"
        assert not any("privacy" in k or "Additional" in k for k in mem)
        # next form with the same questions: answered from memory, without asking the model
        asked = []
        async def no_model(prompt, schema): asked.append(prompt); return {"answers": []}
        monkeypatch.setattr(apply_router, "_json", no_model)
        with Session(engine) as s:
            j2 = Job(title="Engineer II", company="Otherco", url=(site / "form.html").as_uri()); s.add(j2); s.commit(); s.refresh(j2)
            b = Application(job_id=j2.id, status="preparing"); s.add(b); s.commit(); s.refresh(b)
            r2 = await apply_router._fill(apply_router.FillAsk(application_ids=[b.id], outreach=False), s)
        assert r2["results"][0]["remembered"] == 2
        vals2 = await applier._ctx.pages[-1].evaluate("() => Object.fromEntries([...new FormData(document.forms[0])])")
        assert vals2["team"] == "6" and vals2["deg"] == "Bachelor's"
        questions = [l for q in asked for l in q.splitlines() if l.startswith("key ")]
        assert questions and not any("team size" in l or "degree" in l for l in questions)  # remembered questions aren't sent to the model
        # the user speaks: "put 45 days for notice period", "click I agree", "submit it"
        assert (await apply_router.set_now(b.id, "notice period", "45 days"))["set"]
        assert (await apply_router.click_now(b.id, "I agree to the privacy policy"))["clicked"]
        assert not (await apply_router.click_now(b.id, "Launch rockets"))["clicked"]
        page2 = apply_router.PAGES[b.id]
        assert await page2.evaluate("() => document.querySelector('[name=np]').value") == "45 days"
        r3 = await apply_router.submit_now(b.id)
        assert r3["submitted"], r3
        with Session(engine) as s: assert s.get(Application, b.id).status == "applied"
        await applier._ctx.close(); await applier._pw.stop(); applier._pw = applier._ctx = None
    asyncio.run(run())

def test_contacts_and_outreach_drafts(monkeypatch):
    from app.routers import assistant as ar
    class R: text = "Hi there, I applied for the Engineer role and would love to chat."
    async def fake_call(prompt, *a, **k): return R()
    monkeypatch.setattr(ar, "call", fake_call)
    with Session(engine) as s:
        j = Job(title="Engineer", company="Contactco", url="https://example.test/c", description="Questions? Write to jobs@contactco.test. Privacy: privacy@contactco.test")
        s.add(j); s.commit(); s.refresh(j)
        a = Application(job_id=j.id, status="preparing"); s.add(a); s.commit(); s.refresh(a)
        aid, jid = a.id, j.id
    c = client.get(f"/api/apply/{aid}/contacts").json()
    assert c["posting_emails"] == ["jobs@contactco.test"] and "linkedin.com/search/results/people" in c["linkedin_search"]
    assert client.post("/api/apply/contacts", json={"company": "Contactco", "email": "not-an-email"}).status_code == 400
    client.post("/api/apply/contacts", json={"company": "Contactco", "name": "Riya Sen", "title": "Recruiter", "email": "riya@contactco.test"})
    assert client.get(f"/api/apply/{aid}/contacts").json()["people"][0]["name"] == "Riya Sen"
    with Session(engine) as s:
        assert asyncio.run(apply_router.outreach(s, s.get(Application, aid), s.get(Job, jid))) == 2
        assert asyncio.run(apply_router.outreach(s, s.get(Application, aid), s.get(Job, jid))) == 0  # only once per role
    drafts = [__import__("json").loads(x["payload"]) for x in client.get("/api/approvals").json()]
    mine = [d for d in drafts if d.get("job_id") == jid]
    assert {d["kind"] for d in mine} == {"linkedin", "email"} and next(d for d in mine if d["kind"] == "email")["to"] == "riya@contactco.test"

def test_published_emails_skip_non_hiring_addresses():
    pe = apply_router.posted_emails
    assert pe("If you need an accommodation to apply, please contact hr@big.test.") == []
    assert pe("Report suspected recruitment fraud to trust@big.test") == []
    assert pe("HOW TO APPLY\n\nEmail hiring@small.test with your resume.") == ["hiring@small.test"]
    assert pe("careers@small.test · small.test. Also noreply@small.test") == ["careers@small.test"]

def test_outreach_lists_every_company_with_people_and_emails():
    with Session(engine) as s:
        j = Job(title="Senior Backend Engineer II", company="Reachco", url="https://example.test/r", source="Lever",
                description="Apply or ask questions: talent@reachco.test. Accommodations: ada@reachco.test")
        s.add(j); s.commit(); s.refresh(j)
        s.add(Application(job_id=j.id, status="applied")); s.commit()
    client.post("/api/apply/contacts", json={"company": "Reachco", "name": "Asha Rao", "title": "Recruiter", "linkedin": "https://www.linkedin.com/in/asha"})
    d = client.get("/api/outreach").json()
    row = next(c for c in d["companies"] if c["company"] == "Reachco")
    assert row["emails"] == ["talent@reachco.test"] and row["people"][0]["name"] == "Asha Rao"
    assert row["note"] == row["email"] == "none" and "linkedin.com/search/results/people" in row["linkedin_recruiters"]
    assert "Reachco+Backend+Engineer" in row["roles"][0]["linkedin_team"]
    assert d["people"] >= 1 and d["emails"] >= 1

def test_portal_refusal_is_detected_and_answer_sheet_is_ready():
    class Page:
        def __init__(self, t): self.t = t
        async def inner_text(self, *a, **k): return self.t
    assert "bot check" in asyncio.run(applier.blocked(Page("✱ There was an error verifying your application. Please try again.")))
    assert asyncio.run(applier.blocked(Page("Submit your application"))) == ""
    fields = [{"key": "jv1", "kind": "text", "label": "Notice period", "options": [], "keys": ["jv1"]},
              {"key": "jv2", "kind": "radio", "label": "Need sponsorship?", "options": ["Yes", "No"], "keys": ["jv2a", "jv2b"]},
              {"key": "jv3", "kind": "file", "label": "Resume", "options": [], "keys": ["jv3"]}]
    rows = apply_router.sheet_from(fields, [{"key": "jv1", "value": "30 days"}, {"key": "jv2b", "value": "checked"}])
    assert rows == [{"question": "Notice period", "answer": "30 days"}, {"question": "Need sponsorship?", "answer": "No"}]
    with Session(engine) as s:
        j = Job(title="PM I", company="Stuckco", url="https://jobs.lever.co/stuckco/abc", source="Lever")
        s.add(j); s.commit(); s.refresh(j)
        a = Application(job_id=j.id, status="preparing", notes="Short cover note."); s.add(a); s.commit(); s.refresh(a)
        aid = a.id
    apply_router.SHEETS[aid] = rows
    apply_router.SESSIONS[aid] = {"state": "blocked", "title": "PM I", "company": "Stuckco", "note": "the site's bot check refused the submission", "unsure": []}
    try:
        sh = client.get(f"/api/apply/{aid}/sheet").json()
        assert sh["url"].startswith("https://jobs.lever.co/stuckco/") and sh["from_form"] and "bot check" in sh["problem"]
        assert sh["rows"][-1] == {"question": "Cover note / Additional information", "answer": "Short cover note."}
        from app.assistant import _snapshot
        with Session(engine) as s: assert "PM I at Stuckco: blocked" in _snapshot(s)
    finally:
        apply_router.SESSIONS.pop(aid, None); apply_router.SHEETS.pop(aid, None)
