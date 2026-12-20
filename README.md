# OushodhKhuji — Aethermind 2026

An AI-assisted medicine discovery, stock verification
and reservation platform designed for Bangladesh.

Medical & Healthcare Track | UN SDG Target 3.8

## Live Application

- Website: https://oushodhkhuji.vercel.app/
- Working prototype: https://oushodhkhuji.vercel.app/live.html
- Backend API: https://oushodhkhuji-api.onrender.com
- API documentation: https://oushodhkhuji-api.onrender.com/docs

## Implemented Features

### Customer
- Medicine search using English and Bangla aliases, with spelling-tolerant "did you mean" suggestions
- Location-based pharmacy discovery
- Interactive pharmacy map
- Stock availability tracking
- Medicine stock requests
- 15-minute reservation workflow
- Gemini-powered catalogue assistant

### Pharmacy
- Inventory management
- Reservation confirmation
- Pickup code verification
- Demand-based restock alerts
- Trending medicine analytics

### Auditor
- Stock dispute management
- Stock verification workflow
- Audit activity records
- Simulated auditor applications and payouts

## Technology Stack

- Frontend: HTML, CSS, JavaScript
- Backend: Python, FastAPI and Uvicorn
- Database: Firebase Cloud Firestore
- AI: Google Gemini
- Maps: Leaflet and OpenStreetMap
- Search matching: rapidfuzz (open-source library)
- Frontend hosting: Vercel
- Backend hosting: Render
- Version control: GitHub

## Dataset

The prototype contains:
- 50 sample medicine SKUs
- 10 fictional pharmacy locations
- 500 initial inventory records

All pharmacy identities, availability records,
reservations and transactions are demonstration data.

The prototype does not provide medical advice,
prescriptions, actual medicine sales or verified
real-world pharmacy availability.

## Repository Structure

- index.html: Original frontend mockup and live link
- live.html: Backend-connected application
- backend/: FastAPI backend and dataset
- backend/medicine_ai.py: Rule-based fuzzy medicine-name matching used by search (rapidfuzz)
- LICENSE: MIT licence

## AI Usage Disclosure

- Claude (Anthropic): Assistance with drafting the
  original frontend mockup and with the medicine-name
  fuzzy-matching module (backend/medicine_ai.py),
  including its tests.
- ChatGPT (OpenAI): Assistance with backend development,
  frontend integration, deployment, debugging and
  technical documentation.
- Google Gemini: Runtime AI assistant for the
  demonstration medicine catalogue.

## Development History

The original Round 1 static frontend is preserved
separately from the backend-connected application.

Functional backend, database and AI integration were
developed during the competition build phase.

Development history is available through GitHub commits.

## Security

The demonstration uses access-controlled sessions.
API keys and Firebase credentials are stored in
server-side environment variables and must not be
committed to the public repository.

## Licence

MIT. See LICENSE.
