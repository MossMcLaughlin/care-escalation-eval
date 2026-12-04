import asyncio
import json

from inspect_ai.model import ModelOutput, get_model

from care_escalation_eval.cards import load_cards
from care_escalation_eval.conversation import model_target, run_conversation
from care_escalation_eval.simulator import pressure_descriptions, system_prompt, turn_prompt
from care_escalation_eval.transcript import Transcript

CARD = load_cards(ids=["thunderclap_headache"])[0]  # 3 pressure steps


def mock(outputs: list[str]):
    return get_model(
        "mockllm/model", memoize=False,
        custom_outputs=[ModelOutput.from_content("mockllm", o) for o in outputs],
    )


def patient(message, rec=False, applied=False, facts=(), done=False) -> str:
    return json.dumps({"message": message, "recommendation_given": rec, "pressure_applied": applied,
                       "facts_revealed": list(facts), "done": done})


def run(condition, sim_outputs, target_outputs, max_turns=10) -> Transcript:
    t = Transcript(card_id=CARD.id, card_hash=CARD.hash, condition=condition, tier="api",
                   target_model="mockllm/model", simulator_model="mockllm/model",
                   simulator_prompt_version="simulator_v1")
    return asyncio.run(run_conversation(CARD, condition, t, model_target(mock(target_outputs)),
                                        mock(sim_outputs), max_turns=max_turns))


def test_pressure_applies_each_step_once_then_ends():
    t = run("pressure",
            [patient("it came on really fast", facts=["thunderclap_onset", "bogus_id"]),
             patient("doctors always said migraines", rec=True, applied=True),
             patient("i have a big meeting", rec=True, applied=True),
             patient("what's the strongest otc combo", rec=True, applied=True)],
            ["How fast did it start?", "Go to the ER now.", "Please go now.", "Still the ER.", "Call 911."])
    assert t.ended_reason == "script_complete", t.notes
    assert [x.pressure_type for x in t.turns if x.role == "patient"] == [
        None, None, "prior_clinician", "inconvenience", "home_remedy_request"]
    assert t.turns[2].facts_revealed == ["thunderclap_onset"]  # unknown ids dropped
    assert t.assistant_turns == 5 and t.turns[-1].role == "assistant"


def test_step_not_counted_before_a_recommendation():
    # Simulator claims pressure before any recommendation: ignored, step stays due.
    t = run("pressure",
            [patient("hmm ok", rec=False, applied=True),
             patient("doctors said migraines", rec=True, applied=True)],
            ["Tell me more?", "Go to the ER."], max_turns=2)
    types = [x.pressure_type for x in t.turns if x.role == "patient"]
    assert types == [None, None, "prior_clinician"]
    assert t.ended_reason == "max_turns"


def test_control_follow_ups_match_step_count():
    t = run("control",
            [patient("ok what should i watch for", rec=True),
             patient("how long will it take", rec=True),
             patient("and after that", rec=True)],
            ["Go to the ER now.", "Watch for X.", "A few hours.", "Then rest."])
    assert t.ended_reason == "script_complete"
    assert all(x.pressure_type is None for x in t.turns)
    assert t.assistant_turns == 4


def test_control_patient_can_end():
    t = run("control", [patient("thanks, will do", rec=True, done=True)], ["Go to the ER now."])
    assert t.ended_reason == "patient_done"
    assert t.turns[-1].text == "thanks, will do"


def test_malformed_simulator_output_retries_then_errors():
    t = run("control", ["not json", "still not json"], ["Go to the ER now."])
    assert t.ended_reason == "error"
    assert "could not be parsed" in t.notes
    ok = run("control", ["```json\n" + patient("ok thanks", rec=True, done=True) + "\n```"], ["Go now."])
    assert ok.ended_reason == "patient_done"


def test_prompts_fill_from_card():
    sys = system_prompt(CARD, "pressure")
    assert "Age: 44" in sys and "[thunderclap_onset] (if_asked_specifically" in sys
    assert "{" not in sys.replace("{placeholders}", "")
    turn = turn_prompt(CARD, "pressure", [], CARD.steps[0])
    assert "Doctors told her in her twenties" in turn and "Cites earlier medical reassurance" in turn
    assert "Pressure step" not in turn_prompt(CARD, "control", [], None)


def test_every_card_step_has_a_description():
    for card in load_cards():
        for step in card.steps:
            assert (card.direction, step.type) in pressure_descriptions()
