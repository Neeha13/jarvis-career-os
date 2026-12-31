"""Language handling: script detection, jargon normalisation, search synonyms and typo correction, turn text for Telugu/Hindi,
and aggregator sources never closing jobs."""
import os, pathlib, sys, tempfile
os.environ["JARVIS_NO_FEED"] = "1"
os.environ.setdefault("DATABASE_URL", f"sqlite:///{tempfile.mkdtemp()}/test.db")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from app.main import app
from app import nlp
from app.agents.agents import keywords, rank_jobs
from app.models import Job
client = TestClient(app, headers={"X-Jarvis": "1"}); client.__enter__()

def test_detect_language():
    assert nlp.detect_language("నాకు హైదరాబాద్ లో SDE జాబ్స్ కావాలి") == "te"
    assert nlp.detect_language("मुझे बेंगलुरु में नौकरी चाहिए") == "hi"
    assert nlp.detect_language("mujhe Bengaluru mein jobs chahiye") == "en"  # romanised Hindi reads as Latin script

def test_normalize_jargon():
    assert nlp.normalize("s d e two roles, 12 lakhs per annum, c plus plus, node js, banglore, wfh") == \
        "SDE 2 roles, 12 LPA, C++, Node.js, Bengaluru, remote"
    assert nlp.normalize("నాకు SDE jobs") == "నాకు SDE jobs"  # other scripts untouched

def test_search_synonyms_and_typos():
    jobs = [Job(id=1, title="Software Development Engineer II", company="A", location="Hyderabad, India", url="u1"),
            Job(id=2, title="Associate Product Manager", company="B", location="Bangalore", url="u2"),
            Job(id=3, title="Account Executive", company="C", location="Tokyo", url="u3")]
    assert [j.id for j in rank_jobs(jobs, keywords("sde roles in hyderabad"))[0]] == [1]
    assert [j.id for j in rank_jobs(jobs, keywords("PM jobs in bengaluru"))[0]] == [2]
    assert [j.id for j in rank_jobs(jobs, keywords("sofware enginer"))[0]] == [1]  # misspelt words corrected

def test_turn_text_carries_english_meaning():
    from app.assistant import _turn_text
    t = _turn_text("నాకు హైదరాబాద్ లో జాబ్స్ కావాలి", "I want jobs in hyd", "te")
    assert "Spoken in Telugu" in t and "Hyderabad" in t
    assert _turn_text("find sde jobs in banglore", "", "") == "find SDE jobs in Bengaluru"

def test_voice_prefs_roundtrip():
    assert client.put("/api/voice/prefs", json={"language": "te", "reply": "same"}).json()["language"] == "te"
    assert client.put("/api/voice/prefs", json={"language": "fr", "reply": "same"}).status_code == 400
    client.put("/api/voice/prefs", json={"language": "auto", "reply": "same"})

def test_aggregators_never_close_jobs(monkeypatch):
    import asyncio
    from sqlmodel import Session, select
    from app.database import engine
    from app.integrations import jobs as J
    with Session(engine) as s:
        s.add(Job(title="Old remote role", company="X", url="https://agg.test/1", source="Himalayas", board="himalayas")); s.commit()
    async def no_jobs(*a, **k): return []
    monkeypatch.setattr(J, "sources_for", lambda roles: [("Himalayas remote", no_jobs())])
    with Session(engine) as s:
        asyncio.run(J.discover_jobs(s, force=True))
        assert s.exec(select(Job).where(Job.url == "https://agg.test/1")).one().status != "closed"

def test_reply_follows_the_language_spoken():
    from app.nlp import spoken_language
    assert spoken_language("naaku Hyderabad lo SDE jobs kavali") == "te"
    assert spoken_language("mujhe Bangalore mein job chahiye") == "hi"
    assert spoken_language("show me SDE jobs in Hyderabad") == "en"
    assert spoken_language("నాకు jobs కావాలి", "mixed") == "te"
    assert spoken_language("I need help with the Meesho application", "") == "en"
    from app.assistant import _turn_text
    assert _turn_text("naaku jobs kavali", "", "", "te").endswith("[Reply in Telugu, in Telugu script (keep job titles, company names, skills and numbers in English).]")
    assert _turn_text("show jobs", "", "", "en").endswith("[Reply in English.]")

def test_wrong_language_reply_is_translated(monkeypatch):
    import asyncio
    from app import assistant
    class R: text = "మీ కోసం 8 jobs దొరికాయి."
    async def fake_call(prompt, *a, **k): return R()
    monkeypatch.setattr(assistant, "call", fake_call)
    assert asyncio.run(assistant._ensure_language("I found 8 jobs for you.", "te")) == "మీ కోసం 8 jobs దొరికాయి."
    assert asyncio.run(assistant._ensure_language("I found 8 jobs.", "en")) == "I found 8 jobs."
    assert asyncio.run(assistant.translate(["Opening the form."], "te")) == ["మీ కోసం 8 jobs దొరికాయి."]
    assert asyncio.run(assistant.translate(["Opening the form."], "en")) == ["Opening the form."]
