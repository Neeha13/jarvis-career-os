from pydantic import BaseModel
class JobCreate(BaseModel):
    title: str; company: str; location: str = "Not specified"; url: str; source: str = "manual"
    employment_type: str = "Unknown"; salary_range: str = "Not disclosed"; experience: str = "Not disclosed"
    remote_policy: str = "Unverified"; eligibility: str = "Unverified"; fit_score: int = 0; notes: str = ""
class StatusUpdate(BaseModel): status: str; notes: str = ""
class CommandRequest(BaseModel): message: str; context: dict = {}
class ApprovalDecision(BaseModel): decision: str
