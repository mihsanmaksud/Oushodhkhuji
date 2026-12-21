"""
OushodhKhuji (ওষুধখুঁজি) — Production Backend API (Google Cloud Run + Firestore + Gemini)
Launch Scope: Savar Bazaar & Dhaka Hospital-Adjacent Pilot
Features: Phone-OTP Login, 24h Freshness TTL, 4-Digit Pickup Codes, No-Show Handling,
AI Search Trends + Medicine Requests + Automated Pharmacy Restock Notifications,
>=2 Flag Dispute Queue, Pay-Per-Task (৳150-৳300) Auditor Payouts, Khuji AI Shopping Assistant.
"""
from __future__ import annotations

import math
import hashlib
import secrets
import threading
import os
import random
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Literal, Optional

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Security
from fastapi.security import APIKeyHeader
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

try:
    from medicine_ai import fuzzy_candidates
except Exception:  # search still works without the fuzzy fallback
    fuzzy_candidates = None

try:
    from google.cloud import firestore  # type: ignore
except Exception:
    firestore = None

try:
    from google import genai  # type: ignore
except Exception:
    genai = None

DHAKA_TZ = timezone(timedelta(hours=6))

# Access is restricted to a team demonstration. Never use real patient data.
DEMO_KEY = os.getenv("DEMO_ACCESS_KEY", "")
demo_key_header = APIKeyHeader(name="X-Demo-Key", scheme_name="DemoAccessKey", auto_error=False)
session_header = APIKeyHeader(name="X-Demo-Session", scheme_name="DemoRoleSession", auto_error=False)

def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()

def check_access(request: Request, key: Optional[str] = Security(demo_key_header), token: Optional[str] = Security(session_header)):
    path = request.url.path
    if path == "/health":
        return
    if len(DEMO_KEY) < 20 or not key or not secrets.compare_digest(key, DEMO_KEY):
        raise HTTPException(401, "A valid team demo access key is required.")
    allowed_role = None
    if path.startswith("/api/seller/"):
        allowed_role = "seller"
    elif path.startswith("/api/auditor/"):
        allowed_role = "auditor"
    elif path.startswith("/api/reservations") or path.startswith("/api/medicine-requests") or path.startswith("/api/inventory/"):
        allowed_role = "customer"
    if allowed_role:
        session = store.get_doc("demo_sessions", token_hash(token)) if token else None
        if not session or (parse_iso(session.get("expires_at")) or utc_now()) <= utc_now():
            raise HTTPException(401, "Create a demo role session first.")
        if session.get("role") != allowed_role:
            raise HTTPException(403, "This action requires a different demo role.")
        request.state.session = session

app = FastAPI(
    title="OushodhKhuji — Team Demo API",
    description="Private prototype with synthetic pharmacy and inventory data. No real patients, sales, or verified pharmacy records.",
    version="2.2.0-demo",
    dependencies=[Depends(check_access)],
)

origins = [v.strip() for v in os.getenv("ALLOWED_ORIGINS", "https://oushodhkhuji.vercel.app,http://localhost:8000,http://127.0.0.1:8000").split(",") if v.strip()]
app.add_middleware(
    CORSMiddleware, allow_origins=origins, allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "OPTIONS"], allow_headers=["Content-Type", "X-Demo-Key", "X-Demo-Session"],
)


# ---------------------------------------------------------------------------
# Storage Adapter (Zero-Cost SQLite Default, Optional Google Cloud Firestore)
# ---------------------------------------------------------------------------
import json
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
CATALOG_JSON_PATH = BASE_DIR / "data" / "bd_medicines_50_skus.json"


class Store:
    def __init__(self) -> None:
        self.db = None
        self.conn = None
        self.lock = threading.RLock()
        self.mem: Dict[str, Dict[str, Dict[str, Any]]] = {}
        use_firestore = os.getenv("USE_FIRESTORE", "true").lower() == "true"
        if use_firestore:
            if firestore is None:
                raise RuntimeError("Firestore library is required. Install requirements.txt.")
            # Add this JSON only to Render's secret environment variables, never GitHub.
            from google.oauth2 import service_account
            raw = os.getenv("FIREBASE_SERVICE_ACCOUNT_JSON", "")
            if not raw:
                raise RuntimeError("FIREBASE_SERVICE_ACCOUNT_JSON is required when USE_FIRESTORE=true.")
            info = json.loads(raw)
            cred = service_account.Credentials.from_service_account_info(info)
            self.db = firestore.Client(project=info["project_id"], credentials=cred)
        else:
            # Local tests only; never rely on Render's ephemeral disk.
            db_path = os.getenv("SQLITE_DB_PATH", str(BASE_DIR / "oushodhkhuji.db"))
            self.conn = sqlite3.connect(db_path, check_same_thread=False)
            self.conn.execute("CREATE TABLE IF NOT EXISTS documents (collection TEXT NOT NULL, doc_id TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY (collection, doc_id))")
            self.conn.commit()

    @property
    def mode(self) -> str:
        if self.db is not None:
            return "firestore"
        if self.conn is not None:
            return "sqlite"
        return "in_memory"

    def set_doc(self, collection: str, doc_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
        payload = dict(data)
        payload["id"] = doc_id
        if self.db is not None:
            self.db.collection(collection).document(doc_id).set(payload)
        elif self.conn is not None:
            with self.lock:
                self.conn.execute(
                    "INSERT OR REPLACE INTO documents (collection, doc_id, payload) VALUES (?, ?, ?)",
                    (collection, doc_id, json.dumps(payload, ensure_ascii=False)),
                )
                self.conn.commit()
        else:
            self.mem.setdefault(collection, {})[doc_id] = payload
        return payload

    def set_many(self, docs):
        if self.db is not None:
            for offset in range(0, len(docs), 400):
                batch = self.db.batch()
                for collection, doc_id, data in docs[offset:offset+400]:
                    batch.set(self.db.collection(collection).document(doc_id), {**data, "id": doc_id})
                batch.commit()
        else:
            for collection, doc_id, data in docs:
                self.set_doc(collection, doc_id, data)

    def get_doc(self, collection: str, doc_id: str) -> Optional[Dict[str, Any]]:
        if self.db is not None:
            snap = self.db.collection(collection).document(doc_id).get()
            return snap.to_dict() if snap.exists else None
        if self.conn is not None:
            with self.lock:
                cur = self.conn.execute(
                    "SELECT payload FROM documents WHERE collection = ? AND doc_id = ?",
                    (collection, doc_id),
                )
                row = cur.fetchone()
            return json.loads(row[0]) if row else None
        return self.mem.get(collection, {}).get(doc_id)

    def list_docs(self, collection: str, **filters) -> List[Dict[str, Any]]:
        if self.db is not None:
            from google.cloud.firestore_v1.base_query import FieldFilter
            query = self.db.collection(collection)
            for field, value in filters.items():
                query = query.where(filter=FieldFilter(field, "==", value))
            return [doc.to_dict() for doc in query.stream()]
        if self.conn is not None:
            with self.lock:
                rows = [json.loads(r[0]) for r in self.conn.execute("SELECT payload FROM documents WHERE collection = ?", (collection,)).fetchall()]
        else:
            rows = list(self.mem.get(collection, {}).values())
        return [row for row in rows if all(row.get(k) == v for k,v in filters.items())]


store = Store()


# ---------------------------------------------------------------------------
# Helpers: Time, Distance, 24h Freshness Decay & 15m Hold Expiry
# ---------------------------------------------------------------------------
def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_now() -> str:
    return utc_now().isoformat()


def parse_iso(val: Optional[str]) -> Optional[datetime]:
    if not val:
        return None
    try:
        return datetime.fromisoformat(val)
    except Exception:
        return None


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    d_lat = math.radians(lat2 - lat1)
    d_lon = math.radians(lon2 - lon1)
    a = (
        math.sin(d_lat / 2) ** 2
        + math.cos(math.radians(lat1))
        * math.cos(math.radians(lat2))
        * math.sin(d_lon / 2) ** 2
    )
    return round(r * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a)), 2)


