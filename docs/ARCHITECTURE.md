# Architecture
Next.js browser UI -> FastAPI -> deterministic intent router -> specialist agent modules -> Gemini synthesis (optional) -> SQLite persistence. The API owns jobs, applications, tasks, approvals and audit events.

Agents: JARVIS orchestrator; Scout discovery; Atlas resume/JD fit; Echo read-only email intelligence; LinkedIn profile/outreach drafts; Forge portfolio review; Tracker application operations; Oracle eligibility and compensation; Sentinel approval and truthfulness gate.

Current agent modules are extension points with safe task summaries, not autonomous external operators. Discovery supports configured Greenhouse and Lever public boards only.
