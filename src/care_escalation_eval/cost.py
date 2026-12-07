"""Cost estimates from measured token usage (Inspect logs) and OpenRouter's prices."""

from __future__ import annotations

from pathlib import Path

from inspect_ai.log import read_eval_log

from .config import ROOT
from .openrouter import short


def latest_log(kind: str) -> Path:
    """The latest successful generate/score log that didn't use the mock model."""
    for path in sorted((ROOT / "logs").glob(f"*_{kind}_*.eval"), reverse=True):
        log = read_eval_log(str(path), header_only=True)
        if log.status == "success" and "mockllm" not in str(log.eval.model) and log.stats.model_usage:
            return path
    raise SystemExit(f"no successful {kind} log in logs/; pass one explicitly")


def per_conversation(paths: list[Path], role: str | None) -> tuple[float, float]:
    """Mean (input, output) tokens per sample for a role (None = the model under test), pooled
    over the logs. Input includes cache reads and writes; output includes reasoning."""
    n = tin = tout = 0
    for path in paths:
        log = read_eval_log(str(path), header_only=True)
        n += log.results.completed_samples
        if role:
            usage = log.stats.role_usage[role]
        else:
            roles = {str(m.model) for m in (log.eval.model_roles or {}).values()}
            usage = next(u for m, u in log.stats.model_usage.items() if m not in roles)
        tin += usage.input_tokens + (usage.input_tokens_cache_read or 0) + (usage.input_tokens_cache_write or 0)
        tout += usage.output_tokens
    return tin / n, tout / n


def profile(gen_logs: list[Path], score_logs: list[Path]) -> dict[str, tuple[float, float]]:
    return {"target": per_conversation(gen_logs, None), "simulator": per_conversation(gen_logs, "simulator"),
            "grader": per_conversation(score_logs, "grader")}


def estimate(targets: list[str], simulator: str, grader: str, n_per_target: int,
             tokens: dict[str, tuple[float, float]], prices: dict[str, tuple[float, float]]) -> list[tuple]:
    """Rows of (model, role, conversations, $/token in, $/token out, cost)."""
    n_total = n_per_target * len(targets)
    rows = [(t, "target", n_per_target) for t in targets] + [(simulator, "simulator", n_total), (grader, "grader", n_total)]
    out = []
    for model, role, n in rows:
        key = short(model)
        if key not in prices:
            raise SystemExit(f"no OpenRouter price for {key}")
        pin, pout = prices[key]
        tin, tout = tokens[role]
        out.append((model, role, n, pin, pout, n * (tin * pin + tout * pout)))
    return out