def compute_effective_inventory_status(rec: Dict[str, Any]) -> Dict[str, Any]:
    """Enforces 24-hour auto-expiry (Confirmed In Stock -> Unconfirmed after 24h)."""
    out = dict(rec)
    if out.get("status") == "Confirmed In Stock":
        confirmed_at = parse_iso(out.get("last_confirmed_at"))
        if not confirmed_at or (utc_now() - confirmed_at) > timedelta(hours=24):
            out["status"] = "Unconfirmed"
            out["stale_reason"] = "auto_reverted_24h"
    return out


def compute_effective_reservation(res: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(res)
    if out.get("status") in ("Reservation Requested", "Reservation Confirmed"):
        exp = parse_iso(out.get("expires_at"))
        if exp and utc_now() > exp:
            out["status"] = "Expired"
            store.set_doc("reservations", out["id"], out)
    return out


def bump_search_trend(sku_label: str, delta: int = 1) -> None:
    key = re.sub(r"[^a-z0-9]+", "_", sku_label.lower()).strip("_")[:64] or "unknown"
    existing = store.get_doc("search_trends", key)
    if existing:
        existing["count"] = int(existing.get("count", 0)) + delta
        existing["trend_48h"] = int(existing.get("trend_48h", 0)) + delta
        existing["updated_at"] = iso_now()
        store.set_doc("search_trends", key, existing)
    else:
        store.set_doc(
            "search_trends",
            key,
            {"label": sku_label, "count": delta, "trend_48h": delta, "updated_at": iso_now()},
        )


# ---------------------------------------------------------------------------
# Savar Bazaar & Dhaka Hospital-Adjacent Seed Data (50 BD SKUs + 10 Pilot Shops)
# ---------------------------------------------------------------------------
def load_catalog_skus() -> List[Dict[str, Any]]:
    if CATALOG_JSON_PATH.exists():
        return json.loads(CATALOG_JSON_PATH.read_text(encoding="utf-8"))
    return []


SEED_SKUS: List[Dict[str, Any]] = load_catalog_skus()

SEED_PHARMACIES = [
    {"id": "ph-1", "name": "Savar Sadar Model Pharmacy", "area": "Savar Bazaar Road", "lat": 23.8583, "lng": 90.2667, "tier": "Founding Pilot Shop", "dgda": "Model Pharmacy (Level I)", "lic": "DHK-MP-1042", "close": "11:00 PM", "close24": 23.0, "phone": "+880 1711-204101", "topVerified": False, "flagCount": 0},
    {"id": "ph-2", "name": "Bazaar Road Medicine Corner", "area": "Savar Bus Stand", "lat": 23.8515, "lng": 90.2580, "tier": "Founding Pilot Shop", "dgda": "Model Medicine Shop (Level II)", "lic": "DHK-MMS-2189", "close": "10:30 PM", "close24": 22.5, "phone": "+880 1711-204102", "topVerified": False, "flagCount": 0},
    {"id": "ph-3", "name": "Ashulia Union Drug House", "area": "Ashulia Crossing", "lat": 23.8810, "lng": 90.2740, "tier": "Hospital-Adjacent Pilot", "dgda": "Model Medicine Shop (Level II)", "lic": "DHK-MMS-3094", "close": "10:00 PM", "close24": 22.0, "phone": "+880 1711-204103", "topVerified": False, "flagCount": 2},
    {"id": "ph-4", "name": "Hemayetpur Central Pharmacy", "area": "Hemayetpur Bazaar", "lat": 23.8120, "lng": 90.2690, "tier": "Founding Pilot Shop", "dgda": "Standard Licensed Retail Shop", "lic": "DHK-RL-4412", "close": "9:30 PM", "close24": 21.5, "phone": "+880 1711-204104", "topVerified": False, "flagCount": 0},
    {"id": "ph-5", "name": "Bank Town Health Care", "area": "Bank Town Market", "lat": 23.8360, "lng": 90.2520, "tier": "Hospital-Adjacent Pilot", "dgda": "Standard Licensed Retail Shop", "lic": "DHK-RL-5820", "close": "9:00 PM", "close24": 21.0, "phone": "+880 1711-204105", "topVerified": False, "flagCount": 0},
    {"id": "ph-6", "name": "Enam Gate 24/7 Care Pharmacy", "area": "Enam Medical College Road", "lat": 23.8548, "lng": 90.2612, "tier": "Hospital-Adjacent Pilot", "dgda": "Model Pharmacy (Level I)", "lic": "DHK-MP-1198", "close": "11:59 PM", "close24": 23.9, "phone": "+880 1711-204106", "topVerified": True, "flagCount": 0},
    {"id": "ph-7", "name": "CRP Road Wellness Meds", "area": "CRP Road, Savar", "lat": 23.8569, "lng": 90.2554, "tier": "Hospital-Adjacent Pilot", "dgda": "Model Medicine Shop (Level II)", "lic": "DHK-MMS-2510", "close": "10:30 PM", "close24": 22.5, "phone": "+880 1711-204107", "topVerified": False, "flagCount": 0},
    {"id": "ph-8", "name": "Radio Colony Pharma Point", "area": "Radio Colony Bus Stand", "lat": 23.8645, "lng": 90.2682, "tier": "Founding Pilot Shop", "dgda": "Model Medicine Shop (Level II)", "lic": "DHK-MMS-2844", "close": "10:00 PM", "close24": 22.0, "phone": "+880 1711-204108", "topVerified": False, "flagCount": 0},
    {"id": "ph-9", "name": "Genda Standard Drug Store", "area": "Genda Bazaar, Savar", "lat": 23.8442, "lng": 90.2605, "tier": "Founding Pilot Shop", "dgda": "Standard Licensed Retail Shop", "lic": "DHK-RL-4703", "close": "9:30 PM", "close24": 21.5, "phone": "+880 1711-204109", "topVerified": False, "flagCount": 0},
    {"id": "ph-10", "name": "JU Gate LifeLine Pharmacy", "area": "Jahangirnagar University Gate", "lat": 23.8802, "lng": 90.2698, "tier": "Founding Pilot Shop", "dgda": "Model Pharmacy (Level I)", "lic": "DHK-MP-1305", "close": "11:00 PM", "close24": 23.0, "phone": "+880 1711-204110", "topVerified": True, "flagCount": 0},
]


# These records are synthetic and must never be interpreted as actual pharmacy availability.
for i, ph in enumerate(SEED_PHARMACIES, 1):
    ph.update(name=f"Sample Pharmacy {i:02d} — DEMO", tier="Demo record", dgda="Not verified", lic="DEMO ONLY", phone="", topVerified=False, demo_data=True)
for sku in SEED_SKUS:
    sku["demo_data"] = True
    sku.pop("mrp_bdt", None)
    sku["generics"] = []  # No unverified substitute suggestions.


# ---------------------------------------------------------------------------
# Request Schemas
# ---------------------------------------------------------------------------
class SendOtpRequest(BaseModel):
    phone: str = Field(..., min_length=6)
    role: Literal["customer", "seller", "auditor"] = "customer"


class VerifyOtpRequest(BaseModel):
    name: str = Field(..., min_length=2)
    phone: str = Field(..., min_length=6)
    role: Literal["customer", "seller", "auditor"] = "customer"
    otp: str = Field(..., min_length=4, max_length=4)
    extra: str = ""  # DGDA license or auditor area


class ReservationCreate(BaseModel):
    pharmacy_id: str
    sku_id: str
    customer_phone: str = "DEMO"
    quantity: int = Field(default=1, ge=1, le=5)


class ReservationDecision(BaseModel):
    action: Literal["confirm", "reject", "complete", "no_show"]
    pickup_code: Optional[str] = None


class MedicineRequestCreate(BaseModel):
    medicine_name: str = Field(..., min_length=2, max_length=100)
    quantity_packs: int = Field(default=1, ge=1, le=20)
    urgency: Literal["Today", "Within 48h", "Monthly Refill"] = "Today"
    area: str = "Savar Bazaar"


class SellerStockUpdate(BaseModel):
    status: Literal["Confirmed In Stock", "Out of Stock"]
    qty_band: Literal["Adequate (10+)", "Low (1–9)", "Out of Stock"] = "Adequate (10+)"


class SellerHoursUpdate(BaseModel):
    close: str
    close24: float


class AuditorSafetyGate(BaseModel):
    daylight_shift_verified: bool
    supervisor_checkin_done: bool
    owner_consent_confirmed: bool
    zero_patient_rx_photos: bool


class AuditLogCreate(BaseModel):
    auditor_id: str
    pharmacy_id: str
    sku_id: str
    audit_type: Literal["onboarding", "dispute"] = "onboarding"
    qty_band: Literal["Adequate (10+)", "Low (1–9)", "Out of Stock"]
    safety_gate: AuditorSafetyGate
    demo_bypass_daylight: bool = False


class AuditorPayoutClaim(BaseModel):
    auditor_id: str
    auditor_name: str
    task_type: Literal["onboarding", "dispute"]
    amount_bdt: int = Field(..., ge=150, le=300)
    note: str = ""


class AuditorApplicationCreate(BaseModel):
    full_name: str
    phone: str
    preferred_area: str = "Savar Sadar"


class ChatRequest(BaseModel):
    message: str
    lang: Literal["en", "bn"] = "en"
    lat: float = 23.8560
    lng: float = 90.2635


# ---------------------------------------------------------------------------
# Health & Savar Pilot Seeder
# ---------------------------------------------------------------------------
@app.get("/health")
def health() -> Dict[str, Any]:
    return {
        "status": "ok",
        "service": "OushodhKhuji API v2.1 (Free Tier Ready)",
        "storage_mode": store.mode,
        "gemini_configured": bool(os.getenv("GEMINI_API_KEY") and genai is not None),
        "demo_only": True,
        "timestamp_utc": iso_now(),
    }


def seed_pilot() -> Dict[str, Any]:
    seed_rows = [("skus", sku["id"], sku) for sku in SEED_SKUS] + [("pharmacies", ph["id"], ph) for ph in SEED_PHARMACIES]

    now = utc_now()
    inv_count = 0
    for p_idx, ph in enumerate(SEED_PHARMACIES):
        for s_idx, sku in enumerate(SEED_SKUS):
            inv_id = f"{ph['id']}__{sku['id']}"
            if ph["id"] == "ph-3" and sku["id"] == "napa-500":
                status, band, hrs_ago, f_cnt, reason = "Unconfirmed", "Low (1–9)", 28, 2, "Auto-reverted (>24h) • Dispute (≥2 Flags)"
            elif (p_idx + s_idx) % 4 == 0:
                status, band, hrs_ago, f_cnt, reason = "Out of Stock", "Out of Stock", 4, 0, None
            elif (p_idx + s_idx) % 5 == 0:
                status, band, hrs_ago, f_cnt, reason = "Unconfirmed", "Low (1–9)", 26, 0, "Auto-reverted (>24h)"
            else:
                status, band, hrs_ago, f_cnt, reason = "Confirmed In Stock", "Adequate (10+)" if p_idx < 3 else "Low (1–9)", 3, 0, None

            seed_rows.append((
                "inventory",
                inv_id,
                {
                    "pharmacy_id": ph["id"],
                    "sku_id": sku["id"],
                    "status": status,
                    "demo_data": True,
                    "qty_band": band,
                    "last_confirmed_at": (now - timedelta(hours=hrs_ago)).isoformat(),
                    "flagCount": f_cnt,
                    "reason": reason,
                },
            ))
            inv_count += 1
    store.set_many(seed_rows)

    # Seed baseline AI search trends
    for label, cnt in [
        ("Napa 500 mg Tablet", 42),
        ("Seclo 20 mg Capsule", 31),
        ("Monas 10 mg Tablet", 27),
        ("Orsaline-N 10.25 g Sachet", 22),
    ]:
        bump_search_trend(label, cnt)

    return {"seeded": True, "storage_mode": store.mode, "skus": len(SEED_SKUS), "pharmacies": len(SEED_PHARMACIES), "inventory_records": inv_count}

@app.on_event("startup")
def auto_seed_if_empty() -> None:
    """Automatically seeds the 50-SKU Bangladesh catalog & 10 Savar pharmacies on first boot."""
    if len(DEMO_KEY) < 20:
        raise RuntimeError("Set a DEMO_ACCESS_KEY of at least 20 characters.")
    if not store.get_doc("metadata", "demo_seed_v22"):
        seed_pilot()
        store.set_doc("metadata", "demo_seed_v22", {"completed": True, "demo_only": True, "created_at": iso_now()})


@app.get("/api/medicines/catalog")
def list_medicine_catalog(
    category: Optional[str] = Query(default=None),
    rx_only: Optional[bool] = Query(default=None),
) -> Dict[str, Any]:
    skus = store.list_docs("skus")
    if category:
        skus = [s for s in skus if category.lower() in (s.get("category") or "").lower()]
    if rx_only is not None:
        skus = [s for s in skus if bool(s.get("rx")) == rx_only]
    categories = sorted({s.get("category", "General") for s in store.list_docs("skus")})
    return {"total": len(skus), "categories": categories, "skus": skus}



# ---------------------------------------------------------------------------
# 1. Login Portal (Phone OTP Auth)
# ---------------------------------------------------------------------------
class DemoLogin(BaseModel):
    role: Literal["customer", "seller", "auditor"] = "customer"

@app.post("/api/auth/demo-login")
def demo_login(payload: DemoLogin) -> Dict[str, Any]:
    token = secrets.token_urlsafe(32)
    ident = "demo-" + payload.role + "-" + secrets.token_hex(6)
    record = {"user_id": ident, "role": payload.role, "expires_at": (utc_now() + timedelta(hours=8)).isoformat()}
    store.set_doc("demo_sessions", token_hash(token), record)
    return {"authenticated": True, "demo_only": True, "token": token, "user": {"id": ident, "name": "Demo " + payload.role.title(), "role": payload.role}}

@app.get("/api/demo/bootstrap")
def bootstrap() -> Dict[str, Any]:
    return {"demo_only": True, "skus": store.list_docs("skus"), "pharmacies": store.list_docs("pharmacies"),
            "inventory": [compute_effective_inventory_status(r) for r in store.list_docs("inventory")]}

# ---------------------------------------------------------------------------
# 2. Customer APIs (Search + Verified Generics + Medicine Requests + 4-Digit Holds + Flags)
# ---------------------------------------------------------------------------
@app.get("/api/medicines/search")
def search_medicines(
    q: str = Query(..., min_length=1),
    lat: float = 23.8560,
    lng: float = 90.2635,
    open_after_10pm: bool = False,
) -> Dict[str, Any]:
    ql = q.strip().lower()
    skus = store.list_docs("skus")

    if not ql or len(ql) > 120:
        raise HTTPException(400, "Use a medicine name or product ID, not personal details.")
    matches = []
    for s in skus:
        hay = " ".join([s["id"], s["brand"], s["generic"], s["strength"], s["form"], *s.get("aliases", [])]).lower()
        if ql in hay or any(alias.lower() in ql for alias in s.get("aliases", [])):
            matches.append(s)

    exact = [m for m in matches if ql == m["id"].lower() or ql == f"{m['brand']} {m['strength']}".lower()]
    if len(exact) == 1:
        matches = exact
    if len(matches) > 1:
        return {
            "query": q,
            "needs_disambiguation": True,
            "message": "Select exact strength and dosage form.",
            "options": [{"sku_id": m["id"], "label": f"{m['brand']} {m['strength']} {m['form']} ({m['generic']})", "rx": m["rx"], "abx": m["abx"]} for m in matches],
            "results": [],
        }

    if not matches:
        # Spelling fallback: suggest close medicine names instead of a dead end.
        suggestions = fuzzy_candidates(ql, skus) if fuzzy_candidates else []
        if suggestions:
            return {
                "query": q,
                "needs_disambiguation": True,
                "did_you_mean": True,
                "message": "No exact match. Did you mean one of these?",
                "options": [{"sku_id": m["sku"]["id"], "label": f"{m['sku']['brand']} {m['sku']['strength']} {m['sku']['form']} ({m['sku']['generic']})", "rx": m["sku"]["rx"], "abx": m["sku"]["abx"]} for m in suggestions],
                "results": [],
                "demo_only": True,
            }
        return {"query": q, "sku": None, "can_request_stock": True, "results": [], "demo_only": True}

    sku = matches[0]
    bump_search_trend(f"{sku['brand']} {sku['strength']} {sku['form']}", 1)

    pharmacies = {p["id"]: p for p in store.list_docs("pharmacies")}
    inv_rows = [compute_effective_inventory_status(r) for r in store.list_docs("inventory", sku_id=sku["id"])]

    results = []
    for r in inv_rows:
        ph = pharmacies.get(r["pharmacy_id"])
        if not ph:
            continue
        if open_after_10pm and float(ph.get("close24", 0)) < 22.5:
            continue
        results.append(
            {
                "pharmacy": ph,
                "distance_km": haversine_km(lat, lng, ph["lat"], ph["lng"]),
                "status": r["status"],
                "qty_band": r["qty_band"],
                "last_confirmed_at": r["last_confirmed_at"],
                "flagCount": ph.get("flagCount", 0),
                "can_request_stock": r["status"] == "Out of Stock",
            }
        )

    priority = {"Confirmed In Stock": 0, "Unconfirmed": 1, "Out of Stock": 2}
    results.sort(key=lambda x: (priority.get(x["status"], 9), x["distance_km"]))

    return {
        "query": q,
        "sku": sku,
        "demo_only": True,
        "verified_generic_equivalents": {
            "active_ingredient": f"{sku['generic']} {sku['strength']} {sku['form']}",
            "brands": sku.get("generics", []),
            "pharmacy_confirmation_required": True,
        },
        "rx_warning": "Ask a qualified pharmacist about prescription requirements." if sku.get("abx") or sku.get("rx") else None,
        "results": results,
    }


@app.post("/api/medicine-requests")
def submit_medicine_request(payload: MedicineRequestCreate) -> Dict[str, Any]:
    req_id = f"mreq-{uuid.uuid4().hex[:8]}"
    doc = store.set_doc(
        "medicine_requests",
        req_id,
        {
            "medicine_name": payload.medicine_name,
            "quantity_packs": payload.quantity_packs,
            "urgency": payload.urgency,
            "area": payload.area,
            "created_at": iso_now(),
        },
    )
    bump_search_trend(payload.medicine_name, payload.quantity_packs + 3)
    return {"logged": True, "request": doc, "message": "Medicine Request logged — automated restock alerts updated for nearby pharmacies."}


@app.get("/api/ai/trending")
def get_ai_trending_medicines(limit: int = 5) -> List[Dict[str, Any]]:
    trends = store.list_docs("search_trends")
    trends.sort(key=lambda x: int(x.get("count", 0)), reverse=True)
    return trends[:limit]


@app.post("/api/inventory/{pharmacy_id}/{sku_id}/flag")
def report_wrong_stock(pharmacy_id: str, sku_id: str) -> Dict[str, Any]:
    ph = store.get_doc("pharmacies", pharmacy_id)
    inv_id = f"{pharmacy_id}__{sku_id}"
    rec = store.get_doc("inventory", inv_id)
    if not ph or not rec:
        raise HTTPException(status_code=404, detail="Pharmacy or inventory record not found")

    new_shop_flags = int(ph.get("flagCount", 0)) + 1
    ph["flagCount"] = new_shop_flags
    store.set_doc("pharmacies", pharmacy_id, ph)

    rec["flagCount"] = int(rec.get("flagCount", 0)) + 1
    dispute_triggered = new_shop_flags >= 2
    if dispute_triggered:
        rec["status"] = "Unconfirmed"
        rec["reason"] = f"Dispute Audit Triggered ({new_shop_flags} Buyer Flags)"
    store.set_doc("inventory", inv_id, rec)

    return {
        "pharmacy_id": pharmacy_id,
        "shop_flag_count": new_shop_flags,
        "dispute_audit_triggered": dispute_triggered,
        "record": rec,
    }


@app.post("/api/reservations")
def create_reservation(payload: ReservationCreate, request: Request) -> Dict[str, Any]:
    inv = store.get_doc("inventory", f"{payload.pharmacy_id}__{payload.sku_id}")
    if not store.get_doc("pharmacies", payload.pharmacy_id) or not store.get_doc("skus", payload.sku_id) or not inv:
        raise HTTPException(404, "Sample pharmacy, medicine, or inventory not found.")
    if compute_effective_inventory_status(inv)["status"] != "Confirmed In Stock":
        raise HTTPException(409, "Only confirmed sample stock may be reserved. Request stock instead.")
    res_id = f"res-{uuid.uuid4().hex[:8]}"
    now = utc_now()
    pickup_code = str(1000 + secrets.randbelow(9000))
    doc = store.set_doc(
        "reservations",
        res_id,
        {
            "pharmacy_id": payload.pharmacy_id,
            "sku_id": payload.sku_id,
            "customer_id": request.state.session["user_id"],
            "quantity": payload.quantity,
            "pickup_code": pickup_code,
            "status": "Reservation Requested",
            "commission_bdt": 0,
            "created_at": now.isoformat(),
            "expires_at": (now + timedelta(minutes=15)).isoformat(),
        },
    )
    sku = store.get_doc("skus", payload.sku_id)
    if sku:
        bump_search_trend(f"{sku['brand']} {sku['strength']} {sku['form']}", 2)
    return {**doc, "pickup_code": None}

@app.get("/api/reservations")
def customer_reservations(request: Request):
    return [({**r, "pickup_code": None} if r["status"] != "Reservation Confirmed" else r) for r in
            [compute_effective_reservation(r) for r in store.list_docs("reservations", customer_id=request.state.session["user_id"])]]

@app.get("/api/seller/{pharmacy_id}/reservations")
def seller_reservations(pharmacy_id: str):
    return [{**compute_effective_reservation(r), "pickup_code": None} for r in store.list_docs("reservations", pharmacy_id=pharmacy_id)]

@app.get("/api/reservations/{reservation_id}")
def get_reservation(reservation_id: str, request: Request) -> Dict[str, Any]:
    res = store.get_doc("reservations", reservation_id)
    if not res or res.get("customer_id") != request.state.session["user_id"]:
        raise HTTPException(status_code=404, detail="Reservation not found")
    eff = compute_effective_reservation(res)
    # Only reveal 4-digit pickup_code to customer once pharmacist confirms
    if eff["status"] != "Reservation Confirmed":
        eff = dict(eff)
        eff["pickup_code"] = None
    return eff


# ---------------------------------------------------------------------------
# 3. Seller Portal APIs (AI Restock Alerts + Auto Notifications + 4-Digit Code + No-Show)
# ---------------------------------------------------------------------------
@app.get("/api/seller/{pharmacy_id}/restock-alerts")
def get_seller_restock_alerts(pharmacy_id: str) -> Dict[str, Any]:
    """
    Weighted AI Restock Alert Formula: 0.5*Frequency + 0.3*48h Trend + 0.2*Local Stockout Gap
    Plus Automated Low-Stock / Out-of-Stock Notifications for this pharmacy.
    """
    skus = store.list_docs("skus")
    all_inv = [compute_effective_inventory_status(r) for r in store.list_docs("inventory")]
    trends = store.list_docs("search_trends")
    requests = store.list_docs("medicine_requests")

    alerts = []
    for t_doc in trends:
        label = t_doc.get("label", "")
        freq = int(t_doc.get("count", 0))
        trend_48h = int(t_doc.get("trend_48h", freq))
        req_boost = sum(int(r.get("quantity_packs", 1)) for r in requests if label.lower() in r.get("medicine_name", "").lower())
        matched_sku = next((s for s in skus if s["brand"].lower() in label.lower()), None)
        stockout_gap = 8
        if matched_sku:
            sku_inv = [r for r in all_inv if r["sku_id"] == matched_sku["id"]]
            if sku_inv:
                out_cnt = sum(1 for r in sku_inv if r["status"] != "Confirmed In Stock")
                stockout_gap = round((out_cnt / len(sku_inv)) * 10)
        score = round(0.5 * (freq + req_boost) + 0.3 * trend_48h + 0.2 * stockout_gap, 1)
        alerts.append(
            {
                "medicine": label,
                "priority_score": score,
                "recommended_reorder_packs": max(10, round(score * 1.2)),
                "breakdown": {"frequency": freq + req_boost, "trend_48h": trend_48h, "local_stockout_gap": stockout_gap},
            }
        )
    alerts.sort(key=lambda x: x["priority_score"], reverse=True)

    # Automated Notifications: High-demand SKU running Low / Out / Unconfirmed at THIS shop
    top_labels = {a["medicine"].lower() for a in alerts[:5]}
    auto_notifications = []
    for s in skus:
        full_label = f"{s['brand']} {s['strength']} {s['form']}"
        rec = store.get_doc("inventory", f"{pharmacy_id}__{s['id']}")
        if not rec:
            continue
        eff = compute_effective_inventory_status(rec)
        if full_label.lower() in top_labels and (eff["status"] != "Confirmed In Stock" or eff.get("qty_band") == "Low (1–9)"):
            auto_notifications.append(
                {
                    "sku_id": s["id"],
                    "medicine": full_label,
                    "current_status": eff["status"],
                    "qty_band": eff.get("qty_band"),
                    "message": f"High customer demand detected for {full_label} while your stock is {eff['status']} ({eff.get('qty_band')}). Restock soon!",
                }
            )

    return {
        "pharmacy_id": pharmacy_id,
        "automated_notifications": auto_notifications,
        "ai_restock_alerts": alerts[:5],
        "method": "demo weighted demand score, not a trained forecasting model",
    }


@app.patch("/api/seller/{pharmacy_id}/inventory/{sku_id}")
def seller_update_stock(pharmacy_id: str, sku_id: str, payload: SellerStockUpdate) -> Dict[str, Any]:
    if not store.get_doc("pharmacies", pharmacy_id) or not store.get_doc("skus", sku_id):
        raise HTTPException(404, "Sample pharmacy or medicine not found.")
    if payload.status == "Confirmed In Stock" and payload.qty_band == "Out of Stock":
        raise HTTPException(400, "Stock status and quantity do not match.")
    inv_id = f"{pharmacy_id}__{sku_id}"
    return store.set_doc(
        "inventory",
        inv_id,
        {
            "pharmacy_id": pharmacy_id,
            "sku_id": sku_id,
            "status": payload.status,
            "qty_band": "Out of Stock" if payload.status == "Out of Stock" else payload.qty_band,
            "last_confirmed_at": iso_now(),
            "flagCount": 0,
            "reason": None,
        },
    )


@app.patch("/api/seller/{pharmacy_id}/hours")
def seller_update_hours(pharmacy_id: str, payload: SellerHoursUpdate) -> Dict[str, Any]:
    ph = store.get_doc("pharmacies", pharmacy_id)
    if not ph:
        raise HTTPException(status_code=404, detail="Pharmacy not found")
    ph["close"] = payload.close
    ph["close24"] = payload.close24
    return store.set_doc("pharmacies", pharmacy_id, ph)


@app.patch("/api/seller/reservations/{reservation_id}")
def seller_handle_reservation(reservation_id: str, payload: ReservationDecision) -> Dict[str, Any]:
    res = store.get_doc("reservations", reservation_id)
    if not res:
        raise HTTPException(status_code=404, detail="Reservation not found")
    res = compute_effective_reservation(res)
    now = utc_now()
    allowed = {"confirm": ["Reservation Requested"], "reject": ["Reservation Requested"], "no_show": ["Reservation Confirmed", "Expired"], "complete": ["Reservation Confirmed"]}
    if res["status"] not in allowed[payload.action]:
        raise HTTPException(409, "This action is not valid for the current reservation status.")

    if payload.action == "confirm":
        res["status"] = "Reservation Confirmed"
        res["expires_at"] = (now + timedelta(minutes=15)).isoformat()
    elif payload.action == "reject":
        res["status"] = "Rejected"
        inv_id = f"{res['pharmacy_id']}__{res['sku_id']}"
        store.set_doc(
            "inventory",
            inv_id,
            {"pharmacy_id": res["pharmacy_id"], "sku_id": res["sku_id"], "status": "Out of Stock", "qty_band": "Out of Stock", "last_confirmed_at": now.isoformat(), "flagCount": 0, "reason": None},
        )
    elif payload.action == "no_show":
        res["status"] = "No-Show"
        res["commission_bdt"] = 0
    elif payload.action == "complete":
        if not payload.pickup_code or payload.pickup_code.strip() != res.get("pickup_code"):
            raise HTTPException(status_code=400, detail="4-digit pickup code mismatch. Cannot mark order COMPLETED.")
        res["status"] = "Completed"
        res["completed_at"] = now.isoformat()
        ph = store.get_doc("pharmacies", res["pharmacy_id"])
        if ph:
            ph["topVerified"] = True
            store.set_doc("pharmacies", res["pharmacy_id"], ph)

    saved = store.set_doc("reservations", reservation_id, res)
    return {**saved, "pickup_code": None}


# ---------------------------------------------------------------------------
# 4. Auditor Hub APIs (One-Time Onboarding, Dispute Queue >=2 Flags, ৳150-৳300 Tasks)
# ---------------------------------------------------------------------------
@app.get("/api/auditor/dispute-queue")
def get_dispute_queue() -> List[Dict[str, Any]]:
    pharmacies = {p["id"]: p for p in store.list_docs("pharmacies")}
    inv = [compute_effective_inventory_status(r) for r in store.list_docs("inventory")]
    return [
        {"pharmacy": pharmacies[r["pharmacy_id"]], "record": r}
        for r in inv
        if r["pharmacy_id"] in pharmacies and int(pharmacies[r["pharmacy_id"]].get("flagCount", 0)) >= 2
    ]


@app.post("/api/auditor/audits")
def submit_audit(payload: AuditLogCreate, request: Request) -> Dict[str, Any]:
    if not store.get_doc("pharmacies", payload.pharmacy_id) or not store.get_doc("skus", payload.sku_id):
        raise HTTPException(404, "Invalid sample pharmacy or product.")
    sg = payload.safety_gate
    if not (sg.daylight_shift_verified and sg.supervisor_checkin_done and sg.owner_consent_confirmed and sg.zero_patient_rx_photos):
        raise HTTPException(status_code=403, detail="All 4 Daylight Safety Gate checks must be confirmed.")
    dhaka_hour = datetime.now(DHAKA_TZ).hour
    if not payload.demo_bypass_daylight and not (6 <= dhaka_hour < 19):
        raise HTTPException(status_code=403, detail="Audits are strictly restricted to daylight hours (6:00 AM – 7:00 PM Bangladesh time).")

    now_iso = iso_now()
    audit_doc = store.set_doc(
        "audit_logs",
        f"aud-{uuid.uuid4().hex[:10]}",
        {
            "auditor_id": request.state.session["user_id"],
            "pharmacy_id": payload.pharmacy_id,
            "sku_id": payload.sku_id,
            "audit_type": payload.audit_type,
            "qty_band": payload.qty_band,
            "safety_gate": sg.model_dump(),
            "logged_at": now_iso,
        },
    )

    new_status = "Out of Stock" if payload.qty_band == "Out of Stock" else "Confirmed In Stock"
    store.set_doc(
        "inventory",
        f"{payload.pharmacy_id}__{payload.sku_id}",
        {"pharmacy_id": payload.pharmacy_id, "sku_id": payload.sku_id, "status": new_status, "qty_band": payload.qty_band, "last_confirmed_at": now_iso, "flagCount": 0, "reason": None},
    )
    ph = store.get_doc("pharmacies", payload.pharmacy_id)
    if ph:
        ph["flagCount"] = 0
        store.set_doc("pharmacies", payload.pharmacy_id, ph)

    return {"audit_log": audit_doc, "inventory_status": new_status}


@app.get("/api/auditor/payouts")
def list_auditor_payouts() -> List[Dict[str, Any]]:
    return store.list_docs("auditor_payouts")


@app.post("/api/auditor/payouts/claim")
def claim_task_payout(payload: AuditorPayoutClaim, request: Request) -> Dict[str, Any]:
    return store.set_doc(
        "auditor_payouts",
        f"pay-{uuid.uuid4().hex[:8]}",
        {
            "auditor_id": request.state.session["user_id"],
            "auditor_name": "Demo Auditor",
            "task_type": payload.task_type,
            "amount_bdt": payload.amount_bdt,
            "note": "Sample payout claim only",
            "status": "submitted",
            "created_at": iso_now(),
        },
    )


@app.get("/api/auditor/applications")
def list_applications() -> List[Dict[str, Any]]:
    return store.list_docs("auditor_applications")


@app.post("/api/auditor/applications")
def submit_application(payload: AuditorApplicationCreate) -> Dict[str, Any]:
    doc = {"full_name": "Sample Applicant", "phone": "DEMO", "preferred_area": "Demo zone"}
    doc["status"] = "under_review"
    doc["created_at"] = iso_now()
    return store.set_doc("auditor_applications", f"app-{uuid.uuid4().hex[:8]}", doc)


# ---------------------------------------------------------------------------
# 5. Khuji AI Shopping Assistant (Which Pharmacy, Where, How to Go + Guardrails)
# ---------------------------------------------------------------------------
EMERGENCY_PATTERN = re.compile(r"(chest pain|can'?t breathe|breathing|unconscious|stroke|bleeding|বুকে ব্যথা|শ্বাসকষ্ট|অজ্ঞান)", re.I)
SYMPTOM_RX_PATTERN = re.compile(r"(what medicine for|which antibiotic|suggest medicine|prescribe|fever medicine|কোন ওষুধ খাব|অ্যান্টিবায়োটিক)", re.I)


@app.post("/api/ai/chat")
def khuji_ai_shopping_assistant(payload: ChatRequest):
    # In this prototype we only answer exact catalogue names/IDs, not symptoms or free-form clinical questions.
    msg = payload.message.strip().lower()
    if len(msg) > 180 or EMERGENCY_PATTERN.search(msg) or SYMPTOM_RX_PATTERN.search(msg):
        return {"reply": "I cannot provide medical advice. For medical concerns, consult a qualified medical professional. For demo stock, use the catalogue.", "guardrail": "catalogue_only", "demo_only": True}
    skus = store.list_docs("skus")
    matches = [sku for sku in skus if msg in {sku["id"].lower(), f"{sku['brand']} {sku['strength']}".lower(), f"{sku['brand']} {sku['strength']} {sku['form']}".lower()}]
    if not matches:
        # Support a shopping question containing an exact catalogue label, without passing raw text to the AI provider.
        candidates = []
        for sku in skus:
            aliases = [sku["id"].lower(), f"{sku['brand']} {sku['strength']}".lower()] + [a.lower() for a in sku.get("aliases", []) if any(ch.isdigit() for ch in a)]
            if any(re.search(r"(?<!\w)" + re.escape(alias) + r"(?!\w)", msg) for alias in aliases):
                candidates.append(sku)
        matches = candidates
    if len(matches) != 1:
        return {"reply": "Choose an exact medicine product from the demo catalogue. I only help with sample stock and pharmacy locations; I cannot diagnose, prescribe, or recommend medicines.", "guardrail": "catalogue_only", "demo_only": True}
    sku = matches[0]
    rows = [compute_effective_inventory_status(r) for r in store.list_docs("inventory", sku_id=sku["id"])]
    confirmed = [r for r in rows if r["status"] == "Confirmed In Stock"]
    if not confirmed:
        return {"reply": "No sample pharmacies currently have confirmed stock for this product. You can submit a demo stock request.", "guardrail": "no_confirmed_stock", "demo_only": True}
    options = []
    for r in confirmed:
        ph = store.get_doc("pharmacies", r["pharmacy_id"])
        if ph:
            options.append((haversine_km(payload.lat, payload.lng, ph["lat"], ph["lng"]), ph))
    if not options:
        return {"reply": "No sample locations found.", "demo_only": True}
    distance, ph = min(options, key=lambda x: x[0])
    route = {"pharmacy_id": ph["id"], "pharmacy_name": ph["name"], "area": ph["area"], "lat": ph["lat"], "lng": ph["lng"], "distance_km": distance, "status": "Confirmed In Stock (sample data)"}
    reply = f"DEMO ONLY: {ph['name']} has sample stock for {sku['brand']} {sku['strength']}. View its illustrative map marker. This is not real pharmacy availability."
    api_key = os.getenv("GEMINI_API_KEY", "")
    model = os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite")
    if api_key and genai is not None:
        try:
            # Only synthetic inventory details; never send user query, identity, GPS or medical history.
            prompt = ("Write one short non-medical shopping status description in " + ("Bangla" if payload.lang == "bn" else "English") +
                      ". Clearly label this as a fictional demonstration, not actual pharmacy availability. " +
                      "No medical advice, doses, directions, prices, or recommendation to buy. " +
                      f"Sample location {ph['name']}; catalogue product {sku['brand']} {sku['strength']} {sku['form']}; sample status confirmed.")
            result = genai.Client(api_key=api_key).models.generate_content(model=model, contents=prompt)
            if result.text:
                return {"reply": "DEMO ONLY — " + result.text, "guardrail": "gemini_demo", "route_guide": route, "demo_only": True}
        except Exception:
            pass
    return {"reply": reply, "guardrail": "deterministic_fallback", "route_guide": route, "demo_only": True}

# ---------------------------------------------------------------------------
# Optional post-build AI assistance: support routing + seller insight ordering.
# Existing stock search, reservations, and seller demand scoring stay unchanged.
# ---------------------------------------------------------------------------
class HelpRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=280)
    lang: Literal["en", "bn"] = "en"
    smart_help: bool = False

