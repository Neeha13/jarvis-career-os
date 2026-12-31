"""Language handling for the voice assistant and job search.

- detect_language: English, Telugu or Hindi from the script of the text (typed or transcribed)
- normalize: puts the job-search vocabulary Indian job seekers say into one canonical spelling
  ("s d e one" -> "SDE 1", "lakhs per annum" -> "LPA", "c plus plus" -> "C++", "gurgaon" -> "Gurugram")
- expand / pattern: synonyms, so a search for "SDE" also finds "Software Engineer" and "PM" finds "Product Manager"
- correct: fixes misspelt or misheard search words against the words that really occur in job listings
- vocabulary: the domain words passed to speech-to-text so names and jargon are spelled right
"""
import difflib
import re

LANGUAGES = {"en": "English", "te": "Telugu", "hi": "Hindi"}

def detect_language(text: str) -> str:
    """'te' / 'hi' if the text is mostly in Telugu / Devanagari script, else 'en' (romanised Telugu/Hindi counts as 'en')."""
    letters = [c for c in text or "" if c.isalpha()]
    if not letters: return "en"
    te = sum("ఀ" <= c <= "౿" for c in letters)
    hi = sum("ऀ" <= c <= "ॿ" for c in letters)
    if max(te, hi) / len(letters) < 0.3: return "en"
    return "te" if te >= hi else "hi"

# common words of Telugu / Hindi typed in English letters ("naaku SDE jobs kavali", "mujhe job chahiye")
_ROMAN = {
    "te": set("""naaku naku nenu nuvvu meeru memu manam kavali kaavali kavalante cheppu cheppandi chey cheyyi cheyandi cheyyandi
        enti emiti em ela elaa unnayi unnai undi undhi ledu ledhu kaadu kadu avunu ivvu ivvandi chupinchu choopinchu chudu choodu
        inka kuda kooda ante sare bagundi baagundi entha enni ekkada eppudu evaru endukante enduku vachindi vastundi raledu
        pampu pampinchu rayi raayi chesanu chesavu chesindi kosam tho lo emi emaina cheyali cheyyali avvaledu avvatledu ayindi
        aindi avutundi kaledu raadu telidu teliyadu teliyatledu unna vundi ippudu appudu chesi cheste chesthe adi idi naa mee nee
        chala chaala konchem baaga bagaa enduku endhuku ivvali pettu pettandi chudandi choodandi vellu vellali ochindi vachhindi""".split()),
    "hi": set("""mujhe mujhko mera meri mere hamara humko aap aapka tum tumhara kya kyun kaise kahan kab kitna kitni chahiye
        chahta chahti hai hain tha thi nahi nahin karo kariye kijiye karna batao bataiye dikhao dikhaiye bhejo likho aur bhi
        wala wali wale accha acha theek thik haan ji abhi kuch sab koi mein se ko ka ke liye""".split()),
}

# Telugu verb endings: avvaledu, cheyali, cheppandi, vastundi, chesanu ...
_TE_END = re.compile(r"(aledu|atledu|ali|alli|andi|tundi|thundi|stundi|sanu|savu|indi|aaru|aru)$")

def romanized_language(text: str) -> str:
    """'te' / 'hi' when English-letter text is really Telugu / Hindi, else 'en'."""
    words = re.findall(r"[a-z]+", (text or "").lower())
    if not words: return "en"
    hits = {k: sum(w in v for w in words) for k, v in _ROMAN.items()}
    hits["te"] += sum(1 for w in words if w not in _ROMAN["te"] and len(w) > 4 and _TE_END.search(w))
    best = max(hits, key=hits.get)
    other = min(hits, key=hits.get)
    if hits[best] >= 2 and hits[best] > hits[other] and hits[best] / len(words) >= 0.2: return best
    # a short request with one unmistakable word ("resume upload cheyyandi", "jobs chahiye")
    strong = {k: [w for w in words if w in v and len(w) >= 6] for k, v in _ROMAN.items()}
    if len(words) <= 6 and hits[best] == 1 and strong[best] and not hits[other]: return best
    return "en"

