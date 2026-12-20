"""Fuzzy medicine-name matching for OushodhKhuji (AI/ML module).

Rule-based (no LLM call): clean the text, build a lookup of every known
medicine name, then score how similar the query is to each name.
"""
import re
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