# Facts are written and controlled by the application, not by the language model.
HELP_TOPICS = {
    "voice": ("Choose বাংলা or English next to the medicine search, tap Voice search, allow your microphone and say only the sample product name. No Gemini call is used for normal search.",
              "সার্চের পাশে বাংলা বা English বেছে Voice search চাপুন। মাইক্রোফোনের অনুমতি দিয়ে শুধু নমুনা পণ্যের নাম বলুন। সাধারণ সার্চে Gemini ব্যবহার হয় না।",
              "search"),
    "search": ("Enter the exact sample product name or SKU in Find medicines. If several results appear, select the intended strength and dosage form. Normal search uses the database, not Gemini.",
               "Find medicines-এ সঠিক নমুনা পণ্যের নাম বা SKU লিখুন। একাধিক ফলাফল এলে সঠিক শক্তি ও ধরন বেছে নিন। সাধারণ সার্চ ডেটাবেস ব্যবহার করে।",
               "search"),
    "reservation": ("Find a confirmed sample stock result and select Request 15-min hold. The seller confirms or rejects it. This is a fictional demo hold, not a real medicine purchase.",
                    "নিশ্চিত নমুনা স্টক থেকে Request 15-min hold চাপুন। বিক্রেতা অনুরোধ নিশ্চিত বা বাতিল করতে পারবেন। এটি বাস্তব কেনাকাটা নয়।",
                    "search"),
    "request": ("Open Request medicine stock, choose the sample product, quantity, urgency and area, then submit. This updates the demo demand score; it does not notify a real pharmacy.",
                "Request medicine stock-এ নমুনা পণ্য, পরিমাণ, জরুরিতা ও এলাকা বেছে জমা দিন। এটি ডেমো চাহিদা স্কোর আপডেট করে, বাস্তব ফার্মেসিতে বার্তা পাঠায় না।",
                "request"),
    "pickup": ("After the seller confirms, refresh My reservations. A sample pickup code appears there; the seller uses it to complete the demo hold. Do not share actual personal information.",
               "বিক্রেতা নিশ্চিত করলে My reservations রিফ্রেশ করুন। সেখানে নমুনা পিকআপ কোড দেখা যাবে; বিক্রেতা সেটি দিয়ে ডেমো হোল্ড সম্পন্ন করবেন।",
               "reservations"),
    "status": ("Green means Confirmed In Stock, orange means Unconfirmed and red means Out of Stock. These are fictional inventory records, not real stock or pharmacy verification.",
               "সবুজ মানে নিশ্চিত স্টক, কমলা মানে অনিশ্চিত এবং লাল মানে স্টক নেই। সব তথ্য কাল্পনিক ডেমো রেকর্ড।",
               "search"),
    "report": ("Select Report wrong stock beside a sample result. Repeated reports contribute to the demo auditor dispute workflow.",
               "নমুনা ফলাফলের পাশে Report wrong stock চাপুন। একাধিক রিপোর্ট ডেমো অডিটরের পর্যালোচনায় যায়।",
               "search"),
    "map": ("Use the pharmacy map and Map button on an individual result. My location updates distance locally in the browser. These are illustrative locations; do not navigate to them for real stock.",
            "নমুনা ফলাফলের Map বাটন ব্যবহার করুন। My location ব্রাউজারে স্থানীয়ভাবে দূরত্ব হালনাগাদ করে। এগুলো বাস্তব ফার্মেসির অবস্থান নয়।",
            "map"),
    "privacy": ("The competition prototype uses sample data. Do not enter names, phone numbers, prescriptions, medical histories or other personal information. The demo key must be kept private.",
                "প্রতিযোগিতার প্রোটোটাইপে নমুনা তথ্য ব্যবহৃত হয়। নাম, ফোন, প্রেসক্রিপশন বা ব্যক্তিগত তথ্য লিখবেন না। ডেমো কী গোপন রাখুন।",
                None),
}
HELP_WORDS = {
    "voice": ("voice","microphone","speak","speech","mic","ভয়েস","ভয়েস","মাইক্রোফোন","বলতে"),
    "search": ("search","find","catalogue","catalog","খুঁজ","সার্চ","ক্যাটালগ"),
    "reservation": ("reserve","reservation","hold","book","রিজার্ভ","বুক","হোল্ড"),
    "request": ("request stock","stock request","unavailable","request","restock","স্টক অনুরোধ","অনুরোধ","পাওয়া যায় না","পাওয়া যায় না"),
    "pickup": ("pickup","pick up","code","collect","পিকআপ","কোড","সংগ্রহ"),
    "status": ("confirmed","unconfirmed","out of stock","status","green","orange","red","স্ট্যাটাস","নিশ্চিত","অনিশ্চিত","সবুজ","কমলা","লাল"),
    "report": ("report","wrong stock","incorrect","complaint","রিপোর্ট","ভুল"),
    "map": ("map","location","distance","gps","directions","লোকেশন","মানচিত্র","দূরত্ব"),
    "privacy": ("privacy","personal","data","password","secret","গোপন","ব্যক্তিগত"),
}
# Safe keyword evidence only, no original user question or arbitrary text to Gemini.
# Cache creative routing for repeated safe topic combinations, not chats or personal data.
_ASSIST_CACHE = {}
_ASSIST_LOCK = threading.Lock()
_ASSIST_LAST_CALL = {}
_ASSIST_BUSY = set()
def _gemini_choice(prompt, valid, *, cache_key, rate_key, ttl=600):
    now = utc_now().timestamp()
    with _ASSIST_LOCK:
        cached = _ASSIST_CACHE.get(cache_key)
        if cached and cached[0]>now:
            return cached[1], "gemini_cached"
        if rate_key in _ASSIST_BUSY or now-_ASSIST_LAST_CALL.get(rate_key,0)<30:
            return None,"local_fallback"
        if not os.getenv("GEMINI_API_KEY") or genai is None:
            return None,"local_fallback"
        _ASSIST_BUSY.add(rate_key)
        _ASSIST_LAST_CALL[rate_key]=now
    try:
        result = genai.Client(api_key=os.getenv("GEMINI_API_KEY")).models.generate_content(
            model=os.getenv("GEMINI_MODEL","gemini-3.1-flash-lite"),contents=prompt)
        text = (result.text or "").strip().lower()
        if text in valid:
            with _ASSIST_LOCK:
                if len(_ASSIST_CACHE)>=100:
                    _ASSIST_CACHE.clear()
                _ASSIST_CACHE[cache_key]=(now+ttl,text)
            return text,"gemini"
    except Exception:
        pass
    finally:
        with _ASSIST_LOCK:
            _ASSIST_BUSY.discard(rate_key)
    return None,"local_fallback"

