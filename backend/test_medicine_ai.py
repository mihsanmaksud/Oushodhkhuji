"""Checks for medicine_ai.py. Run with:  python test_medicine_ai.py
Prints PASS or FAIL for every check and exits with an error if any check fails."""
import json
import sys
from pathlib import Path

from medicine_ai import FORM_WORDS, UNIT_WORDS, fuzzy_candidates, normalize, parse_query

SKUS = json.loads((Path(__file__).parent / "data" / "bd_medicines_50_skus.json").read_text(encoding="utf-8"))

# (what the user types, expected name, expected numbers, expected forms)
PARSE_CASES = [
    ("Napa 500mg tablet", "napa", ["500"], ["Tablet"]),
    ("NAPA  500 MG", "napa", ["500"], []),
    ("napa500", "napa", ["500"], []),
    ("নাপা ৫০০", "নাপা", ["500"], []),
    ("napa syrup", "napa", [], ["Syrup"]),
    ("napa 120mg/5ml syrup", "napa", ["120", "5"], ["Syrup"]),
    ("bisoprolol 2.5", "bisoprolol", ["2.5"], []),
    ("D-Rise 20,000 IU", "d rise", ["20000"], []),
    ("monas 4 chewable tablet", "monas", ["4"], ["Chewable Tablet"]),
    ("monas 10 tab", "monas", ["10"], ["Tablet"]),
    ("seclo 20 cap", "seclo", ["20"], ["Capsule"]),
    ("paracetamol 500+65", "paracetamol", ["500", "65"], []),
    ("insulin 100iu/ml", "insulin", ["100"], []),
    ("napa tablet syrup", "napa", [], ["Tablet", "Syrup"]),  # conflicting forms are both reported
    ("Cef-3", "cef", ["3"], []),  # a number inside a brand name is still reported as a number
    ("ketorolac", "ketorolac", [], []),
    ("", "", [], []),
]

failures = 0


def check(label, ok):
    global failures
    print(("PASS  " if ok else "FAIL  ") + label)
    failures += 0 if ok else 1


for text, name, numbers, forms in PARSE_CASES:
    got = parse_query(text)
    check(f"parse {text!r} -> {got.name!r} {got.numbers} {got.forms}", (got.name, got.numbers, got.forms) == (name, numbers, forms))

# A unit or form word must never appear inside a real brand or generic name,
# otherwise parse_query would wrongly strip part of that medicine's name.
reserved = UNIT_WORDS | set(FORM_WORDS)
clashes = sorted({w for s in SKUS for w in normalize(s["brand"] + " " + s["generic"]).split() if w in reserved})
check(f"no brand/generic name contains a unit or form word (clashes: {clashes})", not clashes)

# The spelling matcher we already shipped must keep working.
for typed, expected in [("nappa", "napa-500"), ("seklo", "seclo-20"), ("azithromicin", "azithro-500")]:
    ids = [c["sku"]["id"] for c in fuzzy_candidates(typed, SKUS)]
    check(f"fuzzy {typed!r} suggests {expected}", expected in ids)
for typed in ["jor", "fever", "gastric"]:
    check(f"fuzzy {typed!r} suggests nothing", fuzzy_candidates(typed, SKUS) == [])

print(f"\n{failures} check(s) failed" if failures else "\nAll checks passed")
sys.exit(1 if failures else 0)
