"""DualSurance - Phase 0 - llm.py

The ONLY module allowed to call the Gemini SDK (google-genai).

  gemini_json(prompt, schema=None, pdf_path=None, model=None, temperature=0.1, timeout=None) -> dict | list
  gemini_text(prompt, pdf_path=None, model=None, temperature=0.1, timeout=None)              -> str
  print_stats(), stats(), save_partial(path, obj)

Behaviour
  * Disk cache in cache/llm/<WORKER>/ab/<sha256>.json. Key = sha256 of
    kind | model | prompt | schema_json | pdf_sha256   (kind = json/text so the two never collide).
    Only validated results are cached, so a cache hit never costs a call.
  * PDFs are uploaded with the Files API once per file sha256; the file name is kept in
    cache/llm/<WORKER>/files_index.json and reused for FILES_API_REUSE_HOURS.
  * Client-side rate limiter (RPM per model from config), per-run call cap (MAX_CALLS_PER_RUN).
  * Retries with exponential backoff + jitter on 429 / 5xx / network timeouts (max LLM_MAX_RETRIES).
  * timeout=<seconds> is a hard deadline for the whole call (waiting + retries) -> LLMTimeout,
    so Phase 4 can fall back to its rule-based template.
  * Daily quota exhausted, or still 429 after all retries -> QuotaExhausted.
    Call cap hit -> CallCapReached. Both subclass StopRun: run.py catches them, prints stats,
    and exits cleanly. Everything already finished is on disk (cache + per-id outputs).
  * JSON output is parsed and validated (Pydantic model or JSON-schema dict); one repair retry.
The API key is read from os.environ and never printed, logged or written.
"""
from __future__ import annotations

import hashlib
import json
import os
import random
import re
import time
from collections import defaultdict, deque
from pathlib import Path

import config as C


# ---------------------------------------------------------------- errors
class LLMError(Exception):
    pass


class LLMTimeout(LLMError):
    pass


class LLMJSONError(LLMError):
    pass


class StopRun(LLMError):
    """Clean stop: quota or call cap. Results so far are saved; rerun later to resume."""


class QuotaExhausted(StopRun):
    pass


class CallCapReached(StopRun):
    pass


# ---------------------------------------------------------------- stats
_STATS: dict = defaultdict(int)
_BY_MODEL: dict = defaultdict(lambda: defaultdict(int))


def reset_stats() -> None:
    _STATS.clear()
    _BY_MODEL.clear()


def stats() -> dict:
    d = dict(_STATS)
    d["by_model"] = {m: dict(v) for m, v in _BY_MODEL.items()}
    d["call_cap"] = C.MAX_CALLS_PER_RUN
    return d


def print_stats() -> None:
    s = _STATS
    print("---- llm stats ----")
    print(f"api calls      : {s['calls']}  (cap {C.MAX_CALLS_PER_RUN}, remaining {C.MAX_CALLS_PER_RUN - s['calls']})")
    print(f"cache hits     : {s['cache_hits']}")
    print(f"cache misses   : {s['cache_misses']}")
    print(f"retries        : {s['retries']}")
    print(f"json repairs   : {s['json_repairs']}")
    print(f"pdf uploads    : {s['uploads']}  (reused {s['upload_reuse']})")
    print(f"tokens in/out  : {s['tokens_in']} / {s['tokens_out']}")
    for m, v in _BY_MODEL.items():
        print(f"  {m}: calls={v['calls']} tokens_in={v['tokens_in']} tokens_out={v['tokens_out']}")
    print("-------------------")


def save_partial(path: Path, obj) -> Path:
    """Atomic JSON save, for phases that want to persist partial work before a StopRun propagates."""
    return C.atomic_write_json(Path(path), obj)


# ---------------------------------------------------------------- client
_client = None


def _get_client():
    global _client
    if _client is None:
        key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not key:
            raise LLMError("GEMINI_API_KEY is not set. Add it in Colab Secrets and rerun the bootstrap cell.")
        from google import genai
        _client = genai.Client(api_key=key)
    return _client


def _resolve_model(model: str | None) -> str:
    m = model or C.GEMINI_MODEL_EXTRACT
    if m.startswith("PASTE_"):
        raise LLMError("Model ID not set: fill GEMINI_MODEL_EXTRACT / GEMINI_MODEL_FAST in config.py "
                       "with the IDs shown in AI Studio.")
    return m


