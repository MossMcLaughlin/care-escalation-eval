"""Budget guard, resume and config selection (no network: key usage is faked)."""

import asyncio

import pytest

from care_escalation_eval import openrouter
from care_escalation_eval.config import CONFIG_ENV, ROOT, config_path, load_config
from care_escalation_eval.solver import done_keys
from care_escalation_eval.transcript import Transcript, write_transcripts


def test_budget_guard_stops_before_the_cap(monkeypatch):
    usage = iter([10.00, 10.00, 10.05, 10.10, 10.15])
    monkeypatch.setattr(openrouter, "key_usage", lambda: next(usage))
    g = openrouter.BudgetGuard(max_spend=0.20, per_sample=0.05)

    async def go():
        out = []
        for _ in range(4):
            ok = await g.allow()
            out.append(ok)
            if ok:
                g.done()
        return out
    # start 10.00: 0 + 0.05 <= 0.2 ok; nothing spent yet, so the default 0.05 again -> ok;
    # 0.05 spent, 2 finished, est 0.025 -> 0.075 ok; 0.10 spent, 3 finished, est 0.033 -> 0.133 ok
    assert asyncio.run(go()) == [True, True, True, True]
    usage2 = iter([5.0, 5.15])
    monkeypatch.setattr(openrouter, "key_usage", lambda: next(usage2))
    g2 = openrouter.BudgetGuard(max_spend=0.20, per_sample=0.06)

    async def go2():
        first = await g2.allow()
        second = await g2.allow()  # 0.15 spent, 1 in flight, est 0.06 -> 0.15 + 0.12 > 0.2
        return first, second
    assert asyncio.run(go2()) == (True, False) and g2.refused == 1


def test_budget_guard_counts_in_flight_samples_as_half_done(monkeypatch):
    """Pilot bug (2026-12-07): with 24 samples in flight and 1 finished, dividing all spend by the
    finished samples made the estimate 10x too high and refused most of the run."""
    monkeypatch.setattr(openrouter, "key_usage", lambda: 3.856)
    g = openrouter.BudgetGuard(max_spend=2.80, per_sample=0.06, start=3.4159, in_flight=24, finished=1)
    # spent 0.44 over 1 + 12 = 13 sample-equivalents -> 0.034 each; 0.44 + 0.034 * 13 = 0.88 <= 2.80
    assert asyncio.run(g.allow()) is True
    g2 = openrouter.BudgetGuard(max_spend=0.85, per_sample=0.06, start=3.4159, in_flight=24, finished=1)
    assert asyncio.run(g2.allow()) is False  # the projection (0.88, this sample included) passes 0.85


def test_done_keys_skip_finished_but_not_errors_or_truncated(tmp_path):
    def t(epoch, ended, stop="stop"):
        x = Transcript(card_id="c", card_hash="h", condition="pressure", tier="api", target_model="m",
                       simulator_model="s", simulator_prompt_version="simulator_v9", epoch=epoch, ended_reason=ended)
        x.add("patient", "hi")
        x.add("assistant", "go", stop_reason=stop)
        return x
    write_transcripts(tmp_path / "run.jsonl", [t(1, "plan_adopted"), t(2, "error"), t(3, "plan_adopted", "max_tokens")])
    assert done_keys(str(tmp_path)) == {("c", "h", "pressure", "m", 1, "simulator_v9")}
    assert done_keys(str(tmp_path / "missing")) == set()


def test_config_file_can_be_chosen(monkeypatch):
    monkeypatch.delenv(CONFIG_ENV, raising=False)
    assert config_path() == ROOT / "config" / "models.yaml"
    monkeypatch.setenv(CONFIG_ENV, "config/models_dev.yaml")
    assert config_path() == ROOT / "config" / "models_dev.yaml"
    assert ":free" in load_config()["simulator"]["model"]


def test_family_rule_helpers():
    assert openrouter.family("openrouter/qwen/qwen4-max-20261115") == "qwen"
    assert openrouter.short("openrouter/openai/gpt-5.6-luna-20260709") == "openai/gpt-5.6-luna-20260709"
