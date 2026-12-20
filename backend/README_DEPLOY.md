# OushodhKhuji team demonstration — free Render + Firebase

This is a **private prototype** using synthetic pharmacy locations, medicines and stock. Do not use real customer, patient, prescription, phone, licence or payment data. Do not present any status as genuine. This is not production authentication or a medical-advice app.

## 1. Create a Firebase project

Use https://console.firebase.google.com/; create a project under the Spark plan. Disable Analytics if you prefer. In Build > Firestore Database, choose Create database, Standard edition, default database, regional Mumbai (asia-south1), and production mode (locked default rules). Location is permanent for that database. Do not upgrade billing.

In Project Settings > Service accounts, obtain the Firebase Admin SDK JSON key. Protect that file: never upload it to GitHub, Vercel frontend, chat or email. Use it only in Render's server-side environment variable.

## 2. GitHub

Create a separate private backend repository. Upload the extracted package files, including the data/ folder. Do not upload any secret files, service-account JSON, or local database.

## 3. Render

Create a New Web Service from that repo, choose Python, Free instance.
Build command: pip install -r requirements.txt
Start command: uvicorn main:app --host 0.0.0.0 --port $PORT
Health path: /health

Add these secret environment variables in the Render dashboard:

- USE_FIRESTORE = true
- FIREBASE_SERVICE_ACCOUNT_JSON = complete contents of your Firebase service account JSON (never in source)
- DEMO_ACCESS_KEY = a long randomly generated secret (at least 20 characters; share only with authorised demo teammates).
- GEMINI_API_KEY = optional eligible AI Studio API key; never put in browser or GitHub
- GEMINI_MODEL = gemini-3.1-flash-lite (or a currently supported free model).
- ALLOWED_ORIGINS = https://oushodhkhuji.vercel.app plus the exact origin of your test deployment if needed, separated by commas.

The first server startup seeds 50 sample products, 10 clearly marked sample pharmacy records and 500 sample inventory entries in Firestore. Seed is not an external endpoint. The backend intentionally fails instead of silently using SQLite if Firestore credentials are not configured.

## 4. Test

Open the Render service URL /health. Expect status=ok, storage_mode=firestore, demo_only=true. /docs lists the APIs. Select Authorize and enter your DEMO_ACCESS_KEY as DemoAccessKey. POST /api/auth/demo-login with role customer, seller or auditor. Use its returned token as DemoRoleSession when testing role-specific operations. You can intentionally switch demo roles, not suitable for real identities.

GET /api/demo/bootstrap returns the catalogue, sample pharmacy markers and inventory. POST /api/ai/chat with {"message":"napa-500"} tests the shopping response. It only sends synthetic non-personal catalogue data to Gemini and falls back to a deterministic stock description if AI is unavailable. Health shows configuration, not a proof of live Gemini success.

No scheduler is required for the demonstration: searches and reservation reads calculate expiry. Do not expose or automatically call the expiry endpoint from a public third-party service.

## 5. Frontend

The original frontend requires a real API integration, not just adding the URL. It should ask authorised testers for the team demo key at runtime and hold the role-specific session token temporarily. Do NOT embed either the server key or a demo secret in public JS. Do not replace the existing production Vercel deployment until the separate test deployment succeeds. The backend is API-only.

Local test mode: set USE_FIRESTORE=false, SQLITE_DB_PATH=:memory:, DEMO_ACCESS_KEY to a local dummy secret and run smoke_test.py after installing httpx. SQLite is not suitable for durable data on Render Free.

## Limitations

This prototype uses role tokens and a shared demo access gate, not verified user identity, real SMS or business authorisation. Sample sales/payouts are imaginary. Concurrent reservations and analytics are not designed for production usage, and the restock score is a simple weighted heuristic, not trained AI forecasting. Map coordinates and estimated distances are illustrative only. Sample catalogue fields, labels and pharmacy licences are not independently verified. The code was locally tested in SQLite mode; Firebase connection, free-tier service availability and live Gemini responses require testing after deployment.
