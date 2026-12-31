import asyncio
import time
import httpx
from datetime import datetime, timezone
from sqlmodel import select
from ..config import settings

async def greenhouse_jobs(slug):
    url=f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs"
    async with httpx.AsyncClient(timeout=15) as c:
        r=await c.get(url); r.raise_for_status(); data=r.json()
    stamp=datetime.now(timezone.utc).isoformat()
    return [{"title":j.get("title","Untitled"),"company":j.get("company_name") or slug,"location":(j.get("location") or {}).get("name","Not specified"),
             "url":j.get("absolute_url",""),"source":"Greenhouse","checked_at":stamp,"board":slug,"external_id":str(j.get("id","")),
             "posted_at":_iso(j.get("first_published") or j.get("updated_at"))} for j in data.get("jobs",[]) if j.get("absolute_url")]

async def lever_jobs(site):
    url=f"https://api.lever.co/v0/postings/{site}?mode=json"
    async with httpx.AsyncClient(timeout=15) as c:
        r=await c.get(url); r.raise_for_status(); data=r.json()
    stamp=datetime.now(timezone.utc).isoformat()
    return [{"title":j.get("text","Untitled"),"company":site.title(),"location":(j.get("categories") or {}).get("location") or "Not specified","url":j.get("hostedUrl",""),
             "source":"Lever","employment_type":(j.get("categories") or {}).get("commitment") or "Unknown","checked_at":stamp,"board":site,
             "external_id":j.get("id",""),"posted_at":_iso(j.get("createdAt")),"description":(j.get("descriptionPlain") or "")[:12000]} for j in data if j.get("hostedUrl")]

NAMES = {"openai": "OpenAI", "clickhouse": "ClickHouse", "sarvam": "Sarvam AI", "atlan": "Atlan", "plane": "Plane", "composio": "Composio",
         "LinkedIn3": "LinkedIn", "BoschGroup": "Bosch", "Freshworks": "Freshworks"}

async def ashby_jobs(org):
    """Ashby public job board API (used by many AI and startup companies)."""
    async with httpx.AsyncClient(timeout=20) as c:
        r=await c.get(f"https://api.ashbyhq.com/posting-api/job-board/{org}"); r.raise_for_status(); data=r.json()
    stamp=datetime.now(timezone.utc).isoformat()
    out=[]
    for j in data.get("jobs",[]):
        if not j.get("jobUrl") or j.get("isListed") is False: continue
        locs=[j.get("location") or ""]+[x.get("location","") for x in j.get("secondaryLocations") or []]
        loc="; ".join(dict.fromkeys(l for l in locs if l)) or ("Remote" if j.get("isRemote") else "Not specified")
        out.append({"title":j.get("title","Untitled"),"company":NAMES.get(org,org.title()),"location":loc[:200],"url":j["jobUrl"],"source":"Ashby",
                    "employment_type":j.get("employmentType") or "Unknown","checked_at":stamp,"board":org,"external_id":j.get("id",""),
                    "posted_at":_iso(j.get("publishedAt")),"description":(j.get("descriptionPlain") or "")[:12000],
                    "remote_policy":"Remote" if j.get("isRemote") else "Unverified"})
    return out

async def smartrecruiters_jobs(company):
    """SmartRecruiters public postings API, paged (100 per page, up to 500)."""
    out=[];stamp=datetime.now(timezone.utc).isoformat()
    async with httpx.AsyncClient(timeout=20) as c:
        for offset in range(0,500,100):
            r=await c.get(f"https://api.smartrecruiters.com/v1/companies/{company}/postings",params={"limit":100,"offset":offset}); r.raise_for_status(); d=r.json()
            for j in d.get("content",[]):
                loc=j.get("location") or {}
                where=loc.get("fullLocation") or ", ".join(x for x in (loc.get("city"),loc.get("country","").upper()) if x)
                if loc.get("remote"): where=f"{where} (Remote)"
                out.append({"title":j.get("name","Untitled"),"company":(j.get("company") or {}).get("name") or NAMES.get(company,company),
                            "location":where or "Not specified","url":f"https://jobs.smartrecruiters.com/{company}/{j.get('id')}","source":"SmartRecruiters",
                            "employment_type":(j.get("typeOfEmployment") or {}).get("label") or "Unknown","checked_at":stamp,"board":company,
                            "external_id":str(j.get("id","")),"posted_at":_iso(j.get("releasedDate")),
                            "experience":(j.get("experienceLevel") or {}).get("label") or "Not disclosed"})
            if offset+100>=d.get("totalFound",0): break
    return out

async def himalayas_jobs(roles):
    """Himalayas remote-jobs search, per target role, limited to roles open to people in India."""
    out=[];stamp=datetime.now(timezone.utc).isoformat()
    async with httpx.AsyncClient(timeout=20) as c:
        for role in roles[:4]:
            r=await c.get("https://himalayas.app/jobs/api/search",params={"q":role,"country":"India","limit":20}); r.raise_for_status()
            for j in r.json().get("jobs",[]):
                where=j.get("locationRestrictions") or []
                out.append({"title":j.get("title","Untitled"),"company":j.get("companyName") or "Unknown",
                            "location":"Remote (" + (", ".join(where[:3]) if where else "worldwide") + ")","url":j.get("applicationLink",""),
                            "source":"Himalayas","employment_type":j.get("employmentType") or "Unknown","checked_at":stamp,"board":"himalayas",
                            "external_id":str(j.get("guid","")),"posted_at":_iso((j.get("pubDate") or 0)*1000),"remote_policy":"Remote",
                            "description":(j.get("excerpt") or "")[:2000]})
    return [j for j in out if j["url"]]

