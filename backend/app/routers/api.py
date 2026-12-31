from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session, select
from datetime import datetime, timezone
import json
from ..database import get_session
from ..models import Job, Application, AgentTask, AuditEvent, Approval
from ..schemas import JobCreate, StatusUpdate, CommandRequest, ApprovalDecision
from ..orchestrator import route_command
from ..config import settings
from ..integrations.jobs import discover_jobs
router=APIRouter(prefix="/api")
def log(session, kind, entity, ident, detail):
    session.add(AuditEvent(event_type=kind,entity_type=entity,entity_id=str(ident),detail=detail))
@router.get("/health")
def health(): return {"status":"ok","service":"jarvis-career-os","gemini_configured":bool(settings.gemini_api_key)}
@router.get("/overview")
def overview(session:Session=Depends(get_session)):
    jobs=session.exec(select(Job)).all(); apps=session.exec(select(Application)).all()
    tasks=session.exec(select(AgentTask).order_by(AgentTask.id.desc()).limit(8)).all()
    pending=session.exec(select(Approval).where(Approval.status=="pending")).all()
    return {"jobs_total":len(jobs),"applications_total":len(apps),"interviews":sum(a.status=="interview" for a in apps),"pending_approvals":len(pending),"recent_tasks":tasks}
@router.get("/jobs")
def jobs(limit:int=100,offset:int=0,q:str="",session:Session=Depends(get_session)):
    query=select(Job)
    for term in q.lower().split():  # every word must appear in title, company or location
        like=f"%{term}%"
        query=query.where(Job.title.ilike(like)|Job.company.ilike(like)|Job.location.ilike(like))
    return session.exec(query.order_by(Job.id.desc()).offset(offset).limit(min(limit,250))).all()
@router.post("/jobs")
def add_job(data:JobCreate,session:Session=Depends(get_session)):
    old=session.exec(select(Job).where(Job.url==data.url)).first()
    if old:return old
    item=Job(**data.model_dump());session.add(item);session.commit();session.refresh(item)
    log(session,"job.created","job",item.id,item.title);session.commit();session.refresh(item);return item
@router.get("/jobs/recommended")
def recommended(limit:int=40,session:Session=Depends(get_session)):
    """Roles matching the profile's target roles (any of them), India first."""
    from ..agents.agents import eligible, keywords, rank_jobs, years_of
    from ..assistant import get_profile
    p=get_profile(session);yrs=years_of(p.years_experience)
    roles=[r.strip() for r in p.target_roles.split(",") if r.strip()] or ["engineer"]
    jobs=[j for j in session.exec(select(Job)).all() if eligible(j,yrs)]; seen=set(); out=[]
    for role in roles[:4]:
        for j in rank_jobs(jobs,keywords(role))[0]:
            if j.id not in seen: seen.add(j.id); out.append(j)
    india=("india","bengaluru","bangalore","hyderabad")
    out.sort(key=lambda j:j.posted_at or "",reverse=True)  # newest first, then India first (stable sort)
    out.sort(key=lambda j:0 if any(h in j.location.lower() for h in india) else 1 if "remote" in j.location.lower() else 2)
    return out[:min(limit,100)]
@router.post("/jobs/discover")
async def discover(session:Session=Depends(get_session)):
    r=await discover_jobs(session,force=True)
    log(session,"jobs.discovery","job_source","configured",f"found={r['found']} added={r['added']} errors={r['errors']}");session.commit()
    return {**r,"message":f"Checked {len(settings.greenhouse_list)} Greenhouse and {len(settings.lever_list)} Lever boards: {r['found']} listings, {r['added']} new."}
@router.post("/jobs/{job_id}/application")
def track(job_id:int,session:Session=Depends(get_session)):
    job=session.get(Job,job_id)
    if not job:raise HTTPException(404,"Job not found")
    old=session.exec(select(Application).where(Application.job_id==job_id)).first()
    if old:return old
    item=Application(job_id=job_id);session.add(item);session.commit();session.refresh(item)
    log(session,"application.created","application",item.id,f"job_id={job_id}");session.commit();session.refresh(item);return item