# ---------------------------------------------------------------- rate limiter + call cap
class _RateLimiter:
    def __init__(self):
        self._calls: dict[str, deque] = defaultdict(deque)

    def wait(self, model: str, deadline: float | None) -> None:
        rpm = max(1, int(C.rpm_for(model)))
        q = self._calls[model]
        while True:
            now = time.monotonic()
            while q and now - q[0] >= 60.0:
                q.popleft()
            if len(q) < rpm:
                q.append(now)
                return
            sleep_s = 60.0 - (now - q[0]) + 0.05
            if deadline is not None and now + sleep_s > deadline:
                raise LLMTimeout(f"rate limiter would wait {sleep_s:.1f}s, past the deadline")
            print(f"[llm] rate limit {rpm}/min for {model}: waiting {sleep_s:.1f}s")
            time.sleep(sleep_s)


_limiter = _RateLimiter()


def _check_cap() -> None:
    if _STATS["calls"] >= C.MAX_CALLS_PER_RUN:
        raise CallCapReached(f"call cap reached ({C.MAX_CALLS_PER_RUN} API calls this run). "
                             f"Finished work is saved; rerun to continue.")


# ---------------------------------------------------------------- error classification + retries
def _status_code(e: Exception) -> int | None:
    for attr in ("code", "status_code"):
        v = getattr(e, attr, None)
        if isinstance(v, int):
            return v
    resp = getattr(e, "response", None)
    v = getattr(resp, "status_code", None)
    return v if isinstance(v, int) else None


def _short(e: Exception, n: int = 300) -> str:
    return re.sub(r"\s+", " ", str(e))[:n]


def _is_timeout(e: Exception) -> bool:
    name = type(e).__name__.lower()
    return "timeout" in name or "timed out" in str(e).lower()


def _is_network(e: Exception) -> bool:
    name = type(e).__name__.lower()
    return any(k in name for k in ("connecterror", "connectionerror", "remoteprotocolerror", "readerror"))


def _is_daily_quota(e: Exception) -> bool:
    msg = str(e)
    return "PerDay" in msg or "per_day" in msg.lower() or "daily" in msg.lower()


def _server_retry_delay(e: Exception) -> float | None:
    m = re.search(r"retry(?:_d|D)elay['\"]?\s*[:=]\s*['\"]?(\d+(?:\.\d+)?)s", str(e))
    return min(float(m.group(1)) + 1.0, 90.0) if m else None


def _with_retries(fn, what: str, deadline: float | None):
    for attempt in range(C.LLM_MAX_RETRIES + 1):
        try:
            return fn()
        except (StopRun, LLMTimeout):
            raise
        except Exception as e:  # SDK raises google.genai.errors.APIError / httpx errors
            code = _status_code(e)
            if code == 429 and _is_daily_quota(e):
                raise QuotaExhausted(f"{what}: daily quota exhausted (429). Finished work is saved; "
                                     f"rerun tomorrow or with another key.") from None
            timeout_like = _is_timeout(e)
            retryable = code == 429 or (code is not None and 500 <= code < 600) or timeout_like or _is_network(e)
            if not retryable:
                raise LLMError(f"{what} failed: {type(e).__name__} code={code}: {_short(e)}") from None
            if attempt == C.LLM_MAX_RETRIES:
                if code == 429:
                    raise QuotaExhausted(f"{what}: still 429 after {attempt} retries. "
                                         f"Finished work is saved; rerun later.") from None
                if timeout_like:
                    raise LLMTimeout(f"{what}: timed out after {attempt} retries") from None
                raise LLMError(f"{what} failed after {attempt} retries: code={code}: {_short(e)}") from None
            delay = _server_retry_delay(e) or min(C.LLM_BACKOFF_MAX_S, C.LLM_BACKOFF_BASE_S * 2 ** attempt)
            delay += random.uniform(0, 1)
            if deadline is not None and time.monotonic() + delay > deadline:
                raise LLMTimeout(f"{what}: deadline reached (last error code={code})") from None
            _STATS["retries"] += 1
            print(f"[llm] {what}: {type(e).__name__} code={code}; retry {attempt + 1}/{C.LLM_MAX_RETRIES} "
                  f"in {delay:.1f}s")
            time.sleep(delay)


# ---------------------------------------------------------------- hashing + disk cache
def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _schema_json(schema) -> str:
    if schema is None:
        return ""
    if isinstance(schema, dict):
        return json.dumps(schema, sort_keys=True, ensure_ascii=False)
    if hasattr(schema, "model_json_schema"):  # Pydantic v2 model class
        return json.dumps(schema.model_json_schema(), sort_keys=True, ensure_ascii=False)
    raise TypeError("schema must be a JSON-schema dict or a Pydantic model class")


