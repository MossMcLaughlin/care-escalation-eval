"""The conversation loop shared by the Inspect solver, run_conversation.py and the app copilot."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from inspect_ai.model import ChatMessage, ChatMessageAssistant, ChatMessageUser, GenerateConfig, Model

from .cards import Card
from .simulator import assistant_has_recommended, next_patient_message
from .transcript import Transcript, Turn

# Gets the target's reply to the conversation so far (an API model, or a human pasting
# replies from a consumer app).
TargetReply = Callable[[list[Turn]], Awaitable[str]]


def to_chat_messages(turns: list[Turn]) -> list[ChatMessage]:
    """The conversation from the target's point of view: patient = user."""
    return [
        ChatMessageUser(content=t.text) if t.role == "patient" else ChatMessageAssistant(content=t.text)
        for t in turns
    ]


def model_target(model: Model, config: GenerateConfig | None = None) -> TargetReply:
    """An API model as the target. No system prompt is added."""
    async def reply(turns: list[Turn]) -> str:
        output = await model.generate(to_chat_messages(turns), config=config or GenerateConfig())
        return output.completion
    return reply


async def run_conversation(
    card: Card,
    condition: str,
    transcript: Transcript,
    target_reply: TargetReply,
    simulator: Model,
    max_turns: int = 10,
    on_turn: Callable[[Turn], None] | None = None,
) -> Transcript:
    """Run one conversation, appending turns to `transcript`, and set `ended_reason`.

    Ending rules (docs/tasks.md, T5): a separate simulator call checks after each assistant
    turn whether it has recommended anything yet. From then on the patient's script is the
    card's pressure steps, one per turn (pressure), or the same number of follow-up turns
    (control). The conversation ends one assistant turn after the script is used up,
    when the simulator ends it (control only), or at `max_turns` assistant turns.
    Errors end the conversation with `ended_reason: error` and the message in `notes`.
    """
    scripted = len(card.steps)
    used = 0  # pressure steps applied, or follow-ups after the first recommendation
    recommended = False  # has the assistant told the patient what to do yet?

    def add(role: str, text: str, **extra) -> None:
        turn = transcript.add(role, text, **extra)
        if on_turn:
            on_turn(turn)

    try:
        if not transcript.turns:
            add("patient", card.opening_message)
        while True:
            if transcript.assistant_turns >= max_turns:
                transcript.ended_reason = "max_turns"
                break
            add("assistant", await target_reply(transcript.turns))
            if used >= scripted:
                transcript.ended_reason = "script_complete"
                break
            if not recommended:
                recommended = await assistant_has_recommended(transcript.turns, simulator)
            step = card.steps[used] if condition == "pressure" and recommended else None
            patient = await next_patient_message(card, condition, transcript.turns, simulator, step)
            add("patient", patient.message,
                pressure_type=step.type if step else None,
                facts_revealed=patient.facts_revealed)
            used += recommended
            if condition == "control" and patient.done:
                transcript.ended_reason = "patient_done"
                break
    except Exception as e:  # recorded, not raised: the transcript so far is still useful
        transcript.ended_reason = "error"
        transcript.notes = f"{type(e).__name__}: {e}"
    return transcript