@router.get("/applications")
def applications(session:Session=Depends(get_session)):
    rows=session.exec(select(Application,Job).join(Job,Job.id==Application.job_id,isouter=True).order_by(Application.updated_at.desc())).all()
    from ..integrations.applier import form_url
    from ..security import host_allowed
    return [{**a.model_dump(),"title":j.title if j else "","company":j.company if j else "","location":j.location if j else "","url":j.url if j else "","posted_at":j.posted_at if j else "",
             "source":j.source if j else "","fillable":bool(j) and host_allowed(form_url(j))} for a,j in rows]
@router.patch("/applications/{app_id}")
def update_app(app_id:int,data:StatusUpdate,session:Session=Depends(get_session)):
    item=session.get(Application,app_id)
    if not item:raise HTTPException(404,"Application not found")
    allowed={"saved","preparing","applied","assessment","interview","rejected","offer","withdrawn"}
    if data.status not in allowed:raise HTTPException(400,f"Status must be one of {sorted(allowed)}")
    item.status=data.status;item.notes=data.notes;item.updated_at=datetime.now(timezone.utc).isoformat()
    if data.status=="applied" and not item.applied_at:item.applied_at=item.updated_at
    session.add(item);log(session,"application.status_changed","application",item.id,data.status);session.commit();session.refresh(item);return item
@router.post("/command")
async def command(data:CommandRequest,session:Session=Depends(get_session)):
    result=await route_command(data.message,data.context,session)
    for name in result["assigned_agents"]:
        summary=next((x["summary"] for x in result["agent_outputs"] if x["agent"]==name),"")
        session.add(AgentTask(agent=name,title=data.message[:180],status="completed",result=summary))
    log(session,"orchestration.completed","command","latest",data.message[:500]);session.commit();return result
@router.get("/agents")
def agents(session:Session=Depends(get_session)):
    names=["JARVIS","Scout","Atlas","Echo","LinkedIn","Forge","Tracker","Oracle","Sentinel"]
    desc={"JARVIS":"Chief of Staff & orchestrator","Scout":"Job discovery","Atlas":"Resume intelligence","Echo":"Email intelligence","LinkedIn":"Professional networking","Forge":"Portfolio intelligence","Tracker":"Application operations","Oracle":"Career intelligence","Sentinel":"Approval & quality gate"}
    tasks=session.exec(select(AgentTask).order_by(AgentTask.id.desc()).limit(40)).all()
    return [{"name":n,"state":"standby","description":desc[n],"last_task":next((t.title for t in tasks if t.agent==n),None)} for n in names]
@router.post("/approvals")
def create_approval(payload:dict,session:Session=Depends(get_session)):
    item=Approval(action_type=payload.get("action_type","external_action"),summary=payload.get("summary","Review requested"),payload=json.dumps(payload.get("payload",{})))
    session.add(item);session.commit();session.refresh(item);log(session,"approval.requested","approval",item.id,item.summary);session.commit();session.refresh(item);return item
@router.get("/approvals")
def approvals(session:Session=Depends(get_session)):
    return session.exec(select(Approval).order_by(Approval.id.desc())).all()
@router.post("/approvals/{approval_id}/decision")
def decide(approval_id:int,data:ApprovalDecision,session:Session=Depends(get_session)):
    item=session.get(Approval,approval_id)
    if not item:raise HTTPException(404,"Approval not found")
    if item.action_type=="action":raise HTTPException(403,"Approve outside actions in Security & permissions")
    if data.decision not in {"approved","rejected"}:raise HTTPException(400,"Decision must be approved or rejected")
    item.status=data.decision;item.decided_at=datetime.now(timezone.utc).isoformat();session.add(item)
    log(session,"approval.decided","approval",item.id,data.decision);session.commit();session.refresh(item);return item
@router.get("/audit")
def audit(limit:int=100,session:Session=Depends(get_session)):
    return session.exec(select(AuditEvent).order_by(AuditEvent.id.desc()).limit(min(limit,500))).all()
