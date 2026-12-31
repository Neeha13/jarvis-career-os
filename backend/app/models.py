from typing import Optional
from datetime import datetime, timezone
from sqlmodel import SQLModel, Field
def now(): return datetime.now(timezone.utc).isoformat()
class Job(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    title: str; company: str; location: str = "Not specified"; url: str
    source: str = "manual"; employment_type: str = "Unknown"; salary_range: str = "Not disclosed"
    experience: str = "Not disclosed"; remote_policy: str = "Unverified"; eligibility: str = "Unverified"
    fit_score: int = 0; status: str = "discovered"; checked_at: str = Field(default_factory=now); notes: str = ""
    posted_at: str = ""      # when the company first published it (from the board); "" = unknown
    board: str = ""; external_id: str = ""   # board slug + posting id, to fetch the full description on demand
    description: str = ""    # cached plain-text description, filled when first needed
class Application(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    job_id: int = Field(index=True); status: str = "saved"; next_action: str = "Review job and decide whether to apply"
    applied_at: Optional[str] = None; updated_at: str = Field(default_factory=now); notes: str = ""
class AgentTask(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    agent: str; title: str; status: str = "queued"; result: str = ""
    created_at: str = Field(default_factory=now); updated_at: str = Field(default_factory=now)
class AuditEvent(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    event_type: str; entity_type: str; entity_id: str; detail: str; created_at: str = Field(default_factory=now)
class Approval(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    action_type: str; summary: str; payload: str = "{}"; status: str = "pending"
    created_at: str = Field(default_factory=now); decided_at: Optional[str] = None
class Profile(SQLModel, table=True):
    """The candidate's own profile; JARVIS reads it for fit checks and updates it by voice or resume upload."""
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str = ""; headline: str = ""; years_experience: str = ""
    skills: str = ""; target_roles: str = ""
    target_locations: str = "Hyderabad, Bengaluru, Remote India"; salary_target: str = "₹8–15 LPA"
    summary: str = ""; notes: str = ""
    suggested_roles: str = "[]"  # JSON list of role titles the resume fits, offered as options
    github: str = ""             # GitHub username for the portfolio review
    ats: str = "{}"; portfolio: str = "{}"; linkedin: str = "{}"   # last review results, JSON
    resume_filename: str = ""; resume_text: str = ""
    updated_at: str = Field(default_factory=now)
class Message(SQLModel, table=True):
    """Conversation history with JARVIS. `data` holds JSON for jobs shown and actions taken."""
    id: Optional[int] = Field(default=None, primary_key=True)
    role: str; text: str; data: str = "{}"; voice: bool = False
    created_at: str = Field(default_factory=now)
class Integration(SQLModel, table=True):
    """Small key/value store for connected services (e.g. Gmail tokens and last sync)."""
    key: str = Field(primary_key=True); value: str = "{}"; updated_at: str = Field(default_factory=now)
