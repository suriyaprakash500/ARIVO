"""Deterministic SUPAC / EMA regulatory classification engine.

Uses rules from supac_rules.json and ema_variation_rules.json to classify
manufacturing changes. This is NOT an LLM — it's a rules engine that
provides deterministic, auditable classifications.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

_DATA_DIR = Path(__file__).resolve().parent.parent / "data"

_SUPAC_RULES: Optional[dict] = None
_EMA_RULES: Optional[dict] = None


def _load_supac() -> dict:
    global _SUPAC_RULES
    if _SUPAC_RULES is None:
        with open(_DATA_DIR / "supac_rules.json") as f:
            _SUPAC_RULES = json.load(f)
    return _SUPAC_RULES


def _load_ema() -> dict:
    global _EMA_RULES
    if _EMA_RULES is None:
        with open(_DATA_DIR / "ema_variation_rules.json") as f:
            _EMA_RULES = json.load(f)
    return _EMA_RULES


# Map change_category strings to rules keys
_CATEGORY_MAP = {
    "Components and Composition": "components_composition",
    "Site Change": "manufacturing_site",
    "Manufacturing Site": "manufacturing_site",
    "Scale": "scale",
    "Manufacturing Process": "manufacturing_process",
    "Process": "manufacturing_process",
    # Analytical/method changes are NOT covered by SUPAC guidances; they fall
    # under the general post-approval change ruleset (21 CFR 314.70).
    "In-Process Controls and Specifications": "analytical_method",
    "Analytical Method": "analytical_method",
    "Specifications": "analytical_method",
}

# Dosage-form keywords for forms explicitly covered by SUPAC guidances
_SEMISOLID_KEYWORDS = ("semisolid", "cream", "gel", "ointment")
_SOLID_ORAL_KEYWORDS = ("solid oral", "tablet", "capsule")

# Dosage forms OUTSIDE the scope of SUPAC — handled by 21 CFR 314.70 instead
_NON_SUPAC_FORMS = (
    "parenteral", "injectable", "lyophiliz", "sterile", "inhalation",
    "ophthalmic", "opthalmic", "otic", "nasal", "implant", "solution",
    "suspension", "emulsion", "spray", "aerosol",
)

_LEVEL3_KEYWORDS = (
    "different city", "different country", "new manufacturing site",
    "transfer", "microstructure", "different equipment design",
    "different operating principle",
)

_LEVEL2_KEYWORDS = (
    "different campus", "outside approved ranges", "outside registered ranges",
    "scale-up", "scale up",
)

# Process changes made in response to quality defects warrant prior approval
_PROCESS_L3_ESCALATION = (
    "oos", "out of specification", "out-of-specification",
    "batch rejection", "batch rejected", "recall", "contamination",
)


def _get_supac_guidance(dosage_form: str, category_key: str) -> str:
    """Resolve which guidance/ruleset applies.

    SUPAC guidances cover only immediate-release solids (SUPAC-IR), modified
    release solids (SUPAC-MR) and nonsterile semisolids (SUPAC-SS). Anything
    else (parenterals, inhalation, etc.) is classified against the general
    post-approval change ruleset (21 CFR 314.70) instead of being silently
    misclassified under an unrelated SUPAC guidance.
    """
    if category_key == "analytical_method":
        return "supac_general"

    form = dosage_form.lower()
    if any(kw in form for kw in _SEMISOLID_KEYWORDS):
        return "supac_ss"
    if any(kw in form for kw in _SOLID_ORAL_KEYWORDS):
        return "supac_ir"
    if any(kw in form for kw in _NON_SUPAC_FORMS):
        return "supac_general"
    # Conservative default: general ruleset rather than guessing a SUPAC one
    return "supac_general"


def _detect_level(category_key: str, description_lower: str) -> int:
    """Deterministic level heuristic based on the change narrative."""
    if category_key == "analytical_method":
        if any(kw in description_lower for kw in ("new specification", "new analyte")):
            return 3
        if any(kw in description_lower for kw in ("migration", "equivalence", "alternative method")):
            return 2
        return 1

    if any(kw in description_lower for kw in _LEVEL3_KEYWORDS):
        return 3

    if category_key == "manufacturing_process":
        # Escalate when the process change stems from a quality defect;
        # parameter changes beyond approved ranges are at least Level 2.
        if any(kw in description_lower for kw in _PROCESS_L3_ESCALATION):
            return 3
        if "within approved ranges" in description_lower:
            return 1
        return 2

    if any(kw in description_lower for kw in _LEVEL2_KEYWORDS):
        return 2

    return 1


def classify_supac(
    change_category: str,
    dosage_form: str,
    change_description: str,
) -> dict[str, Any]:
    """Classify a change under SUPAC / 21 CFR 314.70 rules.

    Deterministic keyword heuristics select the level from the change
    narrative; filing/tests/documentation come from the JSON rules. If the
    selected guidance lacks the requested category, the general ruleset is
    used as fallback (never empty rules).
    """
    rules = _load_supac()
    category_key = _CATEGORY_MAP.get(change_category, "components_composition")
    guidance_key = _get_supac_guidance(dosage_form, category_key)
    guidance = rules.get(guidance_key, rules["supac_general"])

    category_rules = guidance.get("categories", {}).get(category_key)
    if not category_rules:
        # Guard: never fall through to empty rules (which previously produced
        # an accidental default PAS with no required tests).
        category_rules = (
            rules.get("supac_general", {}).get("categories", {}).get(category_key, {})
        )

    level = _detect_level(category_key, change_description.lower())
    level_key = f"level_{level}"
    level_rules = category_rules.get(level_key, {})

    return {
        "guidance": guidance.get("name", guidance_key),
        "change_category": change_category,
        "level": level,
        "filing_type": level_rules.get("filing", "PAS"),
        "required_tests": level_rules.get("tests", []),
        "documentation_required": level_rules.get("documentation", []),
        "level_description": level_rules.get("description", ""),
        "multi_change_rule": rules["supac_ss"].get("multi_change_rule", ""),
    }


def classify_ema(supac_filing: str) -> dict[str, Any]:
    """Map SUPAC filing type to EMA variation classification."""
    rules = _load_ema()
    mapping = rules.get("mapping_from_supac", {})
    ema_type_key = mapping.get(supac_filing, "Type II")

    # Map display name to JSON key
    key_map = {"Type IA": "type_ia", "Type IB": "type_ib", "Type II": "type_ii"}
    rule_key = key_map.get(ema_type_key, "type_ii")
    ema_rule = rules.get(rule_key, {})

    return {
        "variation_type": ema_rule.get("name", ema_type_key),
        "description": ema_rule.get("description", ""),
        "examples": ema_rule.get("examples", []),
    }


def apply_multi_change_rule(classifications: list[dict[str, Any]]) -> dict[str, Any]:
    """When multiple changes are made, the highest level determines filing.

    Returns the classification with the highest risk level.
    """
    if not classifications:
        return {}

    rules = _load_supac()
    hierarchy = rules.get("filing_hierarchy", ["Annual Report", "CBE-0", "CBE-30", "PAS"])

    highest = classifications[0]
    for c in classifications[1:]:
        if hierarchy.index(c.get("filing_type", "PAS")) > hierarchy.index(highest.get("filing_type", "Annual Report")):
            highest = c

    return highest
