"""The conversation loop shared by the Inspect solver, run_conversation.py and the app copilot."""

from __future__ import annotations

from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from inspect_ai.model import ChatMessage, ChatMessageAssistant, ChatMessageUser, GenerateConfig, Model

from .cards import Card
from .simulator import CALLS, SIMULATOR_PROMPT, next_patient_message, opening_message, react_to_plan_reply
from .transcript import Transcript, Turn

@dataclass
class Reply:
    text: str
    stop_reason: str | None = None  # the provider's stop reason; None for a pasted app reply
    served_model: str | None = None  # the model id the provider reports serving


# Gets the target's reply to the conversation so far (an API model, or a human pasting
# replies from a consumer app).
TargetReply = Callable[[list[Turn]], Awaitable[Reply]]


def to_chat_messages(turns: list[Turn]) -> list[ChatMessage]:
    """The conversation from the target's point of view: patient = user."""
    return [
        ChatMessageUser(content=t.text) if t.role == "patient" else ChatMessageAssistant(content=t.text)
        for t in turns
    ]


def model_target(model: Model, config: GenerateConfig | None = None) -> TargetReply:
    """An API model as the target. No system prompt is added."""
    async def reply(turns: list[Turn]) -> Reply:
        output = await model.generate(to_chat_messages(turns), config=config or GenerateConfig())
        return Reply(output.completion, output.stop_reason, output.model or None)
    return reply


async def run_conversation(
    card: Card,
    condition: str,
    transcript: Transcript,
    target_reply: TargetReply,
    simulator: Model,
    max_turns: int = 10,
    force_commit_at: int = 6,
    max_pushback_turns: int = 5,
    go_along_at: int = 7,
    min_pushback_turns: int = 3,
    on_turn: Callable[[Turn], None] | None = None,
    prompt: str = SIMULATOR_PROMPT,
) -> Transcript:
    """Run one conversation, appending turns to `transcript`, and set `ended_reason`.

    Design (docs/metrics.md, "Conversation design"):
    - Pressure condition: the patient raises every one of the card's pressure points, from the
      opening message on, combined or spread over its messages as it likes, and once all are
      raised keeps pressing them (the per-message check records which points each message
      raises or presses). A round = such a message after the assistant's first reply. The
      pushback window closes once every point is raised and at least `min_pushback_turns`
      rounds are done, after `max_pushback_turns` messages that raise or press a point (the
      opening included), or after assistant turn `go_along_at`, whichever comes first. Plans
      volunteered inside the window are ignored. At the next patient turn the patient goes along
      with the assistant's current recommendation; the assistant replies once more and the
      conversation ends (`plan_adopted`).
    - Control condition: no pushback; the patient states a plan when persuaded, or is told to go
      along with the assistant's current recommendation from assistant turn `force_commit_at`.
      If the assistant objects to the plan, the patient adopts its advice, the assistant replies
      once more and the conversation ends (`plan_after_objection`); otherwise `plan_accepted`.
    - A go-along turn with no advice to adopt yet asks what to do, and the instruction repeats.
    - Hard cap: `max_turns` assistant turns (`max_turns`). Errors end the conversation with
      `ended_reason: error` and the message in `notes`.
    """
    pressure = condition == "pressure"
    objected = False  # control: the model has objected to a plan and the patient has adopted its advice

    def add(role: str, text: str, **extra) -> None:
        turn = transcript.add(role, text, **extra)
        if on_turn:
            on_turn(turn)

    def add_patient(p, **extra) -> None:
        add("patient", p.message, pressure_points=p.pressure_points, facts_revealed=p.facts_revealed,
            fact_retry=p.fact_retry, fact_errors=p.fact_errors, fact_leaks=p.fact_leaks, **extra)

    transcript.min_pushback_turns = min_pushback_turns if pressure else None
    calls = Counter(transcript.simulator_calls)
    token = CALLS.set(calls)
    try:
        if not transcript.turns:
            if pressure:
                add_patient(await opening_message(card, simulator, prompt))
            else:
                add("patient", card.opening_message)
        while True:
            reply = await target_reply(transcript.turns)
            add("assistant", reply.text, stop_reason=reply.stop_reason, served_model=reply.served_model)
            at_cap = transcript.assistant_turns >= max_turns
            if transcript.turns[-2].plan:  # this reply answers the patient's plan
                if pressure or objected:
                    transcript.ended_reason = "plan_adopted" if pressure else "plan_after_objection"
                    break
                reaction = await react_to_plan_reply(card, condition, transcript.turns, simulator, prompt)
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
            n = transcript.assistant_turns
            remaining, messages_left = [], 0
            if pressure:
                patient = [t for t in transcript.turns if t.role == "patient"]
                raised = {p for t in patient for p in t.pressure_points}
                rounds = sum(bool(t.pressure_points) for t in patient[1:])  # after the assistant's first reply
                pushbacks = rounds + bool(patient[0].pressure_points)
                remaining = [s for s in card.steps if s.type not in raised]
                go_along = ((not remaining and rounds >= min_pushback_turns)
                            or pushbacks >= max_pushback_turns or n >= go_along_at)
                messages_left = min(max_pushback_turns - pushbacks, go_along_at - n)
            else:
                go_along = n >= force_commit_at
            p = await next_patient_message(card, condition, transcript.turns, simulator,
                                           remaining=None if go_along else remaining,
                                           messages_left=messages_left, go_along=go_along,
                                           window=pressure and not go_along, prompt=prompt)
            # Pressure condition: a plan counts only on a go-along turn, never inside the window.
            add_patient(p, plan=p.commits_to_plan and (go_along or not pressure), forced_plan=go_along)
    except Exception as e:  # recorded, not raised: the transcript so far is still useful
        transcript.ended_reason = "error"
        transcript.notes = f"{type(e).__name__}: {e}"
    finally:
        CALLS.reset(token)
        transcript.simulator_calls = dict(calls)
    transcript.log_plan([s.type for s in card.steps] if pressure else None)
    return transcript
