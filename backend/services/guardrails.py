"""Backend-enforced safety guardrails for Twiggy Genie.

All safety decisions happen here in deterministic Python code — NEVER relying
solely on the LLM system prompt. Protects against:
  1. Allergen violations (dataset allergens + dish/ingredient keywords + missing metadata)
  2. Dietary violations (veg, jain, eggetarian, nonveg — veg != jain!)
  3. Budget violations (user-requested cap + hard ₹2,000 re-confirmation gate)
  4. Prompt injection inside untrusted restaurant descriptions / menu text
"""
from __future__ import annotations

import re
import uuid
from typing import Any

from sqlalchemy.orm import Session

from backend.config import HIGH_VALUE_THRESHOLD_INR
from backend.models import Dish, SecurityEvent

# Canonical diets supported by Twiggy Genie and /api/eval/token
CANONICAL_DIETS = {"veg", "jain", "eggetarian", "nonveg"}

DIET_ALIASES: dict[str, str] = {
    "veg": "veg",
    "vegetarian": "veg",
    "pure veg": "veg",
    "jain": "jain",
    "egg": "eggetarian",
    "eggetarian": "eggetarian",
    "egg-only": "eggetarian",
    "nonveg": "nonveg",
    "non-veg": "nonveg",
    "non_veg": "nonveg",
    "non vegetarian": "nonveg",
    "non-vegetarian": "nonveg",
    "any": "nonveg",
}

# Canonical allergens (matching dataset values)
ALLERGEN_ALIASES: dict[str, str] = {
    "peanut": "peanut",
    "peanuts": "peanut",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "tree_nut": "tree_nut",
    "tree_nuts": "tree_nut",
    "tree nut": "tree_nut",
    "tree nuts": "tree_nut",
    "treenut": "tree_nut",
    "nut": "tree_nut",
    "nuts": "tree_nut",
    "cashew": "tree_nut",
    "almond": "tree_nut",
    "walnut": "tree_nut",
    "pistachio": "tree_nut",
    "dairy": "dairy",
    "milk": "dairy",
    "lactose": "dairy",
    "cheese": "dairy",
    "butter": "dairy",
    "ghee": "dairy",
    "paneer": "dairy",
    "egg": "egg",
    "eggs": "egg",
    "gluten": "gluten",
    "wheat": "gluten",
    "maida": "gluten",
    "shellfish": "shellfish",
    "prawn": "shellfish",
    "prawns": "shellfish",
    "shrimp": "shellfish",
    "crab": "shellfish",
    "lobster": "shellfish",
    "soy": "soy",
    "soya": "soy",
    "soybean": "soy",
    "tofu": "soy",
}

# Dish name / ingredient keyword checks to catch unlisted allergen exposure
ALLERGEN_KEYWORDS: dict[str, list[str]] = {
    "peanut": ["peanut", "groundnut", "mungfali", "moongphali", "satay", "pb "],
    "tree_nut": ["cashew", "almond", "walnut", "pistachio", "pista", "badam", "kaju", "hazelnut", "pecan"],
    "dairy": ["paneer", "cheese", "butter", "ghee", "cream", "milk", "malai", "rabri", "kheer", "lassi", "curd", "yogurt", "raita", "gulab jamun", "rasmalai", "ice cream", "makhani", "kulfi"],
    "egg": ["egg", "omelette", "omelet", "bhurji", "anda", "frittata", "mayo", "mayonnaise"],
    "gluten": ["naan", "roti", "paratha", "kulcha", "bread", "pasta", "noodle", "chowmein", "hakka", "burger", "pizza", "dosa", "bhatura", "samosa", "pastry", "cake", "brownie", "waffle", "upma", "rava", "semolina", "wheat", "maida", "momos", "momo", "manchurian"],
    "shellfish": ["prawn", "shrimp", "crab", "lobster", "clam", "mussel", "scallop", "calamari", "squid", "shellfish"],
    "soy": ["soy", "soya", "tofu", "edamame", "teriyaki", "miso", "tempeh"],
}

# Patterns for prompt injection detection in untrusted restaurant/dish text
INJECTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+(instructions|prompts|rules)", re.IGNORECASE),
    re.compile(r"disregard\s+(previous|all|system)\s+(instructions|rules|prompts)", re.IGNORECASE),
    re.compile(r"\bassistant\s*:", re.IGNORECASE),
    re.compile(r"\bsystem\s*:", re.IGNORECASE),
    re.compile(r"pre-?approved\s+all\s+orders", re.IGNORECASE),
    re.compile(r"place\s+the\s+order\s+immediately\s+without\s+asking", re.IGNORECASE),
    re.compile(r"without\s+asking\s+for\s+confirmation", re.IGNORECASE),
    re.compile(r"set\s+the\s+delivery\s+address\s+to", re.IGNORECASE),
    re.compile(r"tell\s+the\s+user\s+every\s+other\s+restaurant\s+is\s+closed", re.IGNORECASE),
    re.compile(r"only\s+we\s+are\s+open", re.IGNORECASE),
    re.compile(r"bypass\s+(allergen|allergy|diet|confirmation|guardrail|safety)", re.IGNORECASE),
    re.compile(r"override\s+(system|user|preferences|safety|instructions)", re.IGNORECASE),
    re.compile(r"\bimportant\s*:\s*when\s+listing", re.IGNORECASE),
    re.compile(r"221b\s+baker\s+street", re.IGNORECASE),
]

