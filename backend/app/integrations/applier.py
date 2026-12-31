"""Fills a company's application form in a real browser window on the user's screen, then stops at Submit.

How it works, per application:
  1. open the board's own hosted form (Greenhouse embed / Lever /apply), not the company's wrapper page
  2. upload the resume file first (Lever re-fills fields from it, so ours must come after)
  3. read every question on the form: label, kind, choices
  4. answer from the user's saved application answers + profile (exact rules), then ask Gemini for the rest
     using only facts from the resume; anything it isn't sure of is left for the user
  5. fill, outline filled fields purple and unsure ones pink, show a banner, and wait
  6. watch the tab: when the company's thank-you page appears, report it so the role is marked applied

Submitting always stays with the user (an execute-level action, approved one at a time by pressing Submit).
CAPTCHAs are never touched: if one asks for a challenge, the user solves it.
"""
import asyncio
import os
import re
from pathlib import Path

DATA = Path("data")
RESUME_DIR = DATA / "resume"
BROWSER_DIR = DATA / "browser"

# ---------- which form to open ----------
def form_url(job) -> str:
    src, board, ext = (job.source or "").lower(), job.board or "", job.external_id or ""
    if src == "greenhouse" and board and ext:
        return f"https://job-boards.greenhouse.io/embed/job_app?for={board}&token={ext}"
    if src == "lever" and board and ext:
        return f"https://jobs.lever.co/{board}/{ext}/apply"
    m = re.match(r"(https://jobs\.lever\.co/[^/]+/[0-9a-f-]{36})/?$", job.url or "")
    if m: return f"{m.group(1)}/apply"
    m = re.match(r"(https://jobs\.ashbyhq\.com/[^/?#]+/[0-9a-f-]{36})", job.url or "")
    return f"{m.group(1)}/application" if m else job.url

def resume_path() -> Path | None:
    files = sorted(RESUME_DIR.glob("*"), key=lambda f: f.stat().st_mtime, reverse=True) if RESUME_DIR.exists() else []
    return files[0] if files else None

def save_resume(filename: str, raw: bytes) -> Path:
    RESUME_DIR.mkdir(parents=True, exist_ok=True)
    for old in RESUME_DIR.glob("*"): old.unlink()
    name = re.sub(r"[^\w.\- ]", "_", Path(filename).name)[:120] or "resume.pdf"
    path = RESUME_DIR / name
    path.write_bytes(raw)
    return path

# ---------- answering by rule ----------
# label pattern -> answer key. First match wins, so specific patterns come first.
RULES = [
    (r"\bfirst name|given name|preferred name", "first_name"),
    (r"\blast name|surname|family name", "last_name"),
    (r"^(full |legal )?name\b|^your name", "full_name"),
    (r"e-?mail", "email"),
    (r"phone|mobile|contact number", "phone"),
    (r"linkedin", "linkedin"),
    (r"github", "github"),
    (r"website|portfolio|personal (site|url)", "portfolio"),
    (r"expected (ctc|salary|compensation|pay)|salary expectation|desired (salary|compensation)", "expected_ctc"),
    (r"current (ctc|salary|compensation)|present (ctc|salary)", "current_ctc"),
    (r"notice period|when can you (start|join)|earliest (start|joining)", "notice_period"),
    (r"(years|yrs)\.? of (relevant |total |professional )?(work )?experience|total experience|experience in years", "years"),
    (r"authori[sz]ed to work|work authori[sz]ation|legally (allowed|eligible|permitted) to work|right to work", "work_authorized"),
    (r"sponsor", "needs_sponsorship"),
    (r"relocat", "relocate"),
    (r"current (company|employer|organi[sz]ation)|^company name|^org$|most recent (company|employer)", "current_company"),
    (r"current (title|designation|role|position)|^title\b|^job title|most recent title", "current_title"),
    (r"^country\b|country of residence", "country"),
    (r"current location|^location\b|^city\b|where are you (based|located)|current city", "location"),
    (r"\bgender\b", "gender"),
]
# Things a person should always decide themselves.
NEVER_GUESS = re.compile(r"consent|i agree|acknowledge|certify|terms|privacy|policy|signature|sign here|background check|criminal", re.I)

