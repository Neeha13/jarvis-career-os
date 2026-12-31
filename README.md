# JARVIS Career OS
A separate, local-first career operations workspace with a modern agent floor and enterprise command centre.

## Run locally (no Docker)
Needs Python 3.12+ and Node 18.18+.
```bash
./run-dev.sh                                   # UI http://localhost:3000, API docs http://localhost:8000/docs
BACKEND_PORT=8010 FRONTEND_PORT=3010 ./run-dev.sh   # if 3000/8000 are already in use
```
The script creates `.env` from `.env.example` and installs dependencies on first run. Ctrl+C stops both servers.

Run backend tests: `cd backend && .venv/bin/python -m pytest -q`

## Using JARVIS
One screen, no scrolling. Click any tile, agent or card to open its pop-up; Esc closes it. Updates pop up in the middle of the screen and JARVIS says them out loud (turn off under Settings → Voice updates). **?** (top right) explains every feature.
- **Talk:** tap the core or **Talk to JARVIS**. Core colours: blue listening, pink thinking/working, purple speaking. Press **Type** if you can't speak.
- **Auto-apply:** JARVIS picks fresh roles matching your target roles and prepares each with a cover note. Say "apply to as many as you can".
- **Fill for me:** fill in **Application answers** once (contact details, notice period, CTC, work authorisation) and attach your resume file. Then **Fill for me** (or "fill the next three") opens each form in a Chrome window on your screen, attaches the resume, pastes the cover note, and answers the questions from your saved answers and resume. Anything it isn't sure of is outlined pink; consent boxes are always left to you. You press **Submit**, since company forms use CAPTCHAs, and the role is marked applied when the thank-you page appears. It uses Playwright with your installed Chrome and keeps its own browser profile in `backend/data/browser`.
- **Security & permissions (shield icon):** JARVIS is *semi-autonomous*. It reads (job listings, job emails) and prepares (drafts, cover notes, tracker updates) on its own. Anything that leaves your computer is an *execute* action and needs your OK for that exact action: filling a company form, or sending an email. Approvals are single-use and expire after 15 minutes. Submitting applications and sending LinkedIn messages stay with you; deleting or forwarding mail, changing settings, and unknown actions are always refused. The voice agent can't approve anything or change permissions. **Stop all agent activity** blocks everything except reading and closes the browser. Gmail tokens are encrypted at rest (`backend/data/secret.key`), never shown to the screen or the model, and revoked at Google on disconnect. Gmail asks only for the scopes your permissions need, reads only job-related mail, treats email text as untrusted data, and never changes an application from an unclear or ambiguous email; it lists those for you to check. Emails go only to recruiters you saved or addresses in the job post, at most 20 a day, never twice.
- **Only fresh, right-level jobs:** roles still open on the company's board, posted in the last 45 days, and not Senior/Staff/Lead when your experience is under 4 years. Boards are re-checked at startup and every 30 minutes; postings that disappear are closed.
- **Agent team** (left): live status of each agent; click one to open its work.
- **Intelligence** (right):
  - **Resume ATS:** score against your target roles or one job, with missing keywords and fixes.
  - **LinkedIn:** paste your profile or upload its PDF export (LinkedIn has no API for this).
  - **Portfolio:** GitHub username → project score and tips.
  - **Gmail:** reads job emails read-only and moves applications forward (interview invite → Interview). Needs `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET`; the Gmail pop-up shows the 5 setup steps.
- **Messages:** JARVIS writes recruiter emails and LinkedIn notes; you edit, copy and send.
- **Profile:** drag your resume anywhere on the page; check and fix what JARVIS filled in. **Target roles:** pick from roles your resume fits, with live opening counts.

How the voice works: the mic uses echo cancellation and noise suppression; your turn is transcribed by Gemini (accurate names and Indian English); Gemini decides which tools to call (search, track, update status, update profile, save draft, approve); the reply is spoken with Gemini's natural voice (`GEMINI_TTS_MODEL`), falling back to the browser's voice. Drafts are never sent automatically.

## Run with Docker
`docker compose up --build`, then open http://localhost:3000 and http://localhost:8000/docs.

## Environment variables (`.env`)
| Variable | Required? | Where to get it |
|---|---|---|
| `GEMINI_API_KEY` | Optional | https://aistudio.google.com/apikey (sign in with Google, "Create API key"). Without it the app runs in local deterministic mode. |
| `GEMINI_MODEL` / `GEMINI_FALLBACK_MODEL` | No | Default `gemini-3.5-flash-lite` (fast, about 1s per reply), falling back to `gemini-3.1-flash-lite` if the first is overloaded, slow or retired. |
| `GEMINI_TTS_MODEL` / `GEMINI_TTS_VOICE` | No | JARVIS's speaking voice. Default `gemini-3.8-flash-lite-tts`, voice `Charon`. |
| `DATABASE_URL` | No | SQLite file under `backend/data/`. Docker overrides it to `/data/jarvis.db`. |
| `API_CORS_ORIGINS` | No | Frontend URL(s), comma-separated. `run-dev.sh` sets it from `FRONTEND_PORT`. |
| `GREENHOUSE_BOARDS` | Optional | Company slugs from public boards: `boards.greenhouse.io/<slug>` (e.g. `stripe,airbnb`). |
| `LEVER_SITES` | Optional | Company slugs from `jobs.lever.co/<slug>` (e.g. `spotify,palantir`). |

## Included
Next.js UI, FastAPI API, SQLite persistence, nine-agent routing, Gemini-only synthesis, configured public Greenhouse/Lever board adapters, job/application tracking, approval queue, audit events, Docker Compose and backend tests.

## Honest integration status
Greenhouse/Lever discovery queries only board slugs you configure; it is not exhaustive coverage of job websites. Gmail is a read-only integration scaffold described in `docs/GMAIL_SETUP.md`, not an active connection. LinkedIn scraping, auto-messaging and automatic applications are not enabled. Salary and remote eligibility remain unknown unless source evidence provides them. This local build has no authentication and must not be exposed publicly without hardening.