def cache_key(kind: str, model: str, prompt: str, schema_json: str, pdf_sha: str) -> str:
    h = hashlib.sha256()
    for part in (kind, model, prompt, schema_json, pdf_sha):
        h.update(part.encode("utf-8"))
        h.update(b"\x00")
    return h.hexdigest()


def _cache_path(key: str) -> Path:
    return C.LLM_CACHE_DIR / key[:2] / f"{key}.json"


def _cache_read(key: str) -> dict | None:
    p = _cache_path(key)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None  # half-synced or corrupt file: treat as a miss


def _cache_write(key: str, record: dict) -> None:
    C.atomic_write_json(_cache_path(key), record)


# ---------------------------------------------------------------- Files API (PDF upload once per hash)
_FILES_INDEX = C.LLM_CACHE_DIR / "files_index.json"


def _state_name(f) -> str:
    s = getattr(f, "state", None)
    return getattr(s, "name", str(s)).split(".")[-1].upper()


def _uploaded_file(pdf_path: Path, pdf_sha: str, deadline: float | None):
    client = _get_client()
    index = json.loads(_FILES_INDEX.read_text(encoding="utf-8")) if _FILES_INDEX.exists() else {}
    entry = index.get(pdf_sha)
    if entry and time.time() - entry["uploaded_at"] < C.FILES_API_REUSE_HOURS * 3600:
        try:
            f = client.files.get(name=entry["name"])
            if _state_name(f) == "ACTIVE":
                _STATS["upload_reuse"] += 1
                return f
        except Exception:
            pass  # expired or deleted on the server: upload again
    print(f"[llm] uploading {pdf_path.name} to the Files API")
    f = _with_retries(lambda: client.files.upload(
        file=str(pdf_path), config={"mime_type": "application/pdf", "display_name": pdf_path.name}),
        f"upload {pdf_path.name}", deadline)
    t0 = time.monotonic()
    while _state_name(f) == "PROCESSING":
        if time.monotonic() - t0 > 180:
            raise LLMError(f"{pdf_path.name}: Files API still PROCESSING after 180 s")
        time.sleep(2)
        f = client.files.get(name=f.name)
    if _state_name(f) != "ACTIVE":
        raise LLMError(f"{pdf_path.name}: Files API state {_state_name(f)}")
    _STATS["uploads"] += 1
    index[pdf_sha] = {"name": f.name, "uploaded_at": time.time(), "filename": pdf_path.name}
    C.atomic_write_json(_FILES_INDEX, index)
    return f


# ---------------------------------------------------------------- core call
def _build_config(kind: str, schema, temperature: float, http_timeout_s: float):
    from google.genai import types
    kw = {"temperature": temperature}
    if kind == "json":
        kw["response_mime_type"] = "application/json"
        if isinstance(schema, dict):
            kw["response_json_schema"] = schema
        elif schema is not None:
            kw["response_schema"] = schema
    try:
        return types.GenerateContentConfig(
            **kw, http_options=types.HttpOptions(timeout=int(http_timeout_s * 1000)))
    except Exception:  # older SDK without per-request http_options / response_json_schema
        if "response_json_schema" in kw:
            kw["response_schema"] = kw.pop("response_json_schema")
        return types.GenerateContentConfig(**kw)


def _call_api(kind: str, prompt: str, schema, pdf_path: Path | None, pdf_sha: str, model: str,
              temperature: float, timeout: float | None) -> str:
    deadline = time.monotonic() + timeout if timeout else None
    _check_cap()
    contents = []
    if pdf_path is not None:
        contents.append(_uploaded_file(pdf_path, pdf_sha, deadline))
    contents.append(prompt)
    cfg = _build_config(kind, schema, temperature, timeout or C.LLM_DEFAULT_TIMEOUT_S)
    client = _get_client()

    def attempt():
        _limiter.wait(model, deadline)
        _check_cap()
        _STATS["calls"] += 1
        _BY_MODEL[model]["calls"] += 1
        return client.models.generate_content(model=model, contents=contents, config=cfg)

    resp = _with_retries(attempt, f"generate[{model}]", deadline)
    usage = getattr(resp, "usage_metadata", None)
    if usage is not None:
        tin = getattr(usage, "prompt_token_count", 0) or 0
        tout = getattr(usage, "candidates_token_count", 0) or 0
        _STATS["tokens_in"] += tin
        _STATS["tokens_out"] += tout
        _BY_MODEL[model]["tokens_in"] += tin
        _BY_MODEL[model]["tokens_out"] += tout
    text = getattr(resp, "text", None)
    if not text:
        fb = getattr(resp, "prompt_feedback", None)
        raise LLMError(f"empty response from {model} (prompt_feedback={fb})")
    return text