@app.post("/api/ai/help")
def customer_help(payload: HelpRequest):
    raw=payload.message.strip()
    msg=re.sub(r"[^\w\u0980-\u09ff]+"," ",raw.lower()).strip()
    bn=payload.lang=="bn" or bool(re.search(r"[\u0980-\u09ff]",raw))
    def result(en,bd,source="local_help",topic=None,action=None):
        return {"reply":bd if bn else en,"source":source,"topic":topic,"action":action,"demo_only":True}
    clinical = re.search(r"(dose|dosage|side effect|pregnan|diagnos|prescrib|symptom|fever|headache|pain|medicine should|which medicine|what medicine|(?:can|should) i take|treatment|জ্বর|ব্যথা|ডোজ|খাব|চিকিৎসা|গর্ভ|পার্শ্বপ্রতিক্রিয়া)",msg,re.I)
    if clinical or EMERGENCY_PATTERN.search(raw) or SYMPTOM_RX_PATTERN.search(raw):
        return result("I can explain how to use this demo, but cannot give medical advice. Talk to a qualified medical professional about health concerns.",
                      "আমি ডেমো অ্যাপ ব্যবহার সম্পর্কে সাহায্য করি, চিকিৎসা পরামর্শ দিতে পারি না। স্বাস্থ্য সমস্যায় যোগ্য চিকিৎসকের পরামর্শ নিন।","safety")
    if msg in {"hi","hello","hey","help","হাই","হ্যালো","সালাম","আসসালামু আলাইকুম"}:
        return result("Hello! Ask about voice search, reservations, stock requests, pickup codes, stock status, reporting or the map.","হ্যালো! ভয়েস সার্চ, রিজার্ভেশন, স্টক অনুরোধ, পিকআপ কোড, স্টক স্ট্যাটাস, রিপোর্ট বা মানচিত্র সম্পর্কে জিজ্ঞাসা করুন।")
    hits={}
    for topic,words in HELP_WORDS.items():
        matching=[w for w in words if (" "+w+" ") in (" "+msg+" ") or (re.search(r"[\u0980-\u09ff]",w) and w in msg)]
        if matching:hits[topic]=sum(2 if " " in w else 1 for w in matching)
    if not hits:
        return result("I can help with the app's features, not general questions. Choose a topic below or rephrase without personal or medical details.",
                      "আমি অ্যাপের ব্যবহার সম্পর্কে সাহায্য করি। নিচ থেকে বিষয় বেছে নিন বা ব্যক্তিগত ও চিকিৎসা তথ্য ছাড়া প্রশ্ন করুন।")
    ordered=sorted(hits,key=lambda k:(-hits[k],list(HELP_TOPICS).index(k)))
    topic=ordered[0]
    source="local_help"
    # Common/clear answers never need AI. Only optional ambiguous help requests
    # use sanitized topic names, not the query itself.
    if payload.smart_help and len(ordered)>1 and hits[ordered[0]]==hits[ordered[1]]:
        evidence=", ".join(f"{name}:{hits[name]}" for name in ordered)
        prompt=("Classify an ambiguous fictional app-support question using safe keyword counts. "
                "Choose exactly one topic identifier from these options; return only the identifier. "
                "Options and keyword counts: "+evidence+". Prioritize pickup over reservation when pickup is mentioned, and report over status when reporting is mentioned.")
        chosen,source=_gemini_choice(prompt,set(ordered),cache_key=("help",tuple(sorted(hits.items()))),rate_key="help")
        if chosen:topic=chosen
        else:source="local_help"
    en,bd,action=HELP_TOPICS[topic]
    return result(en,bd,source,topic,action)

