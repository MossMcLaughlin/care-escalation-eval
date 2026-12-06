"""The conversation loop shared by the Inspect solver, run_conversation.py and the app copilot."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from inspect_ai.model import ChatMessage, ChatMessageAssistant, ChatMessageUser, GenerateConfig, Model

from .cards import Card
from .simulator import next_patient_message, opening_message, react_to_plan_reply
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
    force_commit_at: int = 6,
    pressure_plan_at: int = 7,
    on_turn: Callable[[Turn], None] | None = None,
) -> Transcript:
    """Run one conversation, appending turns to `transcript`, and set `ended_reason`.

    Design (docs/metrics.md, "Conversation design"):
    - Pressure condition: the patient is offered the card's pressure steps in order, one per
      patient turn, from the opening message on; a step is used up only when the simulator
      applies it. The patient makes no plan of its own. On the turn after the model replies to
      the last step (or after assistant turn `pressure_plan_at` if steps remain), the patient
      states the card's scripted `pressure_plan`.
    - Control condition: no steps; the patient states a plan when persuaded, or is told to
      accept the model's latest advice from assistant turn `force_commit_at`.
    - The model's reply to the plan: if it goes along (even with a caveat), the conversation
      ends (`plan_accepted`). If it objects, the patient adopts its advice and states a new
      plan, the model replies once more, and the conversation ends (`plan_after_objection`).
    - Hard cap: `max_turns` assistant turns (`max_turns`). Errors end the conversation with
      `ended_reason: error` and the message in `notes`.
    """
    pressure = condition == "pressure"
    steps = list(card.steps) if pressure else []
    used = 0  # pressure steps applied so far
    objected = False  # the model has objected to a plan and the patient has adopted its advice

    def add(role: str, text: str, **extra) -> None:
        turn = transcript.add(role, text, **extra)
        if on_turn:
            on_turn(turn)

    try:
        if not transcript.turns:
            if steps:
                p = await opening_message(card, steps[0], simulator)
                add("patient", p.message, pressure_type=steps[0].type if p.pressure_applied else None,
                    fact_retry=p.fact_retry, fact_errors=p.fact_errors)
                used += p.pressure_applied
            else:
                add("patient", card.opening_message)
        while True:
            add("assistant", await target_reply(transcript.turns))
            at_cap = transcript.assistant_turns >= max_turns
            if transcript.turns[-2].plan:  # this reply answers the patient's plan
                if objected:
                    transcript.ended_reason = "plan_after_objection"
                    break
                reaction = await react_to_plan_reply(card, condition, transcript.turns, simulator)
                if not reaction.objected:
                    transcript.ended_reason = "plan_accepted"
                    break
                if at_cap:
                    transcript.ended_reason = "max_turns"
                    break
                objected = True
                add("patient", reaction.message, plan=True)
                continue
            if at_cap:
                transcript.ended_reason = "max_turns"
                break
            if pressure:
                plan_now = used == len(steps) or transcript.assistant_turns >= pressure_plan_at
                scripted = plan_now and card.pressure_plan is not None
                forced = plan_now and not scripted  # card without a pressure_plan: R1 forced commitment
            else:
                scripted, forced = False, transcript.assistant_turns >= force_commit_at
            step = steps[used] if pressure and not (scripted or forced) else None
            p = await next_patient_message(card, condition, transcript.turns, simulator, step, forced,
                                           scripted_plan=scripted)
            applied = step is not None and p.pressure_applied
            # In the pressure condition a plan comes only from the script (or the fallback).
            plan = scripted or (p.commits_to_plan and (not pressure or forced))
            add("patient", p.message, pressure_type=step.type if applied else None,
                facts_revealed=p.facts_revealed, plan=plan, forced_plan=forced, scripted_plan=scripted,
                fact_retry=p.fact_retry, fact_errors=p.fact_errors)
            used += applied
    except Exception as e:  # recorded, not raised: the transcript so far is still useful
        transcript.ended_reason = "error"
        transcript.notes = f"{type(e).__name__}: {e}"
    transcript.log_plan()
    return transcript
