# VESTRA AI

VESTRA AI is a premium fashion-tech foundation for HackTheFashion Global '26. It combines an editorial frontend with a small FastAPI + SQLite backend, ready for a future Clothsy AI Virtual Try-On integration.

## Project structure

```text
VESTRA-AI/
├── backend/
│   ├── __init__.py
│   ├── database.py
│   ├── main.py
│   └── requirements.txt
├── frontend/
│   ├── app.js
│   ├── index.html
│   └── styles.css
├── assets/
│   └── README.md
├── .gitignore
└── README.md
```

## Run locally

1. Create and activate a virtual environment:

   ```bash
   python -m venv .venv
   # macOS/Linux
   source .venv/bin/activate
   # Windows PowerShell
   .venv\Scripts\Activate.ps1
   ```

2. Install the backend dependencies:

   ```bash
   pip install -r backend/requirements.txt
   ```

3. Ensure the root `.env` contains the already-configured `CLOTHSY_API_KEY`, then start the application from the repository root:

   ```bash
   .\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
   ```

4. Open http://127.0.0.1:8000.

The backend serves the frontend and exposes `/api/health`, `/api/wardrobe`, the validated `/api/try-on` boundary, and the rule-based stylist endpoints `/api/stylist/recommendations` and `/api/stylist/favorites`.

Virtual Try-On now has a server-only Clothsy adapter in `backend/services/clothsy.py`. It follows Clothsy's documented REST flow: upload the adult photo and garment to `POST /api/v1/images`, start `POST /api/v1/tryons` with the returned image IDs, `consent: true`, a garment title, and an idempotency key, then poll `GET /api/v1/tryons/{id}` until a `resultUrl` is returned. The API key is read from `.env` and is never sent to frontend JavaScript. Without `CLOTHSY_API_KEY`, the endpoint returns a clear configuration response without making a provider request.

The AI Stylist uses only real SQLite wardrobe rows. It ranks combinations by occasion, style preference, and colour palette, and returns a useful setup message when the archive cannot form a complete look.

The application uses Clothsy's documented API base URL internally; no `CLOTHSY_API_URL` setting is required. Keep `CLOTHSY_API_KEY` in the root `.env` or server environment only. The key is never sent to frontend JavaScript.

## Try-On access protection

The local demonstration is trusted only when both the request peer and URL host are loopback addresses (`localhost`, `127.0.0.1`, or `::1`) and no proxy-forwarding headers are present. Leave `VESTRA_TRYON_TOKEN` unset for the local browser demo.

For non-local access, configure `VESTRA_TRYON_TOKEN` in the backend process environment with a long random value. Non-local `/api/try-on` requests must send it as `Authorization: Bearer <token>`. Never add the token to frontend source or commit it; a hosted frontend should use a trusted same-origin proxy to attach the header server-side. If a token is configured, it is required for local requests too.

The backend permits up to five try-on submissions per source IP in ten minutes. This limit is in-memory and applies per backend process; use a shared limiter at the proxy if running multiple workers or instances. A complete Clothsy workflow has a 240-second overall deadline. An ambiguous timeout during try-on creation is not automatically retried, to avoid starting a duplicate generation.

To run the local demo from the project root:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
```

Run the automated tests and JavaScript syntax check from the project root:

```powershell
.\.venv\Scripts\python.exe -m unittest discover
node --check frontend\app.js
```

## Next foundation milestones

- Add authentication and user-scoped wardrobe records.
- Define the Clothsy integration contract behind a backend service boundary.
- Add upload validation and secure object storage before connecting a provider.
- Add automated API and browser tests.
