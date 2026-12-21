# OushodhKhuji — Aethermind 2026

OushodhKhuji (ঔষধখুঁজি) is an AI-assisted medicine
discovery, stock verification, reservation and pharmacy
inventory intelligence platform designed for Bangladesh.

Medical & Healthcare Track | UN SDG Target 3.8

## Live Application

- Website: https://oushodhkhuji.vercel.app/
- Working prototype: https://oushodhkhuji.vercel.app/live.html
- Backend API: https://oushodhkhuji-api.onrender.com
- API documentation: https://oushodhkhuji-api.onrender.com/docs
- Health check: https://oushodhkhuji-api.onrender.com/health

## Implemented Features

### Customer
- English and Bangla medicine search
- Fuzzy medicine-name matching
- Voice-assisted medicine search
- GPS-based pharmacy discovery
- Interactive pharmacy map
- Medicine stock availability tracking
- Late-night pharmacy filtering
- Medicine stock requests
- 15-minute reservation workflow
- Pickup code verification
- Incorrect stock reporting
- AI-assisted platform guidance
- Voice input and spoken responses on supported browsers

### Pharmacy / Seller
- Inventory management
- Stock status updates
- Reservation confirmation
- Pickup code verification
- Trending medicine analytics
- Medicine demand scoring
- Data-driven restocking suggestions
- Gemini-assisted inventory insights

### Auditor
- Stock dispute management
- Stock verification workflow
- Audit activity records
- Simulated auditor applications and payouts

## Artificial Intelligence

OushodhKhuji uses a hybrid approach to minimise
AI API consumption while maintaining functionality.

### Customer AI Assistant

Kh uji AI helps customers understand and navigate
the platform, including searching, reservations,
stock requests and stock verification.

Common questions are handled through predefined
responses. Optional Gemini-assisted routing helps
classify ambiguous support questions.

Regular medicine searches do not require Gemini.

### Seller AI Intelligence

The seller dashboard analyses medicine demand
using search frequency, customer stock requests,
trending activity and sample stockout gaps.

The system generates demand scores and illustrative
restocking suggestions. Gemini helps prioritise
and explain aggregate inventory insights.

This is a demand-scoring system, not a trained
predictive forecasting model.

### Cost Optimisation

- Local fuzzy matching for medicine searches
- Rule-based responses for common customer questions
- Gemini calls only when explicitly needed
- Caching of repeated seller insights
- API rate limiting
- Local fallback when Gemini is unavailable

## System Architecture

Customer / Seller / Auditor
        |
HTML, CSS and JavaScript (Vercel)
        |
FastAPI Backend (Render)
        |
Firebase Cloud Firestore
        |
Demand Analytics and Gemini Integration

## Technology Stack

- Frontend: HTML, CSS, JavaScript
- Backend: Python, FastAPI, Uvicorn
- Database: Firebase Cloud Firestore
- Generative AI: Google Gemini
- Fuzzy Matching: RapidFuzz
- Voice: Web Speech API
- Maps: Leaflet and OpenStreetMap
- Frontend Hosting: Vercel
- Backend Hosting: Render
- Version Control: GitHub

## Dataset

The prototype contains:

- 50 sample medicine SKUs
- 10 fictional pharmacy locations
- 500 initial inventory records

All pharmacy identities, availability records,
reservations and transactions are demonstration data.

## Repository Structure

- index.html: Original frontend and live application link
- live.html: Backend-connected application
- backend/main.py: FastAPI backend
- backend/medicine_ai.py: Fuzzy medicine-name matching
- backend/data/: Sample medicine dataset
- backend/requirements.txt: Python dependencies
- backend/test_medicine_ai.py: Medicine matching tests
- backend/test_ai_assistance.py: AI assistance tests
- backend/smoke_test.py: Backend smoke tests
- backend/README_DEPLOY.md: Deployment documentation
- LICENSE: MIT licence

## AI Usage Disclosure

- Claude (Anthropic): Assistance with the original frontend
  mockup, fuzzy-matching module and associated tests.
- ChatGPT (OpenAI): Assistance with backend development,
  frontend integration, AI workflows, deployment,
  debugging and technical documentation.
- Google Gemini: Runtime AI-assisted customer support
  routing and seller inventory intelligence.

## Development History

The original Round 1 static frontend is preserved
separately from the backend-connected application.

Core backend development took place during the
competition build phase.

Additional role-specific AI and voice functionality
was integrated on December 21, 2026, with organizer
approval.

Development history is available through GitHub commits.

## Security and Privacy

The demonstration uses access-controlled sessions.

Firebase credentials and API keys are stored in
server-side environment variables.

AI requests are designed to avoid sending personal
information, raw customer questions or GPS coordinates
to Gemini.

Browser voice recognition may use an external
speech-processing service.

## Prototype Limitations

OushodhKhuji is a competition prototype.

It does not provide medical advice, diagnoses,
prescriptions, actual medicine sales or verified
real-world pharmacy availability.

Inventory intelligence is based on demonstration
data and does not represent validated market forecasts.

## Licence

MIT. See LICENSE.