def spoken_language(text: str, hint: str = "") -> str:
    """The language to answer in: the transcriber's hint if it's definite, else the script, else romanised words."""
    if hint in ("te", "hi"): return hint
    script = detect_language(text)
    if script != "en": return script
    if hint == "en": return "en"
    return romanized_language(text)  # typed, or a 'mixed' turn written in English letters

# ---------- canonical spellings (applied to English text, case-insensitive, whole words) ----------
_CANON = [
    (r"\bs\.?\s?d\.?\s?e\.?\b", "SDE"), (r"\bs\.?\s?w\.?\s?e\.?\b", "SWE"), (r"\bsdet\b", "SDET"),
    (r"\bSDE[\s-]*(one|i|1)\b", "SDE 1"), (r"\bSDE[\s-]*(two|ii|2)\b", "SDE 2"), (r"\bSDE[\s-]*(three|iii|3)\b", "SDE 3"),
    (r"\bc\s*plus\s*plus\b|\bcpp\b", "C++"), (r"\bc\s*sharp\b", "C#"), (r"\bdot\s*net\b", ".NET"),
    (r"\bnode\s*(?:dot\s*)?js\b", "Node.js"), (r"\breact\s*(?:dot\s*)?js\b", "React"), (r"\bnext\s*(?:dot\s*)?js\b", "Next.js"),
    (r"\bjava\s*script\b", "JavaScript"), (r"\btype\s*script\b", "TypeScript"), (r"\bpy\s*torch\b", "PyTorch"),
    (r"\bfast\s*api\b", "FastAPI"), (r"\bpost\s*gres(?:ql)?\b", "PostgreSQL"), (r"\bmongo\s*db\b", "MongoDB"),
    (r"\bkubernetes|\bk8s\b|\bkuber\s*netes\b", "Kubernetes"), (r"\bdev\s*ops\b", "DevOps"), (r"\bml\s*ops\b", "MLOps"),
    (r"\bgen\s*ai\b|\bgenerative\s+a\.?\s?i\.?\b", "GenAI"), (r"\bl\.?\s?l\.?\s?m\.?s?\b", "LLM"),
    (r"\ba\.?\s?w\.?\s?s\.?\b", "AWS"), (r"\bg\.?\s?c\.?\s?p\.?\b", "GCP"),
    (r"\blakhs?\s+per\s+annum\b|\blpa\b|\bl\.p\.a\.?\b", "LPA"), (r"\bc\.?\s?t\.?\s?c\.?\b", "CTC"),
    (r"\bj\.?\s?d\.?\b(?=\s|$)", "JD"), (r"\ba\.?\s?t\.?\s?s\.?\b", "ATS"),
    (r"\bwork\s+from\s+home\b|\bwfh\b", "remote"), (r"\bfull\s*-?\s*stack\b", "full stack"),
    (r"\bfront\s*-?\s*end\b", "frontend"), (r"\bback\s*-?\s*end\b", "backend"),
    (r"\bbanglore\b|\bbengalore\b|\bbangaluru\b", "Bengaluru"), (r"\bgurgaon\b", "Gurugram"), (r"\bbombay\b", "Mumbai"),
    (r"\bhyd\b|\bhydrabad\b|\bhyderbad\b", "Hyderabad"), (r"\bmadras\b", "Chennai"), (r"\bpoona\b", "Pune"),
]
_CANON = [(re.compile(p, re.I), r) for p, r in _CANON]

def normalize(text: str) -> str:
    """Canonical spellings of job-search jargon. Only touches English words; other scripts pass through."""
    out = text or ""
    for pat, rep in _CANON: out = pat.sub(rep, out)
    return re.sub(r"\s{2,}", " ", out).strip()