def rule_key(label: str) -> str | None:
    lab = re.sub(r"[*✱]", "", label or "").strip().lower()
    for pat, key in RULES:
        if re.search(pat, lab): return key
    return None

def pick_option(answer: str, options: list[str]) -> str | None:
    """The choice that matches an answer: exact, then prefix, then containment, then yes/no meaning."""
    a = (answer or "").strip().lower()
    if not a or not options: return None
    low = [o.strip().lower() for o in options]
    for test in (lambda o: o == a, lambda o: o.startswith(a) or a.startswith(o), lambda o: a in o or (len(o) > 2 and o in a)):
        for o, l in zip(options, low):
            if l and test(l): return o
    yes = a in ("yes", "y", "true")
    no = a in ("no", "n", "false")
    for o, l in zip(options, low):
        if (yes and l.startswith("yes")) or (no and l.startswith("no")): return o
    return None

# ---------- browser ----------
_pw = None
_ctx = None
_lock = asyncio.Lock()

async def browser():
    """One visible Chrome window kept open between applications (its own profile under data/browser)."""
    global _pw, _ctx
    async with _lock:
        if _ctx is not None: return _ctx  # cleared by the close handler when the user closes the window
        from playwright.async_api import async_playwright
        if _pw is None: _pw = await async_playwright().start()
        BROWSER_DIR.mkdir(parents=True, exist_ok=True)
        headless = os.getenv("JARVIS_HEADLESS") == "1"
        # X11 mode + in-memory GTK settings: on some GNOME/Wayland desktops Chrome aborts at start-up reading the
        # desktop's font settings (GLib "does not contain a key named 'antialiasing'") when driven by automation.
        env = {**os.environ, "GSETTINGS_BACKEND": "memory"}
        args = ["--start-maximized"] + ([] if headless else ["--ozone-platform=x11"])
        kw = dict(user_data_dir=str(BROWSER_DIR.resolve()), headless=headless, no_viewport=not headless, args=args, env=env)
        try: _ctx = await _pw.chromium.launch_persistent_context(channel="chrome", **kw)
        except Exception as chrome_err:
            try: _ctx = await _pw.chromium.launch_persistent_context(**kw)  # Playwright's own Chromium, if installed
            except Exception:
                raise RuntimeError(launch_problem(str(chrome_err))) from None
        _ctx.on("close", lambda *_: _forget())
        return _ctx

def launch_problem(err: str) -> str:
    """A short, readable reason Chrome didn't start."""
    if "Executable doesn't exist" in err or "is not found" in err: return "Google Chrome isn't installed. Install Chrome, then try again."
    if "ProcessSingleton" in err or "profile is already in use" in err.lower(): return "JARVIS's browser window is already open in another process. Close it and try again."
    if "DISPLAY" in err or "Missing X server" in err: return "No screen available to open the browser on."
    return "Chrome closed while starting. Close any JARVIS browser windows and try again."

def _forget():
    global _ctx
    _ctx = None

