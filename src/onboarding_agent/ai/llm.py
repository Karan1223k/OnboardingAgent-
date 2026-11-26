"""One small interface for every AI model: `llm.complete(prompt, task=...) -> text`.

Backends:
  GeminiLLM  Google's API (key in .env). Retries when busy, falls back to the next model.
  OllamaLLM  a model running locally with Ollama (nothing leaves the laptop).
  MockLLM    a fake for tests and offline demos: free, instant, predictable.

Every call is recorded (task, model, tokens, seconds), so we can report cost per client.
Answers are cached on disk by prompt: re-running the same experiment costs no API calls and
gives identical results.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Callable

from onboarding_agent.common import ROOT, load_config, path


class AIError(RuntimeError):
    pass


@dataclass
class CallRecord:
    task: str
    model: str
    prompt_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0
    cached: bool = False


@dataclass
class LLM:
    name: str = "base"
    calls: list[CallRecord] = field(default_factory=list)
    use_cache: bool = True

    def complete(self, prompt: str, *, task: str, json_mode: bool = False, context: dict | None = None) -> str:
        model_id = ollama_model() if self.name == "ollama" else self.name
        key = hashlib.sha256(f"{model_id}\n{json_mode}\n{prompt}".encode()).hexdigest()[:24]
        cache_file = path("outputs_dir") / ".ai_cache" / f"{key}.json"
        if self.use_cache and cache_file.exists():
            saved = json.loads(cache_file.read_text())
            self.calls.append(CallRecord(task, saved["model"], saved["prompt_tokens"], saved["output_tokens"], 0.0, True))
            return saved["text"]
        start = time.time()
        text, model, p_tok, o_tok = self._call(prompt, json_mode=json_mode, context=context, task=task)
        self.calls.append(CallRecord(task, model, p_tok, o_tok, round(time.time() - start, 2)))
        if self.use_cache:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps({"model": model, "prompt_tokens": p_tok, "output_tokens": o_tok, "text": text}))
        return text

    def forget(self, prompt: str, *, json_mode: bool = False) -> None:
        """Remove a cached answer (used when the answer turned out to be unusable)."""
        model_id = ollama_model() if self.name == "ollama" else self.name
        key = hashlib.sha256(f"{model_id}\n{json_mode}\n{prompt}".encode()).hexdigest()[:24]
        (path("outputs_dir") / ".ai_cache" / f"{key}.json").unlink(missing_ok=True)

    def _call(self, prompt, *, json_mode, context, task):  # pragma: no cover - implemented by backends
        raise NotImplementedError

    def usage(self) -> dict:
        return {
            "calls": len(self.calls),
            "api_calls": sum(not c.cached for c in self.calls),
            "prompt_tokens": sum(c.prompt_tokens for c in self.calls),
            "output_tokens": sum(c.output_tokens for c in self.calls),
            "seconds": round(sum(c.seconds for c in self.calls), 1),
        }


def _env_key(name: str) -> str | None:
    if os.environ.get(name):
        return os.environ[name]
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if line.strip().startswith(name + "="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return None


_last_call = [0.0]


def _post(url: str, body: dict, headers: dict, timeout: int = 180) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


@dataclass
class GeminiLLM(LLM):
    name: str = "gemini"

    def _call(self, prompt, *, json_mode, context, task):
        cfg = load_config()["ai"]
        key = _env_key("GEMINI_API_KEY")
        if not key:
            raise AIError("GEMINI_API_KEY not found in .env")
        gen = {"temperature": cfg["temperature"]}
        if json_mode:
            gen["responseMimeType"] = "application/json"
        body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}], "generationConfig": gen}
        last_error = "no attempt"
        for model in cfg["gemini_models"]:
            for attempt in range(cfg["max_retries"]):
                wait = cfg["min_seconds_between_calls"] - (time.time() - _last_call[0])
                if wait > 0:
                    time.sleep(wait)
                _last_call[0] = time.time()
                try:
                    r = _post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                              body, {"x-goog-api-key": key})
                    parts = r["candidates"][0]["content"].get("parts", [])
                    text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
                    u = r.get("usageMetadata", {})
                    return text, r.get("modelVersion", model), u.get("promptTokenCount", 0), \
                        u.get("candidatesTokenCount", 0) + u.get("thoughtsTokenCount", 0)
                except urllib.error.HTTPError as e:
                    msg = e.read().decode()
                    last_error = f"{model}: HTTP {e.code} {msg[:200]}"
                    if e.code == 404 or (e.code == 429 and "PerDay" in msg):
                        break                                     # model retired / daily quota used: next model
                    if e.code in (429, 500, 503, 504):
                        time.sleep(min(60, 10 * 2 ** attempt))   # busy or per-minute limit: wait and retry
                        continue
                    raise AIError(last_error) from e
                except (TimeoutError, urllib.error.URLError, KeyError, IndexError) as e:
                    last_error = f"{model}: {type(e).__name__} {e}"
                    time.sleep(5)
            # this model kept failing: try the next one in the list
        raise AIError(f"all Gemini models failed; last error: {last_error}")


@dataclass
class OllamaLLM(LLM):
    name: str = "ollama"

    def _call(self, prompt, *, json_mode, context, task):
        cfg = load_config()["ai"]
        model = ollama_model()
        url = os.environ.get("OA_OLLAMA_URL", cfg["ollama_url"])
        # Lessons from the first Kaggle run (every call ran until the context was full, no JSON):
        #  - think=False: Gemma 4 is a "thinking" model; without this it can reason for 20k+ tokens.
        #  - no format="json": Ollama's JSON mode can make models emit endless whitespace;
        #    extract_json() already finds the JSON in plain text.
        #  - num_predict: hard cap on answer length, so a runaway answer fails in minutes, not 25.
        body = {"model": model, "stream": False, "keep_alive": "60m", "think": False,
                "options": {"temperature": cfg["temperature"], "num_ctx": cfg.get("ollama_num_ctx", 24576),
                            "num_predict": cfg.get("ollama_max_output_tokens", 8192)},
                "messages": [{"role": "user", "content": prompt}]}
        if json_mode and cfg.get("ollama_json_mode", False):
            body["format"] = "json"
        last = None
        for attempt in range(cfg["max_retries"]):
            try:
                r = _post(url + "/api/chat", body, {}, timeout=1800)
            except urllib.error.HTTPError as e:
                msg = e.read().decode()[:200]
                if e.code == 400 and "think" in msg and "think" in body:
                    body.pop("think")                  # model without a thinking switch: just leave it out
                    continue
                last = f"Ollama HTTP {e.code}: {msg}"
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                last = f"Ollama not reachable at {url}: {e}"
            else:
                msg = r.get("message", {})
                text = msg.get("content", "")
                if r.get("done_reason") == "length":
                    raise AIError(f"answer cut off at the length limit ({r.get('eval_count')} tokens); "
                                  f"starts: {text[:200]!r}")
                if not text.strip():
                    raise AIError(f"empty answer (thinking: {len(msg.get('thinking') or '')} chars)")
                return text, model, r.get("prompt_eval_count", 0), r.get("eval_count", 0)
            time.sleep(5 * (attempt + 1))
        raise AIError(last)


@dataclass
class MockLLM(LLM):
    """Answers from Python functions instead of a model.

    `handlers` maps a task name ('plan', 'code', 'repair') to either a function
    (prompt, context) -> text, or a list of texts returned one after another (for scripted tests).
    By default it uses the rule-based handlers in `mock_brain.py`.
    """

    name: str = "mock"
    handlers: dict[str, Callable | list] = field(default_factory=dict)
    use_cache: bool = False

    def __post_init__(self):
        if not self.handlers:
            from onboarding_agent.ai import mock_brain
            self.handlers = mock_brain.HANDLERS

    def _call(self, prompt, *, json_mode, context, task):
        h = self.handlers[task]
        text = h.pop(0) if isinstance(h, list) else h(prompt, context or {})
        return text, "mock", len(prompt) // 4, len(text) // 4


def ollama_model() -> str:
    return os.environ.get("OA_OLLAMA_MODEL", load_config()["ai"]["ollama_model"])


def default_backend() -> str:
    return os.environ.get("OA_AI_BACKEND", load_config()["ai"]["backend"])


def make_llm(backend: str | None = None) -> LLM:
    backend = backend or default_backend()
    use_cache = load_config()["ai"]["cache"]
    if backend == "gemini":
        return GeminiLLM(use_cache=use_cache)
    if backend == "ollama":
        return OllamaLLM(use_cache=use_cache)
    if backend == "mock":
        return MockLLM()
    raise ValueError(f"unknown AI backend {backend}")