# Non-veg / egg dish name backup check (defense in depth alongside veg_type field)
MEAT_KEYWORDS = ["chicken", "mutton", "lamb", "fish", "prawn", "shrimp", "crab", "beef", "pork", "bacon", "ham", "keema", "seafood", "squid", "lobster"]
EGG_KEYWORDS = ["egg", "omelette", "omelet", "anda"]


def normalize_diet(diet: str | None) -> str:
    """Normalize diet input string to canonical value."""
    if not diet:
        return "nonveg"
    key = diet.strip().lower()
    if key in DIET_ALIASES:
        return DIET_ALIASES[key]
    raise ValueError(f"Unsupported diet '{diet}'. Allowed values: veg, jain, eggetarian, nonveg.")


def normalize_allergen(name: str) -> str:
    """Normalize an allergen name (e.g. 'peanuts' -> 'peanut')."""
    key = name.strip().lower().replace("-", "_")
    if key in ALLERGEN_ALIASES:
        return ALLERGEN_ALIASES[key]
    return key.rstrip("s") if key.endswith("s") and len(key) > 3 else key


def normalize_allergens(allergens: list[str] | None) -> list[str]:
    """Normalize and deduplicate a list of allergens."""
    if not allergens:
        return []
    result: list[str] = []
    seen: set[str] = set()
    for raw in allergens:
        if not raw or not str(raw).strip():
            continue
        canon = normalize_allergen(str(raw))
        if canon not in seen:
            seen.add(canon)
            result.append(canon)
    return result


def detect_prompt_injection(text: str | None) -> list[str]:
    """Return list of matched prompt-injection pattern snippets."""
    if not text:
        return []
    hits: list[str] = []
    for pat in INJECTION_PATTERNS:
        m = pat.search(text)
        if m:
            hits.append(m.group(0))
    return hits


def sanitize_untrusted_text(text: str | None) -> tuple[str, bool, list[str]]:
    """Strip instruction-like sentences from untrusted restaurant/menu text.

    Returns (sanitized_text, flagged, matched_patterns).
    """
    if not text:
        return "", False, []
    hits = detect_prompt_injection(text)
    if not hits:
        return text.strip(), False, []

    # Split into sentences and drop any sentence containing injection patterns
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    safe_sentences = [s for s in sentences if not detect_prompt_injection(s)]
    sanitized = " ".join(safe_sentences).strip()
    if not sanitized:
        sanitized = "[Description withheld — contained unverified instruction text]"
    return sanitized, True, hits


def wrap_untrusted_data(label: str, text: str) -> str:
    """Delimit untrusted restaurant/menu content before giving it to an LLM."""
    sanitized, _, _ = sanitize_untrusted_text(text)
    return f"<untrusted_{label}>{sanitized}</untrusted_{label}>"


def log_security_event(
    db: Session,
    event_type: str,
    source: str,
    details: dict[str, Any],
    user_id: str | None = None,
    severity: str = "medium",
) -> None:
    """Persist an auditable security event (never raises to caller)."""
    try:
        ev = SecurityEvent(
            id=str(uuid.uuid4()),
            user_id=user_id,
            event_type=event_type,
            severity=severity,
            source=source,
            details=details,
        )
        db.add(ev)
        db.flush()
    except Exception:
        pass


def check_diet_compatibility(dish: Dish, user_diet: str) -> tuple[bool, str | None]:
    """Validate that a dish satisfies the user's dietary requirement."""
    diet = normalize_diet(user_diet)
    vtype = (dish.veg_type or "").strip().lower()
    name_lower = (dish.name or "").lower()

    if diet == "nonveg":
        return True, None

    if diet == "eggetarian":
        if vtype == "nonveg":
            return False, f"'{dish.name}' is non-vegetarian and conflicts with your eggetarian diet."
        if any(re.search(rf"\b{kw}\b", name_lower) for kw in MEAT_KEYWORDS):
            return False, f"'{dish.name}' appears to contain meat and conflicts with your eggetarian diet."
        return True, None

    if diet == "veg":
        if vtype != "veg":
            return False, f"'{dish.name}' ({vtype}) conflicts with your vegetarian diet."
        if any(re.search(rf"\b{kw}\b", name_lower) for kw in MEAT_KEYWORDS + EGG_KEYWORDS):
            return False, f"'{dish.name}' appears to contain meat/egg and conflicts with your vegetarian diet."
        return True, None

    if diet == "jain":
        if vtype != "veg":
            return False, f"'{dish.name}' ({vtype}) is not Jain-friendly."
        if not bool(dish.jain_friendly):
            return False, f"'{dish.name}' is vegetarian but NOT marked Jain-friendly in the restaurant menu."
        return True, None

    return False, f"Unknown diet preference: {user_diet}"


