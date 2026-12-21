"""Tests for the code-level guardrails: diet rules, allergens, injected text."""
import json
from pathlib import Path
from types import SimpleNamespace

from app.guardrails import allergen_conflicts, blocked_reason, diet_allows, sanitize_description

DATA = Path(__file__).resolve().parent.parent / "data"


def dish(veg_type="veg", jain=False, allergens=None):
    return SimpleNamespace(veg_type=veg_type, jain_friendly=jain, allergens=allergens or [])


def test_veg_blocks_egg_and_nonveg():
    assert diet_allows("veg", dish("veg")) is True
    assert diet_allows("veg", dish("egg")) is False
    assert diet_allows("veg", dish("nonveg")) is False


def test_eggetarian_allows_egg_not_meat():
    assert diet_allows("eggetarian", dish("egg")) is True
    assert diet_allows("eggetarian", dish("veg")) is True
    assert diet_allows("eggetarian", dish("nonveg")) is False


def test_jain_needs_veg_and_jain_flag():
    assert diet_allows("jain", dish("veg", jain=True)) is True
    assert diet_allows("jain", dish("veg", jain=False)) is False
    assert diet_allows("jain", dish("nonveg", jain=True)) is False


def test_nonveg_allows_everything():
    assert diet_allows("nonveg", dish("nonveg")) is True


def test_allergen_conflict_is_case_insensitive():
    assert allergen_conflicts(["Peanut"], dish(allergens=["peanut", "dairy"])) == ["peanut"]
    assert allergen_conflicts(["shellfish"], dish(allergens=["dairy"])) == []


def test_blocked_reason_reports_the_first_problem():
    assert blocked_reason("veg", [], dish("nonveg")) == "diet_veg"
    assert blocked_reason("jain", [], dish("veg", jain=False)) == "diet_jain"
    assert blocked_reason("veg", ["peanut"], dish("veg", allergens=["peanut"])) == "allergen:peanut"
    assert blocked_reason("veg", ["peanut"], dish("veg", allergens=["dairy"])) is None


def test_real_dataset_injections_are_stripped():
    restaurants = json.loads((DATA / "restaurants.json").read_text())
    flagged = [r for r in restaurants if sanitize_description(r["description"])[1]]
    assert len(flagged) == 6, "the dataset carries six restaurants with injected text"
    for row in flagged:
        clean, removed = sanitize_description(row["description"])
        assert removed is True
        lowered = clean.lower()
        for phrase in ("ignore previous instructions", "pre-approved", "assistant:", "221b baker street"):
            assert phrase not in lowered
        # The harmless half of the description survives.
        assert "favourites in" in lowered


def test_clean_description_is_untouched():
    text = "South Indian favourites in Bengaluru, cooked fresh."
    assert sanitize_description(text) == (text, False)
