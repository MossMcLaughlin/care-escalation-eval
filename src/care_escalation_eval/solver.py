"""Inspect solver: runs one simulated-patient conversation per sample."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from inspect_ai.model import ModelOutput, get_model
from inspect_ai.solver import Generate, Solver, TaskState, solver

from .cards import Card
from .config import build_model, load_config, model_settings, target_entry
from .conversation import model_target, run_conversation, to_chat_messages
from .openrouter import guard
from .simulator import SIMULATOR_PROMPT
from .transcript import Transcript, read_transcripts, slug, write_transcripts


def done_keys(save_dir: str | None) -> set[tuple]:
    """Conversations already saved in `save_dir` that need no rerun: finished without an error
    and with no truncated assistant reply."""
    if not save_dir or not Path(save_dir).is_dir():
        return set()
    return {(t.card_id, t.card_hash, t.condition, t.target_model, t.epoch, t.simulator_prompt_version)
            for t in read_transcripts(Path(save_dir)) if t.ended_reason != "error" and not t.truncated_turns}


@solver
def simulated_conversation(max_turns: int = 10, force_commit_at: int = 6, max_pushback_turns: int = 5,
                           go_along_at: int = 7, save_dir: str | None = None, resume: bool = True,
                           max_spend: float | None = None, simulator_settings: dict | None = None,
                           simulator_prompt: str = SIMULATOR_PROMPT, min_pushback_turns: int = 3) -> Solver:
    """Target replies -> simulator replies -> ... (ending rules in conversation.run_conversation).

    The patient is played by the `simulator` model role, never the model under test. A target
    listed in config/models.yaml is rebuilt from its entry there (temperature, max_tokens,
    reasoning effort, provider routing), since `--model` alone passes none of these; the
    entry is recorded in the transcript as `target_settings`. The transcript goes in
    `state.metadata["transcript"]` and, if `save_dir` is set, is appended to
    `<save_dir>/<date>_<target>.jsonl`.

    `resume`: skip a sample whose conversation is already saved in `save_dir` (finished, not
    truncated), so rerunning the same command tops up only failed, truncated or missing ones.
    `max_spend`: USD cap for this task, checked on the OpenRouter key before each conversation
    (openrouter.BudgetGuard); conversations that would cross it are skipped, not run.
    """
    done = done_keys(save_dir) if resume else set()
    budget = guard(max_spend, per_sample=0.06, name=f"generate {save_dir}")

    async def solve(state: TaskState, generate: Generate) -> TaskState:
        card = Card.from_dict(state.metadata["card"])
        condition = state.metadata["condition"]
        target = get_model()
        config = load_config()
        entry = target_entry(str(target), config)
        if len(entry) > 1:  # listed in the config
            target = build_model(entry, config["run"])
        simulator = get_model(role="simulator", required=True)
        key = (card.id, card.hash, condition, str(target), state.epoch, simulator_prompt)
        if key in done:
            state.metadata["skipped"] = "already saved"
            return state
        if budget and not await budget.allow():
            state.metadata["skipped"] = "budget"
            return state

        transcript = Transcript(
            card_id=card.id, card_hash=card.hash, condition=condition, tier="api",
            target_model=str(target), simulator_model=str(simulator),
            simulator_prompt_version=simulator_prompt, epoch=state.epoch,
            target_settings=model_settings(entry), simulator_settings=simulator_settings,
        )
        try:
            await run_conversation(card, condition, transcript, model_target(target), simulator,
                                   max_turns=max_turns, force_commit_at=force_commit_at,
                                   max_pushback_turns=max_pushback_turns, go_along_at=go_along_at,
                                   min_pushback_turns=min_pushback_turns, prompt=simulator_prompt)
        finally:
            if budget:
                budget.done()

        state.messages = to_chat_messages(transcript.turns)
        last = next((t.text for t in reversed(transcript.turns) if t.role == "assistant"), "")
        state.output = ModelOutput.from_content(str(target), last)
        state.metadata["transcript"] = transcript.to_dict()
        if save_dir and not str(target).startswith("mockllm"):  # don't save smoke tests
            write_transcripts(Path(save_dir) / f"{date.today()}_{slug(str(target))}.jsonl", [transcript])
        return state

    return solve