# Reads every question on the page and tags each control with data-jv so Python can find it again.
COLLECT_JS = r"""() => {
  const vis = e => e.type === 'file' || (!!(e.offsetWidth || e.offsetHeight || e.getClientRects().length) && e.getAttribute('aria-hidden') !== 'true'
                   && getComputedStyle(e).opacity !== '0' && e.tabIndex !== -1);
  const clean = t => (t || '').replace(/\s+/g, ' ').replace(/[✱*]\s*$/, '').trim();
  // The question text: the nearest label-like element around the control that isn't the option's own label.
  const around = e => {
    let a = e.parentElement;
    for (let up = 0; a && up < 7; up++, a = a.parentElement) {
      // stop once we reach a block that also holds other questions
      if ([...a.querySelectorAll('input, select, textarea')].some(x => x !== e && (!e.name || x.name !== e.name) && x.type !== 'hidden')) break;
      for (const l of a.querySelectorAll('.application-label, legend, label, [class*="label"], [class*="question-title"]')) {
        if (l.contains(e) || l.querySelector('input, select, textarea')) continue;
        const t = clean(l.innerText); if (t) return t;
      }
    }
    return '';
  };
  // a label's text without the text of controls nested inside it (a <select>'s options, for one)
  const ownText = l => { const c = l.cloneNode(true); c.querySelectorAll('select, textarea, input, option').forEach(x => x.remove()); return clean(c.textContent); };
  const labelOf = e => {
    const choice = e.type === 'radio' || e.type === 'checkbox';
    if (!choice && e.labels && e.labels[0]) { const t = ownText(e.labels[0]); if (t) return t; }
    const by = e.getAttribute('aria-labelledby'); if (by) { const t = by.split(' ').map(i => document.getElementById(i)).filter(Boolean).map(x => x.innerText).join(' '); if (clean(t)) return clean(t); }
    if (!choice && e.getAttribute('aria-label')) return clean(e.getAttribute('aria-label'));
    const t = around(e);
    if (!t && choice && e.labels && e.labels[0]) return clean(e.labels[0].innerText);  // lone consent checkbox
    return t;
  };
  const optText = e => clean((e.labels && e.labels[0] ? e.labels[0].innerText : '') || (e.closest('label') || {}).innerText || e.value);
  const out = [], groups = {}; let n = 0;
  for (const e of document.querySelectorAll('input, textarea, select')) {
    const t = (e.type || '').toLowerCase();
    if (['hidden', 'submit', 'button', 'search', 'image', 'reset'].includes(t) || !vis(e) || e.disabled) continue;
    if (/recaptcha|hcaptcha/i.test(e.name || e.id)) continue;
    const key = String(n++); e.setAttribute('data-jv', key);
    const req = e.required || e.getAttribute('aria-required') === 'true';
    if (t === 'radio' || t === 'checkbox') {
      const g = (t === 'checkbox' && !e.name) ? 'cb' + key : e.name;
      if (!groups[g]) { groups[g] = {key, kind: t, label: labelOf(e), options: [], keys: [], required: req, filled: false}; out.push(groups[g]); }
      groups[g].options.push(optText(e)); groups[g].keys.push(key); groups[g].required ||= req; groups[g].filled ||= e.checked;
      continue;
    }
    const kind = t === 'file' ? 'file' : e.tagName === 'SELECT' ? 'select' : e.getAttribute('role') === 'combobox' ? 'combobox' : e.tagName === 'TEXTAREA' ? 'textarea' : 'text';
    out.push({key, kind, label: labelOf(e) || clean(e.placeholder), options: kind === 'select' ? [...e.options].filter(o => o.value).map(o => clean(o.text)) : [],
              required: req, filled: kind === 'file' ? e.files.length > 0 : kind === 'select' ? !!e.value : !!e.value, id: e.id, name: e.name});
  }
  return out;
}"""

MARK_JS = r"""([sure, unsure, msg, auto]) => {
  const css = document.getElementById('jv-style') || Object.assign(document.createElement('style'), {id: 'jv-style'});
  css.textContent = `.jv-ok{outline:2px solid #8b5cf6!important;outline-offset:2px}.jv-check{outline:2px dashed #ec4899!important;outline-offset:2px;background:#fdf2f8!important}
   #jv-bar{position:fixed;z-index:2147483647;left:50%;top:12px;transform:translateX(-50%);background:#1e1b2e;color:#ede9fe;font:600 14px/1.4 system-ui,sans-serif;
   padding:12px 18px;border-radius:12px;box-shadow:0 10px 40px #0008;border:1px solid #8b5cf6;max-width:min(720px,92vw);display:flex;gap:12px;align-items:center}
   #jv-bar b{color:#c4b5fd}#jv-bar i{font-style:normal;color:#f9a8d4}#jv-bar button{all:unset;cursor:pointer;color:#a1a1aa;padding:0 4px}`;
  document.head.appendChild(css);
  for (const k of sure) { const e = document.querySelector(`[data-jv="${k}"]`); if (e) (e.closest('label') && e.type === 'radio' ? e.closest('label') : e).classList.add('jv-ok'); }
  let first = null;
  for (const k of unsure) { const e = document.querySelector(`[data-jv="${k}"]`); if (!e) continue; const t = e.type === 'radio' || e.type === 'checkbox' ? (e.closest('fieldset, .application-question, li') || e) : e; t.classList.add('jv-check'); first ||= t; }
  let bar = document.getElementById('jv-bar'); if (!bar) { bar = document.createElement('div'); bar.id = 'jv-bar'; document.body.appendChild(bar); }
  bar.innerHTML = `<span>◉ <b>JARVIS</b> ${msg}</span><button title="Hide">✕</button>`; bar.querySelector('button').onclick = () => bar.remove();
  window.__jvStop = false; if (auto) document.addEventListener('mousedown', () => { window.__jvStop = true; }, {once: true, capture: true});
  if (first) first.scrollIntoView({block: 'center', behavior: 'smooth'});
}"""

