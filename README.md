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

For the hosted, same-origin VESTRA frontend, the backend accepts a /api/try-on request when the browser's Origin matches the configured public origin. On Render, the app uses Render's RENDER_EXTERNAL_URL (or RENDER_EXTERNAL_HOSTNAME) rather than the internal HTTP URL behind Render's TLS-terminating proxy. Set VESTRA_PUBLIC_ORIGIN to an exact origin such as https://your-custom-domain.example when using a custom domain. This lets the browser use the try-on form without receiving VESTRA_TRYON_TOKEN. The token and CLOTHSY_API_KEY remain server-side. Local loopback demonstrations can leave VESTRA_TRYON_TOKEN unset.

**Security note:** exact-Origin validation is a browser same-origin/CSRF boundary, not user authentication. A non-browser client can forge an Origin header, so this public demo endpoint should be treated as publicly callable. Do not regard the static token as protection against automated abuse once same-origin browser access is enabled. The backend retains a basic limit of five try-on submissions per source IP in ten minutes, but it is in-memory and per process; a production launch should add a shared rate limiter and real user/session authentication or an edge challenge before exposing paid image-generation capacity.

Never add VESTRA_TRYON_TOKEN or CLOTHSY_API_KEY to frontend source or commit either secret. If you need a private API client, non-same-origin requests can continue using Authorization: Bearer <token>.

A complete Clothsy workflow has a 240-second overall deadline. An ambiguous timeout during try-on creation is not automatically retried, to avoid starting a duplicate generation.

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
