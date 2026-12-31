"""Gemini access: chat (with tool calling), transcription and speech, with fallback and cooldown."""
import asyncio
import logging
import time
from datetime import datetime, timezone
from .config import settings

log = logging.getLogger("jarvis.gemini")
# Voice needs quick turns: normal replies take 1-4s, so give up early and fall back.
PRIMARY_TIMEOUT_SECONDS = 12
FALLBACK_TIMEOUT_SECONDS = 20
TIMEOUT_COOLDOWN_SECONDS = 120
# Last outcome per model, shown on the dashboard's model status panel.
MODEL_STATUS: dict[str, dict] = {}
# After a quota (429) or overload (503) error, skip that model for a while instead of waiting on it every request.
COOLDOWN_SECONDS = 600
_cooldown_until: dict[str, float] = {}
_client = None

class GeminiUnavailable(Exception):
    pass

def client():
    global _client
    if _client is None:
        from google import genai
        from google.genai import types
        # v1beta serves the newest models and the -latest aliases
        _client = genai.Client(api_key=settings.gemini_api_key, http_options=types.HttpOptions(api_version="v1beta"))
    return _client

def _short(exc: Exception) -> str:
    text = str(exc)
    if "429" in text: return "Quota reached (429), resets daily; using fallback"
    if "503" in text: return "Model overloaded (503)"
    if "404" in text: return "Model retired or not found (404); update the model in .env"
    if "401" in text or "403" in text or "API key" in text: return "API key rejected; check GEMINI_API_KEY"
    return f"{type(exc).__name__}: {text[:160]}"

def _record(model, ok, started, error=""):
    MODEL_STATUS[model] = {"ok": ok, "latency_ms": int((time.monotonic() - started) * 1000),
                           "checked_at": datetime.now(timezone.utc).isoformat(), "error": error}

async def _try_models(models, run):
    """Call run(model) on each model in turn (skipping ones cooling down) until one succeeds."""
    if not settings.gemini_api_key:
        raise GeminiUnavailable("Gemini is not configured. Add GEMINI_API_KEY to .env.")
    candidates = [m for m in dict.fromkeys(models) if m]
    ready = [(m, t) for m, t in zip(candidates, (PRIMARY_TIMEOUT_SECONDS, FALLBACK_TIMEOUT_SECONDS))
             if _cooldown_until.get(m, 0) < time.monotonic()] or [(candidates[-1], FALLBACK_TIMEOUT_SECONDS)]
    last = ""
    for model, timeout in ready:
        started = time.monotonic()
        try:
            result = await asyncio.wait_for(run(model), timeout=timeout)
            _record(model, True, started)
            return result
        except asyncio.TimeoutError:
            last = f"No response within {timeout}s"
            _cooldown_until[model] = time.monotonic() + TIMEOUT_COOLDOWN_SECONDS
        except Exception as exc:
            last = _short(exc)
            if "429" in str(exc) or "503" in str(exc):
                _cooldown_until[model] = time.monotonic() + COOLDOWN_SECONDS
        _record(model, False, started, last)
        log.warning("Gemini %s failed: %s", model, last)
    raise GeminiUnavailable(last)

CHAT_MODELS = lambda: [settings.gemini_model, settings.gemini_fallback_model]

async def call(contents, config=None):
    """One model call with fallback; returns the full response (for tool calling)."""
    return await _try_models(CHAT_MODELS(), lambda m: client().aio.models.generate_content(model=m, contents=contents, config=config))

async def generate(contents) -> str:
    """Plain text answer; never raises (returns a readable failure note instead)."""
    try:
        r = await call(contents)
        return r.text or "Gemini returned an empty response."
    except GeminiUnavailable as e:
        return f"Gemini request failed safely ({e}). Agent findings above are still valid."

TRANSCRIPT_SCHEMA = {"type": "object", "properties": {
    "language": {"type": "string", "enum": ["en", "te", "hi", "mixed", "none"], "description": "main language spoken; 'mixed' for Telugu/Hindi mixed with English"},
    "text": {"type": "string", "description": "exactly what was said: Telugu in Telugu script, Hindi in Devanagari, English words (job titles, companies, tech terms) in Latin letters"},
    "english": {"type": "string", "description": "faithful English rendering of what was said; same as text if it was English"}},
    "required": ["language", "text", "english"]}

async def transcribe(audio: bytes, mime_type: str, vocabulary: str = "", hint: str = "auto") -> dict:
    """Speech-to-text in English, Telugu, Hindi or a mix. Returns {language, text, english}."""
    import json
    from google.genai import types
    expect = {"te": "Expect Telugu (often mixed with English). ", "hi": "Expect Hindi (often mixed with English). ",
              "en": "Expect Indian English. "}.get(hint, "The speaker may use English, Telugu, Hindi, or mix them. ")
    prompt = ("Transcribe this voice message from a job seeker in India to their assistant JARVIS. " + expect +
              "Write exactly the words spoken; don't summarise or answer. Keep job titles, company names, skills and city names in "
              "English with their correct spelling (e.g. SDE, LPA, CTC, Bengaluru, Node.js). "
              f"{('Words that may come up: ' + vocabulary + '. ') if vocabulary else ''}"
              "If there is no clear speech, return empty text with language 'none'.")
    cfg = types.GenerateContentConfig(response_mime_type="application/json", response_json_schema=TRANSCRIPT_SCHEMA, temperature=0)
    r = await call([types.Part.from_bytes(data=audio, mime_type=mime_type), prompt], cfg)
    try: d = json.loads(r.text or "{}")
    except ValueError: d = {"language": "en", "text": (r.text or "").strip(), "english": (r.text or "").strip()}
    text = (d.get("text") or "").strip()
    return {"language": d.get("language") or "en", "text": text, "english": (d.get("english") or text).strip()}

async def speak(text: str) -> bytes:
    """Natural-sounding speech (WAV) for JARVIS replies."""
    from google.genai import types
    cfg = types.GenerateContentConfig(response_modalities=["AUDIO"], speech_config=types.SpeechConfig(
        voice_config=types.VoiceConfig(prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=settings.gemini_tts_voice))))
    async def run(model):
        r = await client().aio.models.generate_content(model=model, contents=text, config=cfg)
        data = r.candidates[0].content.parts[0].inline_data
        return data.data if data.data[:4] == b"RIFF" else _wav(data.data)
    return await _try_models([settings.gemini_tts_model], run)

def _wav(pcm: bytes, rate=24000) -> bytes:
    import io, wave
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(pcm)
    return buf.getvalue()