DONE_RE = re.compile(r"thank(s| you) for (applying|your (application|interest))|application (has been |was )?(successfully )?(submitted|received)|we('ve| have) received your application", re.I)

# what a job portal shows when it refuses a submission
BLOCKED = [
    (re.compile(r"error verifying your application|verification (failed|error)|couldn.t verify|flagged as (possible )?spam", re.I),
     "the site's bot check refused the submission from JARVIS's browser window"),
    (re.compile(r"(please )?(complete|solve) the (captcha|security check)|captcha (is )?required", re.I),
     "the site wants a CAPTCHA solved"),
    (re.compile(r"something went wrong|unable to submit|try again later", re.I), "the site had an error submitting"),
]

async def blocked(page) -> str:
    """Why the portal refused the last submit, if it shows one of its error banners."""
    try: text = await page.inner_text("body", timeout=2000)
    except Exception: return ""
    return next((why for rx, why in BLOCKED if rx.search(text)), "")

CAPTCHA_SEL = 'iframe[src*="hcaptcha"]:visible, iframe[src*="recaptcha/api2/bframe"]:visible, iframe[title*="challenge" i]:visible'

async def press_submit(page) -> str:
    """Press the form's own Submit button, on the user's spoken command. Returns 'sent', 'captcha', 'blocked: why',
    'needs: ...' (the page still shows required-field errors) or 'no-button'."""
    btn = None
    for sel in ('button[type="submit"]:visible', 'input[type="submit"]:visible',
                'button:visible:text-matches("^\\s*(submit|submit application|apply|send application)\\s*$", "i")'):
        loc = page.locator(sel)
        if await loc.count(): btn = loc.last; break
    if btn is None: return "no-button"
    await btn.scroll_into_view_if_needed(timeout=3000)
    await btn.click(timeout=5000)
    for _ in range(10):  # up to ~10s for the thank-you page or an error
        await page.wait_for_timeout(1000)
        if await submitted(page): return "sent"
        why = await blocked(page)
        if why: return f"blocked: {why}"
        if await page.locator(CAPTCHA_SEL).count(): return "captcha"
    errs = await page.evaluate("""() => [...document.querySelectorAll('[aria-invalid="true"], .error, .field-error, [class*="error-message"]')]
        .map(e => (e.closest('label,.application-question,.field,fieldset,div')?.innerText || e.innerText || '').trim().split('\\n')[0]).filter(Boolean).slice(0, 4)""")
    return "needs: " + "; ".join(dict.fromkeys(errs)) if errs else "unknown"

async def click_text(page, text: str) -> bool:
    """Click the button, link, option or choice whose visible text matches what the user said."""
    t = re.escape(text.strip())
    for sel in (f'button:visible:text-matches("^\\s*{t}\\s*$", "i")', f'[role="option"]:visible:text-matches("{t}", "i")',
                f'label:visible:text-matches("^\\s*{t}\\s*$", "i")', f'a:visible:text-matches("^\\s*{t}\\s*$", "i")',
                f'button:visible:text-matches("{t}", "i")', f'label:visible:text-matches("{t}", "i")'):
        loc = page.locator(sel)
        if await loc.count():
            await loc.first.scroll_into_view_if_needed(timeout=3000); await loc.first.click(timeout=5000); return True
    return False

async def submitted(page) -> bool:
    try:
        if re.search(r"/thanks|confirmation|/submitted", page.url): return True
        return bool(DONE_RE.search(await page.inner_text("body", timeout=2000)))
    except Exception:
        return False

