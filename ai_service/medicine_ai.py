"""
OushodhKhuji — Member 4 (AI/ML Module)
Covers:
1. Search Intelligence (Bangla/Romanized normalization & query cleanup)
2. Medicine Name Matching (fuzzy matching + generic fallback)
3. Recommendation & Classification Logic (low-stock restock alerts)
4. AI Integration Wrapper (ready to hook up to an LLM / API later)
"""

from typing import List, Dict, Any
from rapidfuzz import fuzz, process

# Sample seed catalog (replace with full MedEx dataset later)
MEDICINE_CATALOG: List[Dict[str, Any]] = [
    {"id": 1, "brand": "Napa", "generic": "Paracetamol", "strength": "500mg", "aliases": ["নাপা", "napa extra", "paracetamol"]},
    {"id": 2, "brand": "Seclo", "generic": "Omeprazole", "strength": "20mg", "aliases": ["সেকলো", "seclo 20", "omeprazole"]},
    {"id": 3, "brand": "Sergel", "generic": "Esomeprazole", "strength": "20mg", "aliases": ["সারজেল", "sergel 20", "esomeprazole"]},
    {"id": 4, "brand": "Fexo", "generic": "Fexofenadine", "strength": "120mg", "aliases": ["ফেক্সো", "fexo 120", "allergy"]},
    {"id": 5, "brand": "Monas", "generic": "Montelukast", "strength": "10mg", "aliases": ["মোনাস", "monas 10", "asthma"]},
    {"id": 6, "brand": "Amdocal", "generic": "Amlodipine", "strength": "5mg", "aliases": ["এমডোক্যাল", "bp medicine", "pressure"]},
]

# Common Romanized Bangla / spelling variations
QUERY_NORMALIZATION_MAP = {
    "nappa": "napa",
    "napaa": "napa",
    "seklo": "seclo",
    "sarjel": "sergel",
    "fexoo": "fexo",
    "monash": "monas",
    "gastric": "omeprazole",
    "fever": "paracetamol",
    "jor": "paracetamol",
}


class OushodhKhujiAI:
    def __init__(self, catalog: List[Dict[str, Any]] = MEDICINE_CATALOG):
        self.catalog = catalog
        # Build a lookup map for fast fuzzy matching
        self.search_index: Dict[str, Dict[str, Any]] = {}
        for item in self.catalog:
            self.search_index[item["brand"].lower()] = item
            self.search_index[item["generic"].lower()] = item
            for alias in item["aliases"]:
                self.search_index[alias.lower()] = item

    def normalize_query(self, raw_query: str) -> str:
        """Clean and normalize user search input (English, Romanized Bangla, Bangla)."""
        cleaned = raw_query.strip().lower()
        for typo, standard in QUERY_NORMALIZATION_MAP.items():
            if typo in cleaned:
                cleaned = cleaned.replace(typo, standard)
        return cleaned

    def match_medicine(self, raw_query: str, limit: int = 3, score_cutoff: int = 55) -> List[Dict[str, Any]]:
        """Fuzzy-match a query against brands, generics, and aliases."""
        query = self.normalize_query(raw_query)
        choices = list(self.search_index.keys())
        matches = process.extract(query, choices, scorer=fuzz.WRatio, limit=limit * 2)

        seen_ids = set()
        results = []
        for match_key, score, _ in matches:
            if score < score_cutoff:
                continue
            item = self.search_index[match_key]
            if item["id"] not in seen_ids:
                seen_ids.add(item["id"])
                results.append({
                    "id": item["id"],
                    "brand": item["brand"],
                    "generic": item["generic"],
                    "strength": item["strength"],
                    "confidence": round(score, 1),
                    "matched_term": match_key,
                })
            if len(results) >= limit:
                break
        return results

    def recommend_alternatives(self, brand_name: str) -> List[Dict[str, Any]]:
        """Find generic-equivalent alternatives when a requested brand is out of stock."""
        top_match = self.match_medicine(brand_name, limit=1)
        if not top_match:
            return []
        target_generic = top_match[0]["generic"].lower()
        target_id = top_match[0]["id"]
        return [
            item for item in self.catalog
            if item["generic"].lower() == target_generic and item["id"] != target_id
        ]

    def classify_restock_urgency(self, current_stock: int, avg_daily_sales: float) -> Dict[str, Any]:
        """
        Classify pharmacy stock urgency for AI-driven demand restock alerts.
        Returns status ('CRITICAL', 'WARNING', 'HEALTHY') and recommended order quantity.
        """
        if avg_daily_sales <= 0:
            return {"status": "HEALTHY", "days_left": None, "recommended_order": 0}

        days_left = round(current_stock / avg_daily_sales, 1)
        # Target 14 days of buffer stock
        target_stock = int(round(avg_daily_sales * 14))
        order_qty = max(0, target_stock - current_stock)

        if days_left <= 2:
            status = "CRITICAL"
        elif days_left <= 5:
            status = "WARNING"
        else:
            status = "HEALTHY"

        return {
            "status": status,
            "days_left": days_left,
            "recommended_order": order_qty,
        }

    def generate_demand_alert_message(self, medicine_name: str, current_stock: int, avg_daily_sales: float) -> str:
        """
        AI integration placeholder: generates a concise restock alert for shopkeepers.
        Swap the return block with a live LLM API call later.
        """
        analysis = self.classify_restock_urgency(current_stock, avg_daily_sales)
        if analysis["status"] == "HEALTHY":
            return f"{medicine_name}: Stock is healthy (~{analysis['days_left']} days left)."
        return (
            f"[{analysis['status']}] {medicine_name}: Only ~{analysis['days_left']} days of stock left "
            f"({current_stock} units). Recommended restock: {analysis['recommended_order']} units."
        )


if __name__ == "__main__":
    ai = OushodhKhujiAI()

    print("--- 1. Search Intelligence & Fuzzy Matching ---")
    for test_q in ["nappa", "seklo", "gastric", "নাপা"]:
        print(f"Query '{test_q}' ->", ai.match_medicine(test_q, limit=2))

    print("\n--- 2. Demand & Restock Classification ---")
    print(ai.generate_demand_alert_message("Napa 500mg", current_stock=12, avg_daily_sales=8))
    print(ai.generate_demand_alert_message("Seclo 20mg", current_stock=30, avg_daily_sales=7))
    print(ai.generate_demand_alert_message("Monas 10mg", current_stock=100, avg_daily_sales=5))
