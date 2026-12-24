# VESTRA AI

VESTRA AI is a personal fashion platform that brings together a digital wardrobe, a rule-based personal stylist, an outfit composer, and Clothsy AI virtual try-on.

## Project structure

```text
VESTRA-AI/
├── backend/
│   ├── auth.py
│   ├── database.py
│   ├── main.py
│   ├── requirements.txt
│   └── services/
├── frontend/
│   ├── app.js
│   ├── index.html
│   └── styles.css
├── tests/
├── assets/
└── README.md
```

## How private accounts work

VESTRA uses Neon Managed Better Auth for email/password sign-up and sign-in. The browser talks to the auth service through the same-origin `/api/auth` proxy on VESTRA, so the session cookie remains first-party. The backend verifies Neon-issued EdDSA JWTs against the branch's JWKS endpoint before reading or changing private data.

Every wardrobe garment, saved outfit, and stylist favourite is scoped to the authenticated user's Neon Auth ID. The backend never accepts an owner ID from the browser. Requests without a valid account token receive HTTP 401, and one user's records are not returned or mutable by another user.

The account UI is available from the header. Try-on, wardrobe, stylist, and composer routes require sign-in. Sign-out clears the Neon Auth session.

## Run locally

1. Create and activate a virtual environment:

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

2. Install backend and frontend dependencies:

   ```powershell
   pip install -r backend/requirements.txt
   npm ci
   ```

3. Configure the backend environment. Copy `.env.example` to `.env`, then set:
   - `DATABASE_URL`: a PostgreSQL connection URL for the Neon branch used by this environment (omit it to use local SQLite for database-only unit tests).
   - `NEON_AUTH_BASE_URL`: the branch's Neon Auth base URL.
   - `NEON_AUTH_JWKS_URL`: the same branch's JWKS URL.
   - `CLOTHSY_API_KEY`: the server-side Clothsy credential for virtual try-on.
   - `VESTRA_LEGACY_OWNER_ID`: optional one-time migration setting described below.

   Keep all environment files and secret values out of Git and out of browser code.

4. Start the FastAPI backend in one terminal:

   ```powershell
   python -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
   ```

5. Start the Vite frontend in another terminal:

   ```powershell
   npm run dev -- --host 127.0.0.1
   ```

6. Open the Vite URL shown in the terminal (normally `http://127.0.0.1:5173`). Vite proxies `/api` requests to the local FastAPI server.

## Ready-made starter closet

Every new account receives a private starter collection the first time it opens the wardrobe, stylist, or composer:
- 12 editable sample garments covering tops, bottoms, a dress, outerwear, footwear, and accessories.
- 4 pre-saved complete outfits that appear in the Outfit Composer immediately.
- Bundled SVG illustrations, so the starter collection does not depend on third-party image hosts.

The starter kit is provisioned once per account in a single database transaction. A versioned owner marker prevents duplicates and prevents deleted sample items from silently returning. Each account receives its own records; one person's edits do not affect another person's starter closet. The pieces are clearly labelled as sample/demo inventory and should not be mistaken for items the user owns. Existing accounts that already have their own data are not overwritten with demo content.

## Existing shared wardrobe data

The old app stored records without an owner. The owner-column migration preserves those rows but deliberately leaves them unassigned, so they are not exposed to any newly registered account by default.

To transfer the old shared records to the intended first account:
1. Create that account and sign in.
2. Obtain that account's Neon Auth user ID from the trusted `neon_auth.users_sync` table or the Auth dashboard.
3. Set `VESTRA_LEGACY_OWNER_ID` to that exact ID on the backend, restart once so the migration assigns currently unowned garments, outfits, and favourites, then remove the variable.
4. Verify the records appear only in that account before inviting other users.

Do not guess the owner ID or assign old shared records to every new user. The migration must be performed once for the person who owns the existing shared archive.

## Virtual Try-On

The Clothsy adapter runs only on the backend. The API validates JPEG/PNG uploads and explicit adult consent before sending data to Clothsy. The provider key is never sent to frontend JavaScript. The hosted try-on endpoint is limited by the existing per-IP request limiter; this is only baseline abuse protection, not a complete production anti-abuse system.

Use only photographs of consenting adults for try-on. Do not upload a minor's photograph.

## Verification

Run the automated backend suite, frontend syntax check, and production build from the repository root:

```powershell
python -m unittest discover -v
node --check frontend\app.js
npm ci
npm run build
```

The test suite includes owner-isolation tests and checks that private API endpoints reject requests without a valid session. The GitHub Actions workflow runs these checks for pull requests.

## Deployment configuration

Before deploying the account-enabled version to Render, configure the production Neon branch's Managed Better Auth and set these backend environment variables in Render:
- `NEON_AUTH_BASE_URL`
- `NEON_AUTH_JWKS_URL`
- `DATABASE_URL` pointing at the same production Neon branch
- `CLOTHSY_API_KEY`

The production VESTRA origin must be added to Neon Auth's trusted domains. Use a separate Neon branch and separate Render preview environment for testing; do not point a production deployment at a preview branch. Use custom SMTP and enable email verification before opening public sign-ups at production scale.

For local development, add the exact Vite origin (including port) to the corresponding Neon Auth branch's trusted domains. The project uses the backend as a same-origin auth proxy to avoid third-party-cookie restrictions.

## Data and privacy notes

Account isolation applies to the database-backed wardrobe, outfit, and stylist-favourite features. Try-on images are processed by the configured provider under its terms; the frontend does not store uploaded photos as wardrobe records. Provide users with a privacy notice and a way to request account/data deletion before a broad public launch.