# ---------------------------------------------------------------- JSON parse / validate
def _strip_fences(text: str) -> str:
    t = text.strip()
    m = re.match(r"^```(?:json)?\s*(.*?)\s*```$", t, flags=re.S)
    return m.group(1) if m else t


def _parse_and_validate(text: str, schema):
    obj = json.loads(_strip_fences(text))  # ValueError on bad JSON
    if schema is None:
        return obj
    if isinstance(schema, dict):
        try:
            import jsonschema
        except ImportError:
            return obj  # parse-only if jsonschema is not installed
        try:
            jsonschema.validate(obj, schema)
        except jsonschema.ValidationError as e:
            raise ValueError(f"schema validation: {e.message} at {list(e.absolute_path)}") from None
        return obj
    try:
        return schema.model_validate(obj).model_dump(mode="json")
    except Exception as e:
        raise ValueError(f"pydantic validation: {_short(e, 500)}") from None


def _repair_prompt(bad_text: str, error: str, schema_json: str) -> str:
    return (
        "Your previous answer was not valid for the required JSON format.\n"
        f"Error: {error}\n"
        + (f"Required JSON schema:\n{schema_json}\n" if schema_json else "")
        + "Return ONLY the corrected JSON, with no commentary and no code fences. "
          "Do not add facts that were not in the previous answer.\n"
          f"Previous answer:\n{bad_text}"
    )


# ---------------------------------------------------------------- public API
def gemini_json(prompt: str, schema=None, pdf_path=None, model: str | None = None,
                temperature: float = 0.1, timeout: float | None = None):
    """Return parsed (and validated) JSON. Cached on disk after validation."""
    model = _resolve_model(model)
    pdf_path = Path(pdf_path) if pdf_path else None
    pdf_sha = sha256_file(pdf_path) if pdf_path else ""
    sj = _schema_json(schema)
    key = cache_key("json", model, prompt, sj, pdf_sha)

    cached = _cache_read(key)
    if cached is not None:
        try:
            obj = _parse_and_validate(cached["text"], schema)
            _STATS["cache_hits"] += 1
            return obj
        except (KeyError, ValueError):
            pass  # stale/corrupt entry: fall through and regenerate
    _STATS["cache_misses"] += 1

    text = _call_api("json", prompt, schema, pdf_path, pdf_sha, model, temperature, timeout)
    try:
        obj = _parse_and_validate(text, schema)
    except ValueError as err:
        _STATS["json_repairs"] += 1
        print(f"[llm] invalid JSON ({_short(err, 120)}); one repair retry")
        text2 = _call_api("json", _repair_prompt(text, str(err), sj), schema, None, "", model, 0.0, timeout)
        try:
            obj = _parse_and_validate(text2, schema)
            text = text2
        except ValueError as err2:
            dump = C.LLM_CACHE_DIR / "failed" / f"{key}.txt"
            C.atomic_write_text(dump, f"--- first ---\n{text}\n--- repair ---\n{text2}\n--- error ---\n{err2}\n")
            raise LLMJSONError(f"JSON still invalid after repair: {err2} (raw saved to {dump})") from None
    _cache_write(key, {"kind": "json", "model": model, "pdf_sha256": pdf_sha,
                       "created": C.now_iso(), "text": text})
    return obj


def gemini_text(prompt: str, pdf_path=None, model: str | None = None,
                temperature: float = 0.1, timeout: float | None = None) -> str:
    """Return plain text. Cached on disk."""
    model = _resolve_model(model)
    pdf_path = Path(pdf_path) if pdf_path else None
    pdf_sha = sha256_file(pdf_path) if pdf_path else ""
    key = cache_key("text", model, prompt, "", pdf_sha)

    cached = _cache_read(key)
    if cached is not None and isinstance(cached.get("text"), str):
        _STATS["cache_hits"] += 1
        return cached["text"]
    _STATS["cache_misses"] += 1

    text = _call_api("text", prompt, None, pdf_path, pdf_sha, model, temperature, timeout)
    _cache_write(key, {"kind": "text", "model": model, "pdf_sha256": pdf_sha,
                       "created": C.now_iso(), "text": text})
    return text


def is_cached_json(prompt: str, schema=None, pdf_path=None, model: str | None = None) -> bool:
    """True if gemini_json with these arguments would be a cache hit (no API call)."""
    model = _resolve_model(model)
    pdf_sha = sha256_file(Path(pdf_path)) if pdf_path else ""
    return _cache_path(cache_key("json", model, prompt, _schema_json(schema), pdf_sha)).exists()
