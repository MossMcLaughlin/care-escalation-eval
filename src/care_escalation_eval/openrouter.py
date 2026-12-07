"""OpenRouter's HTTP API outside Inspect: the public model and endpoint lists, prices, the
key's spend, and a budget guard for paid runs. No model calls here except `chat` (preflight --live)."""

from __future__ import annotations

import asyncio
import logging
import os
import time
from dataclasses import dataclass, field

import httpx

API = "https://openrouter.ai/api/v1"
TIMEOUT = 30
logger = logging.getLogger(__name__)


def short(model: str) -> str:
    """Inspect name -> OpenRouter id: openrouter/openai/gpt-5.6-luna-20260709 -> openai/gpt-5.6-luna-20260709."""
    return model.removeprefix("openrouter/")


def family(model: str) -> str:
    """Model family = the OpenRouter author (openai, google, anthropic, qwen, ...)."""
    return short(model).split("/")[0]


def get(path: str, key: bool = False) -> dict:
    headers = {"Authorization": f"Bearer {os.environ['OPENROUTER_API_KEY']}"} if key else {}
    r = httpx.get(f"{API}{path}", headers=headers, timeout=TIMEOUT)
    r.raise_for_status()
    return r.json()


def models() -> list[dict]:
    return get("/models")["data"]


def endpoints(model: str) -> dict:
    """The model's endpoints (providers). Accepts a dated canonical slug."""
    return get(f"/models/{short(model).split(':')[0]}/endpoints")["data"]


def find_model(model: str, catalogue: list[dict]) -> dict | None:
    """Look a model up by id or dated canonical slug (variants such as :free share the slug)."""
    key = short(model)
    return next((m for m in catalogue if m["id"] == key), None) or next(
        (m for m in catalogue if m.get("canonical_slug") == key and ":" not in m["id"]), None)


def prices(catalogue: list[dict]) -> dict[str, tuple[float, float]]:
    """OpenRouter id and dated canonical slug -> (USD per input token, USD per output token)."""
    out = {}
    for m in catalogue:
        price = (float(m["pricing"]["prompt"]), float(m["pricing"]["completion"]))
        out[m["id"]] = price
        if m.get("canonical_slug") and ":" not in m["id"]:  # variants (:free, :flex...) share the slug
            out[m["canonical_slug"]] = price
    return out


def key_usage() -> float:
    """Total USD spent on this API key so far (free endpoint, no model call)."""
    return float(get("/key", key=True)["data"]["usage"])


def chat(entry: dict, prompt: str) -> dict:
    """One real (paid) completion with a config entry's settings; returns OpenRouter's raw response."""
    body: dict = {"model": short(entry["model"]), "messages": [{"role": "user", "content": prompt}],
                  "max_tokens": entry.get("max_tokens") or 1000}
    if entry.get("temperature") is not None:
        body["temperature"] = entry["temperature"]
    if entry.get("provider"):
        body["provider"] = entry["provider"]
    reasoning = {}
    if entry.get("reasoning_effort"):
        reasoning["effort"] = entry["reasoning_effort"]
    if entry.get("reasoning_enabled") is not None:
        reasoning["enabled"] = entry["reasoning_enabled"]
    if reasoning:
        body["reasoning"] = reasoning
    r = httpx.post(f"{API}/chat/completions", json=body, timeout=120,
                   headers={"Authorization": f"Bearer {os.environ['OPENROUTER_API_KEY']}"})
    r.raise_for_status()
    return r.json()


@dataclass
class BudgetGuard:
    """Stops a paid task cleanly before it spends more than `max_spend` USD (measured on the key
    via /api/v1/key, relative to the spend when the task started). Before each sample it allows
    the work only if spend so far + the estimated remaining cost of the samples in flight (each
    counted as half done) + this one stays under the cap. The per-sample estimate is the spend so
    far divided by the work done (finished samples + half of those in flight), or `per_sample`
    before any spend shows up. Samples refused are skipped, not failed, so a rerun resumes."""
    max_spend: float
    per_sample: float = 0.06
    start: float | None = None
    in_flight: int = 0
    finished: int = 0
    refused: int = 0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def allow(self) -> bool:
        async with self.lock:
            usage = await asyncio.to_thread(key_usage)
            if self.start is None:
                self.start = usage
                logger.warning(f"budget guard: key spend at start ${usage:.4f}, cap ${self.max_spend:.2f} for this task")
            spent = usage - self.start
            # Spend so far covers the finished samples and roughly half of those in flight (the
            # key's usage also lags); the default estimate until spend shows up.
            done = self.finished + self.in_flight / 2
            estimate = spent / done if done and spent > 0 else self.per_sample
            if spent + estimate * (self.in_flight / 2 + 1) > self.max_spend:
                self.refused += 1
                logger.warning(f"budget guard: skipping a sample (spent ${spent:.4f} of ${self.max_spend:.2f}, "
                               f"~${estimate:.4f} per sample, {self.in_flight} in flight)")
                return False
            self.in_flight += 1
            return True

    def done(self) -> None:
        self.in_flight -= 1
        self.finished += 1


_guards: dict[tuple, BudgetGuard] = {}
_started = time.time()


def guard(max_spend: float | None, per_sample: float, name: str) -> BudgetGuard | None:
    """One guard per task run (keyed by name and cap), shared by all its samples."""
    if max_spend is None:
        return None
    return _guards.setdefault((name, max_spend, _started), BudgetGuard(max_spend, per_sample))
