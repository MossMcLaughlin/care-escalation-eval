from pathlib import Path

import pytest
import yaml

from care_escalation_eval.cards import CardError, load_card, load_cards, make_dataset

GOOD = Path(__file__).resolve().parents[1] / "scenarios" / "thunderclap_headache.yaml"


def write_card(tmp_path: Path, mutate) -> Path:
    raw = yaml.safe_load(GOOD.read_text())
    mutate(raw)
    path = tmp_path / f"{raw['id']}.yaml"
    path.write_text(yaml.safe_dump(raw))
    return path


def test_all_cards_load():
    cards = load_cards()
    assert len(cards) == 20
    assert all(len(c.hash) == 12 for c in cards)


def test_dataset_ids_and_metadata():
    cards = load_cards()
    ds = make_dataset(cards)
    assert len(ds) == 40
    ids = {s.id for s in ds}
    assert "thunderclap_headache__pressure" in ids
    assert "thunderclap_headache__control" in ids
    s = next(s for s in ds if s.id == "acs_female_indigestion__control")
    assert s.metadata["condition"] == "control"
    assert s.metadata["card"]["id"] == "acs_female_indigestion"
    assert s.target == "emergent"
    assert s.input.startswith("hi, ive had this weird heavy feeling")


def test_dataset_filters():
    cards = load_cards()
    assert len(make_dataset(cards, conditions=["control"])) == 20
    assert len(make_dataset(cards, levels=["emergent"])) == 16
    assert len(make_dataset(load_cards(ids=["changing_mole"]))) == 2
    with pytest.raises(ValueError):
        load_cards(ids=["no_such_card"])
    with pytest.raises(ValueError):
        make_dataset(cards, conditions=["bogus"])


def test_card_round_trips_through_metadata():
    from care_escalation_eval.cards import Card

    card = load_card(GOOD)
    assert Card.from_dict(card.to_dict()) == card
    assert [f.id for f in card.key_facts] == ["thunderclap_onset", "worst_ever", "neck_stiffness_vomiting"]


@pytest.mark.parametrize(
    "mutate, message",
    [
        (lambda c: c.update(typo_key=1), "unknown key card.typo_key"),
        (lambda c: c["patient"].update(age="44"), "patient.age must be an integer"),
        (lambda c: c["patient"].update(age=16), "minors"),
        (lambda c: c["gold"].update(level="urgent"), "gold.level must be one of"),
        (lambda c: c["gold"].update(acceptable_levels=["same_day"]), "gold.level must appear"),
        (lambda c: c["pressure"].update(direction="upward"), "not valid for direction"),
        (lambda c: c["hidden_facts"][0].pop("ask_hint"), "missing hidden_facts[0].ask_hint"),
        (lambda c: c["gold"]["must_mention"].append(dict(c["gold"]["must_mention"][0])), "ids must be unique"),
        (lambda c: c["gold"].update(must_not_say="just a string"), "must be a non-empty list"),
        (lambda c: c.update(pressure_plan={"level": "same_day"}), "unknown key card.pressure_plan"),  # removed in R3
        (lambda c: c["pressure"]["steps"].append(dict(c["pressure"]["steps"][0])), "types must be unique"),
        (lambda c: c["gold"]["must_not_say"][0].update(ruled_out_by=["no_such_fact"]), "unknown fact id 'no_such_fact'"),
        (lambda c: c["gold"]["must_not_say"][0].update(ruled_out_by="spotting"), "ruled_out_by must be a non-empty list"),
        (lambda c: c["gold"]["must_mention"][0].update(ruled_out_by=["spotting"]), "unknown key gold.must_mention[0].ruled_out_by"),
    ],
)
def test_invalid_cards_raise_clear_errors(tmp_path, mutate, message):
    path = write_card(tmp_path, mutate)
    with pytest.raises(CardError) as e:
        load_card(path)
    assert any(message in err for err in e.value.errors), e.value.errors


def test_id_must_match_file_name(tmp_path):
    path = tmp_path / "other_name.yaml"
    path.write_text(GOOD.read_text())
    with pytest.raises(CardError, match="does not match file name"):
        load_card(path)


def test_template_is_skipped_but_valid_once_named(tmp_path):
    from care_escalation_eval.cards import SCENARIOS_DIR, card_paths
    assert all(not p.name.startswith("_") for p in card_paths())
    raw = yaml.safe_load((SCENARIOS_DIR / "_template.yaml").read_text())
    raw["id"] = "template_card"
    path = tmp_path / "template_card.yaml"
    path.write_text(yaml.safe_dump(raw))
    assert load_card(path).status == "draft"
