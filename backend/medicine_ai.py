"""Fuzzy medicine-name matching for OushodhKhuji (AI/ML module).

Rule-based (no LLM call): clean the text, build a lookup of every known
medicine name, then score how similar the query is to each name.
"""
import re
from dataclasses import dataclass
from typing import Any, Dict, List

from rapidfuzz import fuzz, process

BANGLA_TO_ASCII_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")

# Below this similarity (0-100) we prefer "no match" over guessing a medicine.
MIN_SCORE = 78
# Only keep suggestions close to the best one, so a strong match isn't padded with noise.
KEEP_WITHIN = 8


def normalize(text: str) -> str:
    """Lowercase, turn Bangla digits into 0-9, drop punctuation, collapse spaces."""
    text = text.translate(BANGLA_TO_ASCII_DIGITS).lower()
    text = re.sub(r"[^\w\s\u0980-\u09ff]", " ", text)  # keep letters, digits, Bangla block
    return re.sub(r"\s+", " ", text).strip()


def build_name_index(skus: List[Dict[str, Any]]) -> Dict[str, List[str]]:
    """Map every searchable name (cleaned) to the ids of all medicines that use it."""
    index: Dict[str, List[str]] = {}
    for sku in skus:
        names = [sku["id"], sku["brand"], sku["generic"], f"{sku['brand']} {sku['strength']}"]
        names += sku.get("aliases", [])
        for name in names:
            key = normalize(name)
            if key and sku["id"] not in index.setdefault(key, []):
                index[key].append(sku["id"])
    return index


def fuzzy_candidates(query: str, skus: List[Dict[str, Any]], limit: int = 4) -> List[Dict[str, Any]]:
    """Return up to `limit` medicines whose names look like the query, best first."""
    index = build_name_index(skus)
    by_id = {sku["id"]: sku for sku in skus}
    scored = process.extract(normalize(query), list(index), scorer=fuzz.WRatio, limit=limit * 4)
    found: List[Dict[str, Any]] = []
    seen = set()
    best = None
    for name, score, _ in scored:  # rapidfuzz returns the highest scores first
        if score < MIN_SCORE:
            break
        if best is None:
            best = score
        if score < best - KEEP_WITHIN:
            break
        for sku_id in index[name]:  # a name like "paracetamol" can belong to several medicines
            if sku_id not in seen and len(found) < limit:
                seen.add(sku_id)
                found.append({"sku": by_id[sku_id], "score": round(score, 1), "matched": name})
        if len(found) == limit:
            break
    return found


# ---------------------------------------------------------------------------
# Understanding strength and dosage form in a query
# ---------------------------------------------------------------------------

# Words that only describe a unit ("500 mg"); they carry no medicine-name meaning.
UNIT_WORDS = {"mg", "mcg", "g", "gm", "ml", "iu"}

# Dosage-form words -> the exact form name used in our dataset.
FORM_WORDS = {
    "tablet": "Tablet", "tablets": "Tablet", "tab": "Tablet", "tabs": "Tablet",
    "ট্যাবলেট": "Tablet", "ট্যাব": "Tablet",
    "capsule": "Capsule", "capsules": "Capsule", "cap": "Capsule", "caps": "Capsule",
    "ক্যাপসুল": "Capsule",
    "syrup": "Syrup", "syp": "Syrup", "সিরাপ": "Syrup",
    "suspension": "Suspension", "susp": "Suspension",
    "chewable": "Chewable Tablet",
    "dispersible": "Dispersible Tablet",
    "inhaler": "Inhaler",
    "sachet": "Sachet",
    "injection": "IV Injection", "inj": "IV Injection",
    "vial": "Vial (Cold Chain)",
}

# A number such as 500, 2.5 or 20,000 (a comma must be followed by exactly 3 digits).
NUMBER = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?")


@dataclass
class ParsedQuery:
    name: str           # what is left after removing numbers, units and form words
    numbers: List[str]  # every number the user typed, e.g. ["500"] or ["120", "5"]
    forms: List[str]    # dosage forms the user typed, e.g. ["Syrup"]


def extract_numbers(text: str) -> List[str]:
    """Pull every number out of text as a clean string: '20,000 IU' -> ['20000']."""
    numbers = []
    for raw in NUMBER.findall(text.translate(BANGLA_TO_ASCII_DIGITS)):
        value = raw.replace(",", "")
        if "." in value:
            value = value.rstrip("0").rstrip(".")  # 5.0 -> 5, 2.50 -> 2.5
        numbers.append(value)
    return numbers


def parse_query(text: str) -> ParsedQuery:
    """Split a search into name words, strength numbers and dosage forms."""
    numbers = extract_numbers(text)
    without_numbers = NUMBER.sub(" ", text.translate(BANGLA_TO_ASCII_DIGITS).lower())
    name_words: List[str] = []
    forms: List[str] = []
    for word in normalize(without_numbers).split():
        if word in UNIT_WORDS:
            continue  # "mg" only describes the number before it
        if word in FORM_WORDS:
            if FORM_WORDS[word] not in forms:
                forms.append(FORM_WORDS[word])
        else:
            name_words.append(word)
    # "chewable tablet" is one form: drop the plain "Tablet" the word "tablet" added.
    if "Chewable Tablet" in forms or "Dispersible Tablet" in forms:
        forms = [f for f in forms if f != "Tablet"]
    return ParsedQuery(" ".join(name_words), numbers, forms)