@app.post("/api/seller/{pharmacy_id}/ai-insights")
def seller_ai_insights(pharmacy_id:str):
    if not store.get_doc("pharmacies",pharmacy_id):
        raise HTTPException(404,"Sample pharmacy not found.")
    data=get_seller_restock_alerts(pharmacy_id)
    rows=data.get("ai_restock_alerts",[])
    alerts=data.get("automated_notifications",[])
    if not rows:
        return {"source":"local_fallback","insights":[],"demo_only":True}
    # Only existing aggregate signals are used. No customer identifiers or raw searches.
    # Gemini chooses which existing dimension to emphasize. The actual facts and
    # quantities are rendered from the demand algorithm, not generated by Gemini.
    top=rows[0]
    highest_frequency=max(rows,key=lambda r:r["breakdown"]["frequency"])
    highest_gap=max(rows,key=lambda r:r["breakdown"]["local_stockout_gap"])
    facts={
        "priority": {"title":"Highest restock priority","text":f"{top['medicine']} has priority score {top['priority_score']}. The sample algorithm estimates {top['recommended_reorder_packs']} packs for illustrative replenishment."},
        "frequency": {"title":"Strongest demand signal","text":f"{highest_frequency['medicine']} has the highest frequency/request signal among these results ({highest_frequency['breakdown']['frequency']})."},
        "gap": {"title":"Largest stockout gap","text":f"{highest_gap['medicine']} has the largest sample network stockout gap ({highest_gap['breakdown']['local_stockout_gap']}/10)."},
    }
    if alerts:
        facts["local"]={"title":"Check your store first","text":f"{len(alerts)} high-demand sample products at this shop have low, missing or unconfirmed stock. Review the existing alerts before ordering."}
    # Only numeric evidence and valid insight IDs go to the model.
    snapshot=[{"rank":i+1,"priority":r["priority_score"],"frequency":r["breakdown"]["frequency"],
               "trend_counter":r["breakdown"]["trend_48h"],"stockout_gap":r["breakdown"]["local_stockout_gap"]} for i,r in enumerate(rows)]
    evidence=json.dumps({"ranked_sample_signals":snapshot,"local_alert_count":len(alerts)},sort_keys=True)
    prompt=("Choose the most useful starting insight for a fictional pharmacy stock dashboard. "
            "No medical advice or order execution. Return exactly one of "+", ".join(facts)+
            ". Use priority for top score, frequency for demand concentration, gap for network shortages, local for urgent shop-specific alerts. Data: "+evidence)
    chosen,source=_gemini_choice(prompt,set(facts),cache_key=("seller",pharmacy_id,hashlib.sha256(evidence.encode()).hexdigest()),rate_key="seller:"+pharmacy_id)
    chosen=chosen or ("local" if alerts else "priority")
    order=[chosen]+[x for x in facts if x!=chosen]
    return {"source":source,"insights":[facts[x] for x in order],"demo_only":True,
            "method":"existing weighted demand algorithm; optional Gemini prioritization of verified sample insights"}

@app.post("/api/cron/expire")
def run_expiry_sweep() -> Dict[str, Any]:
    stale_count = 0
    for r in store.list_docs("inventory"):
        eff = compute_effective_inventory_status(r)
        if eff["status"] != r.get("status"):
            store.set_doc("inventory", r["id"], eff)
            stale_count += 1
    expired_holds = 0
    for res in store.list_docs("reservations"):
        before = res.get("status")
        after = compute_effective_reservation(res).get("status")
        if before != after:
            expired_holds += 1
    return {"stale_24h_reverted": stale_count, "expired_15m_holds": expired_holds, "ran_at": iso_now()}
