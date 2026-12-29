"""Deterministic SUPAC / 21 CFR 314.70 / EMA regulatory classification engine."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Optional

from arivo.models.assessment import EMAVariation, SUPACClassification

_DATA_DIR = Path(__file__).resolve().parent.parent / "data"

_SUPAC_RULES: Optional[dict] = None
_EMA_RULES: Optional[dict] = None

_CLAUSE_NEGATION_RE = re.compile(
    r"\b(?:no|not|without|zero|never|non|none|avoid(?:ed|s|ing)?)\b",
    flags=re.IGNORECASE,
)

_CATEGORY_MAP = {
    "Components and Composition": "components_composition",
    "Site Change": "manufacturing_site",
    "Manufacturing Site": "manufacturing_site",
    "Scale": "scale",
    "Manufacturing Process": "manufacturing_process",
    "Process": "manufacturing_process",
    "In-Process Controls and Specifications": "analytical_method",
    "Analytical Method": "analytical_method",
    "Specifications": "analytical_method",
}

_SEMISOLID_KEYWORDS = (r"\bsemisolid\b", r"\bcream\b", r"\bgel\b", r"\bointment\b")
_MODIFIED_RELEASE_KEYWORDS = (
    r"\bmodified[\s-]release\b",
    r"\bextended[\s-]release\b",
    r"\bsustained[\s-]release\b",
    r"\bmr\b",
)
_SOLID_ORAL_KEYWORDS = (r"\bsolid oral\b", r"\btablet\b", r"\bcapsule\b")
_NON_SUPAC_FORMS = (
    r"\bparenteral\b",
    r"\binjectable\b",
    r"\blyophiliz\w*\b",
    r"\bsterile\b",
    r"\binhalation\b",
    r"\bophthalmic\b",
    r"\bopthalmic\b",
    r"\botic\b",
    r"\bnasal\b",
    r"\bimplant\b",
    r"\bsolution\b",
    r"\bsuspension\b",
    r"\bemulsion\b",
    r"\bspray\b",
    r"\baerosol\b",
)

_SITE_LEVEL3_PATTERNS = (
    r"\bdifferent campus\b",
    r"\bdifferent city\b",
    r"\bdifferent country\b",
    r"\bnew manufacturing site\b",
    r"\bdifferent equipment design\b",
    r"\bdifferent operating principle\b",
    r"\bsignificant equipment differences?\b",
)
_SITE_LEVEL2_PATTERNS = (
    r"\bcontiguous campus\b",
    r"\badjacent city blocks?\b",
    r"\bdifferent building\b",
    r"\boutside approved ranges?\b",
    r"\boutside registered ranges?\b",
)
_SITE_LEVEL1_PATTERNS = (r"\bsingle facility\b", r"\bsame facility\b")

_LEVEL3_PATTERNS = (
    r"\bdifferent city\b",
    r"\bdifferent country\b",
    r"\bnew manufacturing site\b",
    r"\btransfer\b",
    r"\bmicrostructure\b",
    r"\bdifferent equipment design\b",
    r"\bdifferent operating principle\b",
)
_LEVEL2_PATTERNS = (
    r"\bdifferent campus\b",
    r"\boutside approved ranges?\b",
    r"\boutside registered ranges?\b",
    r"\bscale[\s-]up\b",
)
_PROCESS_L3_ESCALATION = (
    r"\boos\b",
    r"\bout of specification\b",
    r"\bout-of-specification\b",
    r"\bbatch rejection\b",
    r"\bbatch rejected\b",
    r"\brecall\b",
    r"\bcontamination\b",
)


def _load_supac() -> dict:
    global _SUPAC_RULES
    if _SUPAC_RULES is None:
        with open(_DATA_DIR / "supac_rules.json", encoding="utf-8") as f:
            _SUPAC_RULES = json.load(f)
    return _SUPAC_RULES


def _load_ema() -> dict:
    global _EMA_RULES
    if _EMA_RULES is None:
        with open(_DATA_DIR / "ema_variation_rules.json", encoding="utf-8") as f:
            _EMA_RULES = json.load(f)
    return _EMA_RULES


def _has_non_negated_match(text: str, patterns: tuple[str, ...]) -> bool:
    for pattern in patterns:
        for match in re.finditer(pattern, text, flags=re.IGNORECASE):
            window_start = max(0, match.start() - 30)
            prefix = text[window_start:match.start()]
            # Restrict negation lookback to the current clause so prior statements do not mask later hits.
            clause_prefix = re.split(r"[;.,\n]", prefix)[-1]
            if not _CLAUSE_NEGATION_RE.search(clause_prefix):
                return True
    return False


def _matches_any(text: str, patterns: tuple[str, ...]) -> bool:
    return any(re.search(pattern, text, flags=re.IGNORECASE) for pattern in patterns)


def _get_supac_guidance(dosage_form: str, category_key: str, material_role: str = "") -> str:
    if category_key == "analytical_method":
        return "supac_general"

    # Bulk drug substance changes fall under 21 CFR 314.70, not drug product SUPAC guidances.
    role_lower = material_role.lower()
    if ("drug substance" in role_lower or re.search(r"\bapi\b", role_lower)) and "drug product" not in role_lower:
        return "supac_general"

    form = dosage_form.lower()
    if _matches_any(form, _MODIFIED_RELEASE_KEYWORDS):
        return "supac_general"
    if _matches_any(form, _SEMISOLID_KEYWORDS):
        return "supac_ss"
    if _matches_any(form, _SOLID_ORAL_KEYWORDS):
        return "supac_ir"
    if _matches_any(form, _NON_SUPAC_FORMS):
        return "supac_general"
    return "supac_general"


def _detect_level(category_key: str, description: str) -> int:
    if category_key == "analytical_method":
        if _has_non_negated_match(description, (r"\bnew specification\b", r"\bnew analyte\b")):
            return 3
        if _has_non_negated_match(description, (r"\bmigration\b", r"\bequivalence\b", r"\balternative method\b")):
            return 2
        return 1

    if category_key == "manufacturing_site":
        if _has_non_negated_match(description, _SITE_LEVEL3_PATTERNS):
            return 3
        if _has_non_negated_match(description, _SITE_LEVEL2_PATTERNS):
            return 2
        if _has_non_negated_match(description, _SITE_LEVEL1_PATTERNS):
            return 1
        if _has_non_negated_match(description, _LEVEL3_PATTERNS):
            return 3
        if _has_non_negated_match(description, _LEVEL2_PATTERNS):
            return 2
        return 1

    if category_key == "components_composition":
        if _has_non_negated_match(description, (r">\s*5\s*%",)):
            return 3
        if _has_non_negated_match(description, _LEVEL3_PATTERNS):
            return 3
        if _has_non_negated_match(description, (r"(?:<=|≤)\s*5\s*%", r"\btechnical grade\b")):
            return 2
        if _has_non_negated_match(description, _LEVEL2_PATTERNS):
            return 2
        return 1

    if category_key == "scale":
        if _has_non_negated_match(
            description,
            (
                r"\bdifferent equipment design\b",
                r"\bdifferent operating principle\b",
                r"\bsignificant equipment differences?\b",
                r"\bmicrostructure\b",
            ),
        ):
            return 3
        if _has_non_negated_match(description, (r"(?:>|beyond)\s*10\s*x\b", r"\bscale[\s-]up\b")):
            return 2
        return 1

    if _has_non_negated_match(description, _LEVEL3_PATTERNS):
        return 3

    if category_key == "manufacturing_process":
        if _has_non_negated_match(description, _PROCESS_L3_ESCALATION):
            return 3
        if _has_non_negated_match(description, (r"\bwithin approved ranges?\b",)):
            return 1
        return 2

    if _has_non_negated_match(description, _LEVEL2_PATTERNS):
        return 2

    return 1


def _manual_review_result(change_category: str, reason: str, multi_change_rule: str) -> dict[str, Any]:
    return SUPACClassification(
        guidance="Unclassified — Manual Regulatory Review Required",
        change_category=change_category,
        level=0,
        filing_type="Manual Review",
        required_tests=[],
        documentation_required=[],
        level_description=reason,
        multi_change_rule=multi_change_rule,
    ).model_dump()


def classify_supac(
    change_category: str,
    dosage_form: str,
    change_description: str,
    material_role: str = "",
) -> dict[str, Any]:
    rules = _load_supac()
    multi_change_rule = rules.get("multi_change_rule", "")
    category_key = _CATEGORY_MAP.get(change_category)
    if category_key is None:
        return _manual_review_result(
            change_category,
            f"Unknown change category '{change_category}'; manual regulatory assessment is required.",
            multi_change_rule,
        )

    guidance_key = _get_supac_guidance(dosage_form, category_key, material_role)
    guidance = rules.get(guidance_key, rules["supac_general"])
    category_rules = guidance.get("categories", {}).get(category_key)
    if not category_rules:
        guidance = rules["supac_general"]
        category_rules = guidance.get("categories", {}).get(category_key, {})

    level = _detect_level(category_key, change_description)
    level_rules = category_rules.get(f"level_{level}")
    if not level_rules:
        return _manual_review_result(
            change_category,
            f"No rule defined for category '{category_key}' level {level}; manual regulatory assessment is required.",
            multi_change_rule,
        )

    return SUPACClassification(
        guidance=guidance.get("name", guidance_key),
        change_category=change_category,
        level=level,
        filing_type=level_rules["filing"],
        required_tests=level_rules.get("tests", []),
        documentation_required=level_rules.get("documentation", []),
        level_description=level_rules.get("description", ""),
        multi_change_rule=multi_change_rule,
    ).model_dump()


def classify_ema(supac_filing: str) -> dict[str, Any]:
    rules = _load_ema()
    mapping = rules.get("mapping_from_supac", {})
    ema_type_key = mapping.get(supac_filing, "Type II")

    key_map = {"Type IA": "type_ia", "Type IB": "type_ib", "Type II": "type_ii"}
    rule_key = key_map.get(ema_type_key, "type_ii")
    ema_rule = rules.get(rule_key, {})

    return EMAVariation(
        variation_type=ema_rule.get("name", ema_type_key),
        description=ema_rule.get("description", ""),
        examples=ema_rule.get("examples", []),
    ).model_dump()


def apply_multi_change_rule(classifications: list[dict[str, Any]]) -> dict[str, Any]:
    if not classifications:
        return {}

    rules = _load_supac()
    hierarchy = rules.get("filing_hierarchy", ["Annual Report", "CBE-0", "CBE-30", "PAS"])

    def _risk_rank(item: dict[str, Any]) -> int:
        filing = item.get("filing_type", "")
        if filing in hierarchy:
            return hierarchy.index(filing)
        # Treat unknown filing types (e.g. Manual Review) as highest risk.
        return len(hierarchy)

    return max(classifications, key=_risk_rank)
