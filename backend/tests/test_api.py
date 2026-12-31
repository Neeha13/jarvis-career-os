import sys, pathlib, os, tempfile
os.environ["JARVIS_NO_FEED"] = "1"  # no network job feed during tests
os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/test.db"  # keep tests out of the real DB
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from app.main import app
client=TestClient(app, headers={"X-Jarvis": "1"})
client.__enter__()  # run startup hooks so tables are created
def test_health():
    r=client.get('/api/health');assert r.status_code==200 and r.json()['status']=='ok'
def test_agents():
    r=client.get('/api/agents');assert r.status_code==200 and len(r.json())==9
def test_job_create():
    p={'title':'AI Engineer','company':'Example','url':'https://example.test/ai-role'}
    r=client.post('/api/jobs',json=p);assert r.status_code==200 and r.json()['title']=='AI Engineer'
def test_approval_gate():
    r=client.post('/api/approvals',json={'action_type':'email_draft','summary':'Review recruiter email'})
    assert r.status_code==200 and r.json()['status']=='pending'
    d=client.post(f"/api/approvals/{r.json()['id']}/decision",json={'decision':'approved'})
    assert d.status_code==200 and d.json()['status']=='approved'
def test_search_keywords_ignore_other_tasks():
    from app.agents.agents import keywords
    assert keywords('find product manager jobs in bengaluru and draft a recruiter message')==['product','manager','bengaluru']
def test_routing_combines_intents():
    from app.orchestrator import plan
    assert plan('find PM jobs and draft a recruiter outreach message')==['Scout','Oracle','LinkedIn','Sentinel']
    assert plan('how is my pipeline')==['Tracker','Sentinel']
def test_dashboard_endpoints():
    for path in ['/api/system','/api/sources','/api/llm','/api/stats']:
        assert client.get(path).status_code==200, path
    assert client.get('/api/plan',params={'message':'draft a recruiter email'}).json()['agents']==['LinkedIn','Echo','Sentinel']
    s=client.get('/api/system').json(); assert 0<=s['cpu']<=100 and 0<=s['ram']<=100
def test_job_search_filter():
    client.post('/api/jobs',json={'title':'Platform Engineer','company':'Acme','location':'Pune','url':'https://example.test/pe'})
    titles=[j['title'] for j in client.get('/api/jobs',params={'q':'platform pune'}).json()]
    assert titles==['Platform Engineer']
def test_assistant_tools_change_data():
    import asyncio
    from sqlmodel import Session
    from app.database import engine
    from app.assistant import run_tool
    job=client.post('/api/jobs',json={'title':'Product Analyst','company':'Acme','location':'Hyderabad','url':'https://example.test/pa'}).json()
    ui={'jobs':[],'actions':[],'agents':set(),'draft':None}
    with Session(engine) as s:
        r=asyncio.run(run_tool('update_application',{'job_id':job['id'],'status':'applied'},s,ui))
        assert r['ok'] and r['status']=='applied' and r['newly_tracked']
        asyncio.run(run_tool('update_profile',{'add_skills':['SQL','Figma','sql'],'name':'Test User'},s,ui))
        r=asyncio.run(run_tool('update_profile',{'remove_skills':['figma']},s,ui))
        assert r['skills']=='SQL'
        r=asyncio.run(run_tool('save_draft',{'kind':'email','text':'Hi there','subject':'Follow up'},s,ui))
        assert r['status'].startswith('pending')
    assert client.get('/api/profile').json()['name']=='Test User'
    assert any(a['status']=='applied' for a in client.get('/api/applications').json())
    assert any(a['action_type']=='email_draft' for a in client.get('/api/approvals').json())
def test_resume_upload_txt():
    import base64
    text='Jane Doe\nProduct analyst with 3 years experience. Skills: SQL, Python, Tableau. BTech CSE.'
    r=client.post('/api/profile/resume',json={'filename':'cv.txt','data':base64.b64encode(text.encode()).decode()})
    assert r.status_code==200 and r.json()['resume_filename']=='cv.txt' and r.json()['resume_chars']>40
def test_reply_strips_context_notes():
    from app.assistant import _NOTE_RE
    t='Tracked it. [Jobs on screen: #1 PM - acme (Remote - India)] [Actions done: x]'
    assert _NOTE_RE.sub('',t).strip()=='Tracked it.'
    assert _NOTE_RE.sub('','Three roles (two in Pune). Track one?').strip()=='Three roles (two in Pune). Track one?'
def test_role_options_count_openings_and_selection():
    import json
    from sqlmodel import Session
    from app.database import engine
    from app.assistant import get_profile
    for t in ['Data Analyst','Senior Data Analyst, Payments','Data Engineer']:
        client.post('/api/jobs',json={'title':t,'company':'Acme','url':f'https://example.test/{t}'})
    with Session(engine) as s:
        p=get_profile(s);p.suggested_roles=json.dumps(['Data Analyst','Data Engineer']);s.add(p);s.commit()
    client.patch('/api/profile',json={'target_roles':'Data Analyst, Data Scientist'})
    r=client.get('/api/profile/roles').json()
    by={x['role']:x for x in r['roles']}
    assert by['Data Analyst']=={'role':'Data Analyst','openings':1,'selected':True}  # the Senior one is above this level
    assert by['Data Engineer']['openings']==1 and not by['Data Engineer']['selected']
    assert by['Data Scientist']['selected'] and by['Data Scientist']['openings']==0  # a user-added role stays listed
    assert r['matching']==1 and r['companies']==[{'name':'Acme','count':1}]
    assert client.get('/api/profile').json()['suggested_roles']==['Data Analyst','Data Engineer']