# ---------- search synonyms ----------
# Each search term also matches these phrases in a job title/location (whole words).
SYNONYMS = {
    "sde": ["software development engineer", "software engineer", "sde"], "swe": ["software engineer", "swe"],
    "sdet": ["sdet", "software development engineer in test", "test engineer", "qa engineer"],
    "pm": ["product manager", "pm"], "apm": ["associate product manager", "apm"],
    "ml": ["machine learning", "ml"], "ai": ["artificial intelligence", "ai", "genai", "llm"], "genai": ["genai", "generative ai", "llm", "ai"],
    "llm": ["llm", "large language model", "genai"], "nlp": ["nlp", "natural language"],
    "frontend": ["frontend", "front end", "front-end", "ui engineer"], "backend": ["backend", "back end", "back-end", "server"],
    "fullstack": ["full stack", "fullstack", "full-stack"], "full": ["full stack", "full"],
    "devops": ["devops", "site reliability", "sre", "platform engineer", "infrastructure"], "sre": ["sre", "site reliability", "devops"],
    "qa": ["qa", "quality", "test", "sdet"], "ds": ["data scientist", "data science"], "de": ["data engineer"],
    "fresher": ["new grad", "graduate", "entry level", "junior", "associate", "intern", "early career", "fresher"],
    "intern": ["intern", "internship", "apprentice"], "junior": ["junior", "associate", "entry level", "new grad"],
    "remote": ["remote", "work from home", "anywhere"],
    "bengaluru": ["bengaluru", "bangalore"], "bangalore": ["bangalore", "bengaluru"], "gurugram": ["gurugram", "gurgaon"],
    "gurgaon": ["gurgaon", "gurugram"], "mumbai": ["mumbai", "bombay"], "ncr": ["delhi", "noida", "gurugram", "gurgaon", "ncr"],
    "india": ["india", "bengaluru", "bangalore", "hyderabad", "pune", "chennai", "mumbai", "gurugram", "gurgaon", "noida", "delhi"],
    "developer": ["developer", "engineer"], "engineer": ["engineer", "developer"],
}

def expand(term: str) -> list[str]:
    return SYNONYMS.get(term.lower(), [term.lower()])

def pattern(term: str) -> re.Pattern:
    """Whole-word regex for a term and its synonyms (plural s/es allowed)."""
    alts = sorted({re.escape(p).replace(r"\ ", r"[\s-]+") for p in expand(term)}, key=len, reverse=True)
    return re.compile(rf"\b(?:{'|'.join(alts)})(?:s|es)?\b")

def correct(terms: list[str], vocab: set[str]) -> list[str]:
    """Replace a word that appears nowhere in the listings with its closest real word ('enginer' -> 'engineer')."""
    out = []
    for t in terms:
        if t in vocab or t in SYNONYMS or len(t) < 4 or any(c.isdigit() for c in t):
            out.append(t); continue
        close = difflib.get_close_matches(t, vocab, n=1, cutoff=0.82)
        out.append(close[0] if close else t)
    return out

DOMAIN_TERMS = ["JARVIS", "SDE", "SDE 1", "SDE 2", "SDET", "SWE", "LPA", "CTC", "ATS", "JD", "notice period", "fresher", "referral",
                "Greenhouse", "Lever", "Ashby", "LinkedIn", "Naukri", "GitHub", "resume", "cover note", "full stack", "frontend", "backend",
                "DevOps", "MLOps", "GenAI", "LLM", "FastAPI", "React", "Next.js", "Node.js", "TypeScript", "Kubernetes", "AWS", "Azure", "GCP",
                "Hyderabad", "Bengaluru", "Pune", "Chennai", "Gurugram", "Noida", "Mumbai", "Remote India"]

def vocabulary(companies: list[str], titles: list[str], skills: list[str], limit: int = 140) -> str:
    """Words speech-to-text should expect, most useful first: domain terms, the user's skills, companies, common title words."""
    from collections import Counter
    title_words = Counter(w for t in titles for w in re.findall(r"[A-Za-z][A-Za-z+#.]{2,}", t))
    common = [w for w, _ in title_words.most_common(40)]
    seen, out = set(), []
    for w in [*DOMAIN_TERMS, *skills[:30], *companies[:50], *common]:
        k = w.strip().lower()
        if k and k not in seen: seen.add(k); out.append(w.strip())
    return ", ".join(out[:limit])
