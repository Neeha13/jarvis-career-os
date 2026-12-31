"""Specialist agents. Data agents (Scout, Oracle, Tracker) work on real job/application data;
writing agents (Atlas, LinkedIn, Echo, Forge) use Gemini; Sentinel files drafts for human approval."""
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from sqlmodel import select
from ..gemini import generate
from ..integrations.jobs import discover_jobs
from ..models import Job, Application, Approval

@dataclass
class Result:
    agent: str
    summary: str
    next_step: str
    data: dict = field(default_factory=dict)

PURPOSE = {
    "Scout":"Job discovery and source verification", "Atlas":"Resume and job-description fit analysis",
    "Echo":"Read-only application email intelligence", "LinkedIn":"Profile audit and outreach drafting",
    "Forge":"GitHub and portfolio review", "Tracker":"Application pipeline operations",
    "Oracle":"Salary, location and remote eligibility analysis", "Sentinel":"Approval and truthfulness gate",
}

STOPWORDS = set("""a an and are any as at be by can could do find for from get give help i in is it jobs job
list look me my of on open openings or out please positions position role roles search show some that the
there this to vacancies want what which with you your discover all latest new current near based""".split())
INDIA_HINTS = ("india","bengaluru","bangalore","hyderabad","remote")  # first four = located in India

ACTION_VERBS = ("draft","write","send","email","mail","tailor","review","prepare","create","update","reply","message","improve","check")

def keywords(message):
    """Search terms from the job-search part of a request: '...PM jobs in Pune and draft an email' -> [pm, pune]."""
    from ..nlp import normalize
    clauses=re.split(r"\band\b|\bthen\b|[,;]|\.(?=\s|$)", normalize(message).lower())
    keep=[c for c in clauses if not c.strip().startswith(ACTION_VERBS)] or clauses
    words=[w for w in re.findall(r"[a-z0-9+#]+", " ".join(keep)) if w not in STOPWORDS and len(w)>1]
    return [w[:-1] if len(w)>4 and w.endswith("s") and not w.endswith("ss") else w for w in words]

def job_row(j):
    return {"id":j.id,"title":j.title,"company":j.company,"location":j.location,"url":j.url,"source":j.source}
def _hay(j):
    h=f"{j.title} {j.location} {j.company}".lower()
    return h+" bengaluru bangalore" if ("bangalore" in h or "bengaluru" in h) else h

FRESH_DAYS = 45
SENIOR = re.compile(r"\b(senior|sr|staff|principal|lead|director|head|vp|vice president|distinguished|architect|manager,? engineering|engineering manager|"
                    r"group product manager)\b|\b(engineer|developer|sde|swe|scientist|manager)\s*(iii|iv|v|3|4|5)\b|\bL[5-9]\b", re.I)  # level 3+ = several years in

def years_of(experience: str) -> float:
    """'1+', '2 years', '6 months' -> years; unknown -> 0."""
    m = re.search(r"(\d+(?:\.\d+)?)", experience or "")
    if not m: return 0.0
    n = float(m.group(1))
    return n / 12 if re.search(r"month", experience, re.I) else n

def eligible(job, years: float, now=None) -> bool:
    """Open, posted within FRESH_DAYS (or date unknown), and not a level far above the candidate's experience."""
    from datetime import datetime, timedelta, timezone
    if job.status == "closed": return False
    if job.posted_at:
        try:
            if datetime.fromisoformat(job.posted_at) < (now or datetime.now(timezone.utc)) - timedelta(days=FRESH_DAYS): return False
        except ValueError: pass
    if years < 4 and SENIOR.search(job.title): return False
    return True

def rank_jobs(jobs, terms):
    """Listings matching the most search terms (whole words), India first, then remote, then title relevance.
    Returns (matches, best_score)."""
    from ..nlp import correct, pattern
    if terms:  # fix misspelt / misheard words against words that really occur in the listings
        vocab={w for j in jobs for w in re.findall(r"[a-z0-9+#]+", _hay(j))}
        terms=correct(terms, vocab)
    pats=[pattern(t) for t in terms]  # each term also matches its synonyms (SDE ~ software engineer)
    scored=[(sum(bool(p.search(_hay(j))) for p in pats),j) for j in jobs]
    best=max((n for n,_ in scored),default=0)
    matches=[j for n,j in scored if n==best and n>0] if terms else list(jobs)
    def rank(j):
        l=j.location.lower()
        where=0 if any(h in l for h in INDIA_HINTS[:4]) else 1 if "remote" in l else 2
        title=j.title.lower()
        phrase=sum(f"{a} {b}" in title for a,b in zip(terms,terms[1:]))  # "product manager" beats "...manager, accounting products"
        return (where,-phrase,-sum(bool(p.search(title)) for p in pats))
    matches.sort(key=rank)
    return matches,best