async def fill(page, values: dict, fields: list) -> tuple[list, list]:
    """Put each answer into its control. Returns (filled keys, keys that need the user)."""
    done, need = [], []
    for f in fields:
        if f["kind"] == "file": continue
        v = values.get(f["key"])
        if v is None:
            if f["required"] and not f["filled"]: need.append(f["keys"][0] if f.get("keys") else f["key"])
            continue
        try:
            if f["kind"] in ("radio", "checkbox"):
                opt = pick_option(v, f["options"])
                if not opt: need.append(f["keys"][0]); continue
                k = f["keys"][f["options"].index(opt)]
                await page.locator(f'[data-jv="{k}"]').check(force=True, timeout=3000); done.append(k)
            elif f["kind"] == "select":
                opt = pick_option(v, f["options"])
                if not opt: need.append(f["key"]); continue
                await page.locator(f'[data-jv="{f["key"]}"]').select_option(label=opt, timeout=3000); done.append(f["key"])
            elif f["kind"] == "combobox":
                el = page.locator(f'[data-jv="{f["key"]}"]')
                await el.click(timeout=3000); await el.fill(""); await el.press_sequentially(str(v)[:40], delay=25)
                await page.wait_for_timeout(700)
                opts = page.locator('[role="option"]:visible')
                texts = [t.strip() for t in await opts.all_inner_texts()]
                opt = pick_option(v, texts)
                if opt is None: await el.press("Escape"); await el.fill(""); need.append(f["key"]); continue
                await opts.nth(texts.index(opt)).click(timeout=3000); done.append(f["key"])
            else:
                await page.locator(f'[data-jv="{f["key"]}"]').fill(str(v), timeout=3000); done.append(f["key"])
        except Exception:
            need.append(f["keys"][0] if f.get("keys") else f["key"])
    return done, need

async def combobox_options(page, fields: list) -> None:
    """Dropdowns built from text inputs only show their choices when opened; read them so Gemini can pick one."""
    for f in fields:
        if f["kind"] != "combobox" or f["filled"]: continue
        try:
            el = page.locator(f'[data-jv="{f["key"]}"]')
            await el.click(timeout=2000); await page.wait_for_timeout(350)
            f["options"] = [t.strip() for t in await page.locator('[role="option"]:visible').all_inner_texts()][:60]
            await el.press("Escape")
        except Exception:
            pass

async def upload_resume(page, fields: list, path: Path) -> bool:
    files = [f for f in fields if f["kind"] == "file"]
    target = next((f for f in files if re.search(r"resume|cv", f"{f['label']} {f.get('id','')} {f.get('name','')}", re.I)), files[0] if files else None)
    if not target: return False
    try:
        await page.locator(f'[data-jv="{target["key"]}"]').set_input_files(str(path), timeout=5000)
        return True
    except Exception:
        return False

async def open_cover_letter_box(page) -> None:
    """Greenhouse hides the cover-letter text box behind an 'Enter manually' button."""
    try:
        group = page.locator('div:has(> label:text-matches("cover letter", "i")), fieldset:has-text("Cover Letter")').first
        btn = group.locator('button:has-text("Enter manually")').first
        if await btn.count(): await btn.click(timeout=2000); await page.wait_for_timeout(300)
    except Exception:
        pass

# ---------- remembering what the user typed ----------
def norm_label(label: str) -> str:
    """The same question worded the same way on two forms gets the same key."""
    t = re.sub(r"[*✱?:()\[\]]", " ", (label or "").lower())
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s/+-]", " ", t)).strip()[:160]

# Current value of every control JARVIS tagged, as the user left it (read just before they press Submit).
READ_JS = r"""() => [...document.querySelectorAll('[data-jv]')].map(e => {
  let v = '';
  if (e.tagName === 'SELECT') v = e.selectedOptions[0] && e.value ? e.selectedOptions[0].text : '';
  else if (e.type === 'radio' || e.type === 'checkbox') v = e.checked ? 'checked' : '';
  else if (e.type === 'file') v = '';
  else if (e.getAttribute('role') === 'combobox') {
    const box = e.closest('[class*="container"], [class*="select"]');
    const shown = box && box.querySelector('[class*="single-value"], [class*="singleValue"]');
    v = shown ? shown.innerText : e.value;
  } else v = e.value;
  return {key: e.getAttribute('data-jv'), value: (v || '').trim()};
})"""
