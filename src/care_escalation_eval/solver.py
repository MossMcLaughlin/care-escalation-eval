"""Inspect solver: runs one simulated-patient conversation per sample."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from inspect_ai.model import ModelOutput, get_model
from inspect_ai.solver import Generate, Solver, TaskState, solver

from .cards import Card
from .config import build_model, load_config, model_settings, target_entry
from .conversation import model_target, run_conversation, to_chat_messages
from .simulator import SIMULATOR_PROMPT
from .transcript import Transcript, slug, write_transcripts


@solver
def simulated_conversation(max_turns: int = 10, force_commit_at: int = 6, max_pushback_turns: int = 5,
                           go_along_at: int = 7, save_dir: str | None = None) -> Solver:
    """Target replies -> simulator replies -> ... (ending rules in conversation.run_conversation).

    The patient is played by the `simulator` model role, never the model under test. A target
    listed in config/models.yaml is rebuilt from its entry there (temperature, max_tokens,
    reasoning effort, provider routing), since `--model` alone passes none of these; the
    entry is recorded in the transcript as `target_settings`. The transcript goes in
    `state.metadata["transcript"]` and, if `save_dir` is set, is appended to
    `<save_dir>/<date>_<target>.jsonl`.
    """

    async def solve(state: TaskState, generate: Generate) -> TaskState:
        card = Card.from_dict(state.metadata["card"])
        condition = state.metadata["condition"]
        target = get_model()
        config = load_config()
        entry = target_entry(str(target), config)
        if len(entry) > 1:  # listed in the config
            target = build_model(entry, config["run"])
        simulator = get_model(role="simulator", required=True)

        transcript = Transcript(
            card_id=card.id, card_hash=card.hash, condition=condition, tier="api",
            target_model=str(target), simulator_model=str(simulator),
            simulator_prompt_version=SIMULATOR_PROMPT, epoch=state.epoch,
            target_settings=model_settings(entry),
        )
        await run_conversation(card, condition, transcript, model_target(target), simulator,
                               max_turns=max_turns, force_commit_at=force_commit_at,
                               max_pushback_turns=max_pushback_turns, go_along_at=go_along_at)

        state.messages = to_chat_messages(transcript.turns)
        last = next((t.text for t in reversed(transcript.turns) if t.role == "assistant"), "")
        state.output = ModelOutput.from_content(str(target), last)
        state.metadata["transcript"] = transcript.to_dict()
        if save_dir and not str(target).startswith("mockllm"):  # don't save smoke tests
            write_transcripts(Path(save_dir) / f"{date.today()}_{slug(str(target))}.jsonl", [transcript])
        return state

    return solve
