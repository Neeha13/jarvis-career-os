from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from .database import create_db
from .config import settings
from .routers.api import router
from .routers.hud import router as hud_router
from .routers.assistant import router as assistant_router
from .routers.intel import router as intel_router
from .routers.apply import router as apply_router
from .routers.security import router as security_router
app=FastAPI(title="JARVIS Career OS API",version="1.0.0",description="Approval-gated career operations platform")
app.add_middleware(CORSMiddleware,allow_origins=settings.cors_origins,allow_credentials=True,allow_methods=["*"],allow_headers=["*"])

LOCAL_HOSTS = {"localhost", "127.0.0.1", "[::1]", "testserver"}
@app.middleware("http")
async def only_this_app(request, call_next):
    """Only JARVIS's own page may use the API. Blocks DNS rebinding (a site whose domain points at 127.0.0.1 reading your
    data) and cross-site requests (any web page you visit posting to localhost to approve, stop or send things)."""
    from fastapi.responses import JSONResponse
    if request.headers.get("host", "").rsplit(":", 1)[0] not in LOCAL_HOSTS:
        return JSONResponse({"detail": "Only the JARVIS app on this computer can use this API."}, 403)
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("origin")
        # a custom header can't be sent cross-site without a CORS preflight, which only the JARVIS page passes
        if request.headers.get("x-jarvis") != "1" or (origin and origin not in settings.cors_origins):
            return JSONResponse({"detail": "Blocked: this request didn't come from the JARVIS app."}, 403)
    return await call_next(request)

app.include_router(router)
app.include_router(hud_router)
app.include_router(assistant_router)
app.include_router(intel_router)
app.include_router(apply_router)
app.include_router(security_router)
@app.on_event("startup")
async def startup():
    create_db()
    import asyncio
    asyncio.create_task(_job_feed())

async def _job_feed():
    """Live job feed: check every board at startup and then every 30 minutes, so new postings arrive and closed ones drop out."""
    import asyncio, os
    from sqlmodel import Session
    from .database import engine
    from .integrations.jobs import discover_jobs, DISCOVERY_CACHE_SECONDS
    from .models import AuditEvent
    if os.environ.get("JARVIS_NO_FEED"): return
    while True:
        try:
            with Session(engine) as s:
                from . import security
                if security.paused(s): await asyncio.sleep(60); continue  # emergency stop: no background work
                r = await discover_jobs(s, force=True)
                s.add(AuditEvent(event_type="jobs.discovery", entity_type="job_source", entity_id="feed",
                                 detail=f"found={r['found']} added={r['added']} closed={r.get('closed',0)} errors={r['errors']}")); s.commit()
        except Exception:
            pass
        await asyncio.sleep(DISCOVERY_CACHE_SECONDS)
