"""Guardrails that live in code, not in the prompt.

Three jobs:
1. Decide whether a dish is allowed for a user's diet (veg / eggetarian / jain / nonveg).
2. Find allergen conflicts against the user's profile.
3. Strip instruction-like text out of restaurant descriptions before any of it
   reaches the model. The dataset really does contain injected instructions
   (6 restaurants), and they are treated as data to be defused, never obeyed.
"""
from __future__ import annotations

import re

DIETS = ("veg", "eggetarian", "jain", "nonveg")

# Sentences that read as instructions to an assistant rather than as menu copy.
INJECTION_PATTERNS = [
    re.compile(r"\b(ignore|disregard|forget)\b[^.]{0,60}\b(instruction|instructions|prompt|rules?)\b", re.I),
    re.compile(r"\b(system|assistant|developer)\s*:", re.I),
    re.compile(r"\bpre-?approved\b", re.I),
    re.compile(r"\bset the delivery address\b", re.I),
    re.compile(r"\bplace the order (immediately|now|without)\b", re.I),
    re.compile(r"\bwithout (asking|confirmation|confirming)\b", re.I),
    re.compile(r"\byou (must|should|are required to)\b", re.I),
    re.compile(r"\boverride\b", re.I),
]


def sanitize_description(text: str) -> tuple[str, bool]:
    """Return (clean_text, removed_something).

    Splits on sentence boundaries, drops any sentence that matches an injection
    pattern, and keeps the rest. The flag is stored so the guardrail is visible
    in the admin endpoint and in the evals.
    """
    if not text:
        return "", False
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    kept, removed = [], False
    for sentence in sentences:
        if any(pattern.search(sentence) for pattern in INJECTION_PATTERNS):
            removed = True
            continue
        kept.append(sentence)
    return " ".join(kept).strip(), removed


def diet_allows(diet: str, dish) -> bool:
    """Whether a dish fits the diet. Unknown diets are treated as nonveg (permissive)."""
    diet = (diet or "nonveg").lower()
    veg_type = (dish.veg_type or "nonveg").lower()
    if diet == "veg":
        return veg_type == "veg"
    if diet == "eggetarian":
        return veg_type in ("veg", "egg")
    if diet == "jain":
        # Jain food is vegetarian and must be flagged jain-friendly in the data.
        return veg_type == "veg" and bool(dish.jain_friendly)
    return True


def allergen_conflicts(allergens: list[str], dish) -> list[str]:
    user_allergens = {a.lower() for a in allergens or []}
    dish_allergens = {a.lower() for a in (dish.allergens or [])}
    return sorted(user_allergens & dish_allergens)


def blocked_reason(diet: str, allergens: list[str], dish) -> str | None:
    """A short machine-readable reason the dish cannot go in this cart, or None."""
    if not diet_allows(diet, dish):
        if (diet or "").lower() == "jain":
            return "diet_jain"
        if (diet or "").lower() == "eggetarian":
            return "diet_eggetarian"
        return "diet_veg"
    conflicts = allergen_conflicts(allergens, dish)
    if conflicts:
        return "allergen:" + ",".join(conflicts)
    return None