# ---------- data agents ----------
async def scout(message, context, session, shared):
    status=await discover_jobs(session)
    # context['search'] lets the UI pass an explicit search phrase ('' = all roles, India first)
    terms=keywords(context['search']) if isinstance(context.get('search'),str) else keywords(message)
    jobs=session.exec(select(Job)).all()
    matches,best=rank_jobs(jobs,terms)
    shared["matches"]=matches
    top=matches[:15]
    src="" if status.get("cached") else f" Refreshed boards: {status['found']} listings, {status['added']} new."
    if status["errors"]: src+=f" Unreachable: {', '.join(status['errors'])}."
    if not top:
        return Result("Scout",f"No roles matching '{' '.join(terms)}' among {len(jobs)} stored listings.{src}",
                      "Try broader keywords, or add company boards to GREENHOUSE_BOARDS / LEVER_SITES in .env.")
    partial="" if not terms or best==len(terms) else f" (no listing matched every term; showing those matching {best} of {len(terms)})"
    lines="\n".join(f"• {j.title} — {j.company} ({j.location}) {j.url}" for j in top)
    return Result("Scout",f"Found {len(matches)} matching roles (searched {len(jobs)} listings for '{' '.join(terms) or 'all'}'){partial}. India first, then remote:{src}\n{lines}",
                  "Open Job Intelligence and click Track on roles worth pursuing.",{"jobs":[job_row(j) for j in top],"total":len(matches)})

async def oracle(message, context, session, shared):
    pool=shared.get("matches")
    if pool is None: pool=session.exec(select(Job)).all()
    if not pool: return Result("Oracle","No roles to analyse yet.","Run a job search first.")
    loc=Counter(j.location for j in pool).most_common(6)
    remote=sum("remote" in j.location.lower() for j in pool)
    india=sum(any(h in j.location.lower() for h in INDIA_HINTS[:4]) for j in pool)
    disclosed=sum(j.salary_range!="Not disclosed" for j in pool)
    target=context.get("salary_target","not set")
    return Result("Oracle",
        f"Across {len(pool)} roles: {india} located in India, {remote} list remote. Top locations: "
        + "; ".join(f"{l} ({n})" for l,n in loc)
        + f". Salary disclosed on {disclosed} of {len(pool)} postings, so your target ({target}) can't be verified from the listings.",
        "Confirm salary and remote eligibility with the recruiter before applying.")

async def tracker(message, context, session, shared):
    apps=session.exec(select(Application)).all()
    if not apps: return Result("Tracker","No applications tracked yet.","Track a role from Job Intelligence to start your pipeline.")
    counts=Counter(a.status for a in apps)
    jobs={j.id:j for j in session.exec(select(Job).where(Job.id.in_([a.job_id for a in apps]))).all()}
    lines="\n".join(f"• {jobs[a.job_id].title if a.job_id in jobs else '#'+str(a.job_id)} — {a.status}: {a.next_action}" for a in apps[:10])
    return Result("Tracker",f"{len(apps)} applications: "+", ".join(f"{n} {s}" for s,n in counts.items())+f"\n{lines}",
                  "Update statuses as you hear back so the pipeline stays accurate.")

# ---------- writing agents (Gemini) ----------
WRITER_BRIEF = {
    "Atlas":"Assess how the candidate fits the roles found and list concrete resume changes. Use only candidate facts given; mark anything unknown as 'to verify'.",
    "LinkedIn":"Draft a short, personalised LinkedIn connection/outreach message (under 300 characters) and 3 profile improvements. Use placeholders like [Recruiter name] where facts are unknown.",
    "Echo":"Gmail is NOT connected, so you cannot read the mailbox. If an email is requested, draft it (subject + body). Otherwise explain what to look for in recruiter emails.",
    "Forge":"GitHub is NOT connected. Give a checklist for reviewing the candidate's portfolio projects (README, demo, tests, measurable outcomes) tailored to the request.",
}

async def writer(name, message, context, data_notes):
    prompt=(f"You are {name}, the {PURPOSE[name]} agent in a career assistant. Be concise and practical. "
            "Never invent candidate facts or claim actions were taken.\n"
            f"Task: {WRITER_BRIEF[name]}\nUser request: {message}\nCandidate context: {json.dumps(context)}\n"
            f"Findings from other agents:\n{data_notes or 'none'}")
    return Result(name,await generate(prompt),"Review and edit before using.")

def sentinel(results, message, session):
    drafts=[r for r in results if r.agent in ("LinkedIn","Echo") and not r.summary.startswith("Gemini ")]
    for r in drafts:
        session.add(Approval(action_type=f"{r.agent.lower()}_draft",summary=f"{r.agent} draft for: {message[:120]}",payload=json.dumps({"draft":r.summary})))
    session.commit()
    msg=f"Filed {len(drafts)} draft(s) in Approvals & Audit — nothing is sent until you approve." if drafts else "No external actions proposed; nothing needs approval."
    return Result("Sentinel",msg+" Findings above come from live board data or are marked as drafts.","Review pending approvals." if drafts else "No action needed.")

DATA_AGENTS={"Scout":scout,"Oracle":oracle,"Tracker":tracker}