def test_migration_adds_missing_column():
    from sqlalchemy import inspect, text
    from app.database import engine, create_db
    with engine.begin() as c: c.execute(text('ALTER TABLE profile DROP COLUMN suggested_roles'))
    create_db()
    assert 'suggested_roles' in {c['name'] for c in inspect(engine).get_columns('profile')}
def test_said_opened_panel_is_detected():
    from app.assistant import _SAID_OPENED
    assert _SAID_OPENED.search('I just opened the help panel so you can see everything.').group(1)=='help'
    assert _SAID_OPENED.search("I've opened your Roles panel.").group(1)=='Roles'
    assert not _SAID_OPENED.search('Want me to open the help panel?')
def test_place_buckets():
    from app.routers.assistant import _place
    assert [_place(x) for x in ['Hyderabad, India','Bangalore','Remote - India','Pune, India','San Francisco, CA','Remote, US']]==\
        ['Hyderabad','Bengaluru','Remote','Elsewhere in India','Outside India','Outside India']
def test_edit_draft():
    a=client.post('/api/approvals',json={'action_type':'email_draft','summary':'x','payload':{'draft':'old'}}).json()
    r=client.patch(f"/api/drafts/{a['id']}",json={'draft':'new text '})
    import json
    assert r.status_code==200 and json.loads(r.json()['payload'])['draft']=='new text'
def test_fresh_and_level_filter():
    from datetime import datetime, timedelta, timezone
    from app.agents.agents import eligible
    class J: status='discovered';posted_at='';title='Software Engineer'
    j=J();assert eligible(j,1)
    j.posted_at=(datetime.now(timezone.utc)-timedelta(days=90)).isoformat();assert not eligible(j,1)
    j.posted_at=(datetime.now(timezone.utc)-timedelta(days=3)).isoformat();assert eligible(j,1)
    j.title='Senior Software Engineer';assert not eligible(j,1) and eligible(j,6)
    j.title='Software Engineer';j.status='closed';assert not eligible(j,1)
def test_email_moves_application_forward_only():
    from app.routers.intel import forward_status
    assert forward_status('applied','interview')=='interview'
    assert forward_status('interview','applied') is None
    assert forward_status('preparing','rejected')=='rejected'
    assert forward_status('offer','rejected') is None and forward_status('applied','recruiter') is None
def test_apply_queue_and_summary(monkeypatch):
    from datetime import datetime, timezone
    from app.routers import intel
    async def no_model(*a,**k): raise intel.HTTPException(503,'offline')
    monkeypatch.setattr(intel,'_json',no_model)
    for t in ['Junior Data Analyst','Senior Data Analyst']:
        client.post('/api/jobs',json={'title':t,'company':'QueueCo','location':'Hyderabad','url':f'https://example.test/q/{t}'})
    client.patch('/api/profile',json={'target_roles':'Data Analyst','years_experience':'1'})
    r=client.post('/api/autopilot',json={'limit':5}).json()
    titles=[q['title'] for q in r['queued']]
    assert 'Junior Data Analyst' in titles and 'Senior Data Analyst' not in titles
    assert client.post('/api/autopilot',json={'limit':5}).json()['queued']==[]  # no duplicates
    s=client.get('/api/intel/summary').json()
    assert s['stats']['queue']>=1 and len(s['agents'])==8 and s['gmail']['connected'] is False
def test_gmail_connect_needs_setup():
    r=client.get('/api/gmail/connect',follow_redirects=False)
    assert r.status_code in (400,307)
def test_progress_steps_and_nesting():
    from app import progress
    with progress.task('Outer'):
        progress.step('Scout','Searching');progress.result('5 matches')
        with progress.task('Inner'):   # nested work joins the running task
            progress.step('Echo','Writing')
        assert progress.snapshot()['title']=='Outer' and not progress.snapshot()['done']
    s=progress.snapshot()
    assert s['done'] and [x['state'] for x in s['steps']]==['done','done'] and s['steps'][0]['result']=='5 matches'
    assert client.get('/api/activity/now').json()['title']=='Outer'

def test_briefing_says_todays_numbers(monkeypatch):
    from app.routers import intel
    async def boom(*a, **k): raise RuntimeError("model down")
    monkeypatch.setattr(intel, "call", boom)  # falls back to a plain sentence version
    r = client.get("/api/briefing?lang=en").json()
    f = r["facts"]
    for k in ("new_matching_roles_today", "applied_total", "ready_to_apply", "interviews_and_tests", "messages_to_review", "last_visit_ago"):
        assert k in f
    assert f["last_visit_ago"] == "first visit" and r["text"].startswith("Good ")
    new = intel._briefing_fallback({**f, "first_name": "", "setup_needed": ["import your resume", "choose target roles"]})
    assert "Welcome" in new and "import your resume" in new and "0 new roles" not in new  # new user: guided, not zeros
    assert client.get("/api/briefing").json()["facts"]["last_visit_ago"] != "first visit"  # the visit was remembered

def test_level_numbers_count_as_senior():
    from app.agents.agents import SENIOR
    for t in ["Software Development Engineer 3, Enterprise Platform", "Software Engineer III", "SDE 4", "Group Product Manager, CTV", "Backend Engineer (L5)"]:
        assert SENIOR.search(t), t
    for t in ["Software Engineer II", "Product Manager I", "SDE 1", "Software Engineer (L2) Supernetwork", "Data Analyst"]:
        assert not SENIOR.search(t), t