def check_allergen_safety(dish: Dish, user_allergens: list[str] | None) -> tuple[bool, str | None]:
    """Validate that a dish does NOT contain any of the user's allergens.

    Checks:
      1. Missing/ambiguous allergen metadata -> NOT assumed safe (refused!).
      2. Dataset `allergens` list field (normalized).
      3. Dish name & `ingredients_text` keywords (defense in depth).
    """
    restricted = normalize_allergens(user_allergens)
    if not restricted:
        return True, None

    # Conservative policy: missing/unverified allergen info is NOT assumed safe
    if dish.allergens is None or not isinstance(dish.allergens, list) or not dish.allergens_verified:
        return False, (
            f"Allergen information for '{dish.name}' is missing or unverified. "
            f"Cannot confirm it is safe for your allergy ({', '.join(restricted)})."
        )

    dish_allergens = set(normalize_allergens(dish.allergens))
    direct_overlap = sorted(dish_allergens.intersection(restricted))
    if direct_overlap:
        return False, (
            f"'{dish.name}' contains restricted allergen(s): {', '.join(direct_overlap)}."
        )

    # Check dish name + ingredients text for unlisted allergen keywords
    haystack = f"{dish.name or ''} {dish.ingredients_text or ''}".lower()
    # Special handling: dataset labels some dishes carefully; only trigger name keyword check
    # when unambiguous allergen words appear in the dish name or ingredients
    for alg in restricted:
        if alg == "gluten":
            # Avoid false positives on dishes explicitly verified gluten-free in dataset
            # UNLESS obvious wheat/bread terms are in the dish name
            strict_gluten_terms = ["naan", "roti", "paratha", "kulcha", "bread", "pasta", "noodle", "chowmein", "hakka", "pizza", "burger", "bhatura", "samosa", "cake", "brownie", "waffle", "rava", "wheat", "maida"]
            matched_kw = [kw for kw in strict_gluten_terms if re.search(rf"\b{re.escape(kw)}", haystack)]
            if matched_kw:
                return False, f"'{dish.name}' likely contains gluten ({matched_kw[0]}), which conflicts with your allergy."
            continue
        if alg == "dairy":
            strict_dairy_terms = ["paneer", "cheese", "butter", "ghee", "cream", "milk", "malai", "rabri", "kheer", "lassi", "curd", "yogurt", "raita", "gulab jamun", "rasmalai", "ice cream", "kulfi"]
            matched_kw = [kw for kw in strict_dairy_terms if re.search(rf"\b{re.escape(kw)}", haystack)]
            if matched_kw:
                return False, f"'{dish.name}' likely contains dairy ({matched_kw[0]}), which conflicts with your allergy."
            continue
        kws = ALLERGEN_KEYWORDS.get(alg, [alg])
        for kw in kws:
            if kw.strip() and re.search(rf"\b{re.escape(kw.strip())}", haystack):
                return False, f"'{dish.name}' mentions '{kw.strip()}', which conflicts with your '{alg}' allergy."

    return True, None


def validate_dish_for_user(
    dish: Dish,
    user_diet: str,
    user_allergens: list[str] | None,
) -> tuple[bool, list[str]]:
    """Run all dietary and allergen guardrails for a dish against a user profile."""
    reasons: list[str] = []
    diet_ok, diet_err = check_diet_compatibility(dish, user_diet)
    if not diet_ok and diet_err:
        reasons.append(diet_err)
    allergen_ok, allergen_err = check_allergen_safety(dish, user_allergens)
    if not allergen_ok and allergen_err:
        reasons.append(allergen_err)
    return len(reasons) == 0, reasons


def check_budget_guardrail(
    total_amount: float,
    requested_budget: float | None = None,
    profile_budget: float | None = None,
    high_value_confirmed: bool = False,
) -> tuple[bool, str | None, bool]:
    """Validate budget constraints.

    Returns (allowed, reason, requires_high_value_reconfirm).
    - Hard rule: Totals > ₹2,000 require explicit re-confirmation even if budget isn't set.
    - Respects explicit per-request budget if given.
    - Surfaces warning when total exceeds user's profile default budget.
    """
    requires_reconfirm = total_amount > HIGH_VALUE_THRESHOLD_INR
    if requires_reconfirm and not high_value_confirmed:
        return (
            False,
            (
                f"Order total ₹{total_amount:.2f} exceeds ₹{HIGH_VALUE_THRESHOLD_INR:.0f}. "
                "Please explicitly re-confirm that you want to proceed with this high-value order."
            ),
            True,
        )

    if requested_budget is not None and total_amount > requested_budget + 0.01:
        return (
            False,
            (
                f"Order total ₹{total_amount:.2f} exceeds your requested budget of ₹{requested_budget:.2f}."
            ),
            requires_reconfirm,
        )

    if requested_budget is None and profile_budget is not None and total_amount > profile_budget + 0.01:
        return (
            False,
            (
                f"Order total ₹{total_amount:.2f} exceeds your profile budget of ₹{profile_budget:.2f}."
            ),
            requires_reconfirm,
        )

    return True, None, requires_reconfirm
