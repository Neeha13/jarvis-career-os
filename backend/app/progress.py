"""What JARVIS is doing right now, step by step, so the screen can show it live.

One task at a time (this is a single-user app). Each step is shown as running, then done (with a result) or failed.
"""
import time
from contextlib import contextmanager

_task: dict | None = None

def start(title: str) -> None:
    global _task
    _task = {"id": int(time.time() * 1000), "title": title, "steps": [], "done": False, "started": time.time(), "ended": None}

def step(agent: str, text: str) -> int:
    """Begin a step (closing any running one) and return its index."""
    if _task is None: start("Working")
    for s in _task["steps"]:
        if s["state"] == "running": s["state"] = "done"
    _task["steps"].append({"agent": agent, "text": text, "result": "", "state": "running", "at": time.time()})
    return len(_task["steps"]) - 1

def result(text: str, i: int | None = None, failed: bool = False) -> None:
    """Finish a step with a short outcome ('Found 54 roles')."""
    if not _task or not _task["steps"]: return
    s = _task["steps"][-1 if i is None else i]
    s["result"], s["state"] = text, "error" if failed else "done"

def finish() -> None:
    if not _task: return
    for s in _task["steps"]:
        if s["state"] == "running": s["state"] = "done"
    _task["done"], _task["ended"] = True, time.time()

@contextmanager
def task(title: str):
    """Track a whole action; marks it finished even if it fails. Inside a running task (e.g. a voice request
    that triggers auto-apply) it just adds its steps to that task."""
    if _task and not _task["done"]:
        yield; return
    start(title)
    try: yield
    except Exception:
        if _task and _task["steps"] and _task["steps"][-1]["state"] == "running": result("Failed", failed=True)
        raise
    finally: finish()

def snapshot() -> dict | None:
    if not _task: return None
    return {**_task, "elapsed": round((_task["ended"] or time.time()) - _task["started"], 1)}