async def adzuna_jobs(roles):
    """Adzuna India search (aggregates many Indian job sites). Optional: needs a free ADZUNA_APP_ID / ADZUNA_APP_KEY."""
    out=[];stamp=datetime.now(timezone.utc).isoformat()
    async with httpx.AsyncClient(timeout=20) as c:
        for role in roles[:4]:
            r=await c.get("https://api.adzuna.com/v1/api/jobs/in/search/1",params={"app_id":settings.adzuna_app_id,"app_key":settings.adzuna_app_key,
                          "what":role,"results_per_page":50,"max_days_old":30,"content-type":"application/json"}); r.raise_for_status()
            for j in r.json().get("results",[]):
                out.append({"title":j.get("title","Untitled"),"company":(j.get("company") or {}).get("display_name") or "Unknown",
                            "location":(j.get("location") or {}).get("display_name") or "India","url":j.get("redirect_url",""),"source":"Adzuna",
                            "checked_at":stamp,"board":"adzuna","external_id":str(j.get("id","")),"posted_at":_iso(j.get("created")),
                            "description":(j.get("description") or "")[:2000]})
    return [j for j in out if j["url"]]

def _iso(v) -> str:
    """Board timestamps (ISO text or epoch milliseconds) as UTC ISO; "" if missing."""
    if not v: return ""
    try:
        d = datetime.fromtimestamp(v/1000, timezone.utc) if isinstance(v,(int,float)) else datetime.fromisoformat(str(v).replace("Z","+00:00"))
        return d.astimezone(timezone.utc).isoformat()
    except (ValueError, OSError):
        return ""

async def job_description(job) -> str:
    """Full plain-text description of a posting, fetched once from its board and cached on the job."""
    import html, re
    if job.description: return job.description
    if job.source == "Greenhouse" and job.board and job.external_id:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.get(f"https://boards-api.greenhouse.io/v1/boards/{job.board}/jobs/{job.external_id}"); r.raise_for_status()
        text = html.unescape(r.json().get("content") or "")
        text = re.sub(r"<(br|/p|/li|/h\d)[^>]*>", "\n", html.unescape(text)); text = re.sub(r"<[^>]+>", "", text)
        job.description = re.sub(r"\n\s*\n+", "\n", text).strip()[:12000]
    return job.description

_last_discovery = 0.0
# Last check per source, shown on the dashboard's Sources panel.
SOURCE_STATUS: dict[str, dict] = {}
DISCOVERY_CACHE_SECONDS = 30 * 60

# Aggregators return search results, not a company's full list: a job missing from them is not closed.
PARTIAL = ("Himalayas", "Adzuna")

def sources_for(roles: list[str]):
    """Every job source JARVIS checks: (name, coroutine)."""
    src=[(f"Greenhouse {s}",greenhouse_jobs(s)) for s in settings.greenhouse_list]+[(f"Lever {s}",lever_jobs(s)) for s in settings.lever_list]
    src+=[(f"Ashby {s}",ashby_jobs(s)) for s in settings.ashby_list]+[(f"SmartRecruiters {s}",smartrecruiters_jobs(s)) for s in settings.smartrecruiters_list]
    if roles and settings.himalayas: src.append(("Himalayas remote",himalayas_jobs(roles)))
    if roles and settings.adzuna_app_id and settings.adzuna_app_key: src.append(("Adzuna India",adzuna_jobs(roles)))
    return src

async def discover_jobs(session, force=False):
    """Fetch every configured board in parallel and store new jobs (deduplicated by URL).
    Skips the network if a discovery ran in the last 30 minutes, unless force=True."""
    global _last_discovery
    from ..models import Job
    if not force and time.monotonic() - _last_discovery < DISCOVERY_CACHE_SECONDS:
        return {"found":0,"added":0,"errors":[],"cached":True}
    from ..models import Profile
    p=session.exec(select(Profile)).first()
    roles=[r.strip() for r in (p.target_roles if p else "").split(",") if r.strip()]
    sources=sources_for(roles)
    results=await asyncio.gather(*(coro for _,coro in sources),return_exceptions=True)
    found=[];errors=[]
    stamp=datetime.now(timezone.utc).isoformat()
    for (name,_),res in zip(sources,results):
        if isinstance(res,Exception):
            errors.append(f"{name}: {type(res).__name__}")
            SOURCE_STATUS[name]={"ok":False,"listings":0,"checked_at":stamp,"error":type(res).__name__}
        else:
            found.extend(res)
            SOURCE_STATUS[name]={"ok":True,"listings":len(res),"checked_at":stamp,"error":"","kind":name.split(" ",1)[0]}
    existing={j.url:j for j in session.exec(select(Job)).all()};added=0;live=set()
    for row in found:
        live.add(row["url"])
        j=existing.get(row["url"])
        if j is None:
            j=Job(**row);session.add(j);existing[j.url]=j;added+=1
        else:  # fill in fields older rows lack, and reopen a posting that came back
            for k in ("posted_at","board","external_id","company"):
                if row.get(k) and getattr(j,k)!=row[k]: setattr(j,k,row[k])
            if j.status=="closed": j.status="discovered"
            session.add(j)
    # a posting that disappeared from a board that answered is no longer open
    ok_boards={n.split(" ",1)[1] for n,(st) in SOURCE_STATUS.items() if st["ok"] and st["checked_at"]==stamp and not n.startswith(PARTIAL)}
    closed=0
    for j in existing.values():
        if (j.board or j.company) in ok_boards and j.url not in live and j.status!="closed":
            j.status="closed";session.add(j);closed+=1
    session.commit()
    _last_discovery=time.monotonic()
    return {"found":len(found),"added":added,"closed":closed,"errors":errors,"cached":False}
