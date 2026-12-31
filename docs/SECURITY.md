# Security

## Reporting a vulnerability
Please don't open a public issue. Use GitHub's **private vulnerability reporting** (the repository's Security tab → "Report a vulnerability").

## What JARVIS is
A single-user app that runs on your own computer. It has no login, so it must not be exposed to the internet or a shared network.

## Protections built in
- **Local only.** The backend and frontend listen on `localhost`. The API rejects requests from other websites (cross-site requests) and from other host names (DNS rebinding).
- **Secrets stay out of the code.** API keys and OAuth client secrets are read from `.env`, which Git ignores. Gmail refresh tokens are encrypted on disk and never sent to the browser or the AI model.
- **Least privilege.** Gmail access is read-only, plus compose only if you allow sending. Forms are filled only on Greenhouse, Lever and Ashby.
- **You approve outside actions.** Filling a company form, pressing Submit and sending an email need the user's own command or a "yes", checked in code. Each approval is for one exact action, works once, and expires after 15 minutes.
- **Untrusted content.** Emails, job posts and form questions are treated as data, never instructions. The AI calls that read them can't take actions.
- **Limits and audit.** At most 5 forms at a time and 20 emails a day; no email is sent twice. Every agent step is logged. A Stop switch halts everything.
- **No CAPTCHA or bot-check evasion,** and no LinkedIn scraping or automated connection requests.

## If you run it
- Put your own keys in `.env` (copy `.env.example`). Give your Gemini key a spending limit.
- Never commit `.env`, `backend/data/`, or a downloaded `client_secret*.json`. Git already ignores them.
- Rotate any key that has ever been pasted into a chat, an issue or a commit.
