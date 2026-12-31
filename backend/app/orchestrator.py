import asyncio
from .agents.agents import DATA_AGENTS, WRITER_BRIEF, sentinel, writer
from .gemini import generate

ROUTES = [  # (trigger words, agents) — every matching intent contributes its agents
    (["find","search","discover","job","role","opening","position","hiring","vacanc"], ["Scout","Oracle"]),
    (["resume","cv","ats","tailor","fit"], ["Atlas"]),
    (["linkedin","recruiter","outreach","connect","network"], ["LinkedIn"]),
    (["portfolio","github","project"], ["Forge"]),
    (["email","gmail","mail","reply","follow up","follow-up"], ["Echo"]),
    (["application","applied","pipeline","status","interview","track"], ["Tracker"]),
    (["salary","pay","ctc","lpa","remote","location"], ["Oracle"]),
]
ORDER = ["Scout","Oracle","Tracker","Atlas","LinkedIn","Echo","Forge","Sentinel"]

def plan(message):
    q=message.lower()
    names={a for words,agents in ROUTES if any(w in q for w in words) for a in agents}
    if not names: names={"Oracle","Tracker"}
    names.add("Sentinel")
    return [n for n in ORDER if n in names]

async def route_command(message, context, session):
    names=plan(message)
    shared={}
    results=[]
    # 1) Data agents run first, in order, so later agents can use their findings.
    for n in names:
        if n in DATA_AGENTS: results.append(await DATA_AGENTS[n](message,context,session,shared))
    notes="\n\n".join(f"[{r.agent}] {r.summary}" for r in results)
    # 2) Writing agents and the JARVIS summary call Gemini concurrently.
    writers=[n for n in names if n in WRITER_BRIEF]
    prompt=("You are JARVIS, a truthful career operations orchestrator. Answer the user's request directly using the agent findings below; "
            "when roles were found, list the most relevant ones with company, location and link. Never fabricate candidate facts or claim an "
            "action happened without evidence. External actions require the user's approval.\n"
            f"Request: {message}\nCandidate context: {context}\nAgent findings:\n{notes or 'none'}\n"
            f"{'Specialist agents ' + ', '.join(writers) + ' are writing their own sections; do not repeat their work.' if writers else ''}")
    outputs=await asyncio.gather(generate(prompt),*(writer(n,message,context,notes) for n in writers))
    response,written=outputs[0],list(outputs[1:])
    results+=written
    # 3) Sentinel files any drafts for human approval.
    if "Sentinel" in names: results.append(sentinel(results,message,session))
    jobs=next((r.data.get("jobs") for r in results if r.agent=="Scout"),None)
    return {"assigned_agents":names,
            "agent_outputs":[{"agent":r.agent,"summary":r.summary,"next_step":r.next_step} for r in results],
            "response":response,"jobs":jobs or []}
