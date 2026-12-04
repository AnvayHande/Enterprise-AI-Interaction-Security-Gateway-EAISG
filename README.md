# Enterprise AI Interaction Security Gateway (EAISG)

EAISG is a multi-agent gateway that sits between employees and public AI tools.
It inspects prompts and file uploads, scores the risk, applies governance
policy, and audits every decision. A browser extension enforces the decision
before a request leaves the browser; the dashboard lets administrators manage
policies, users, destinations, reviews and alerts.

## Project structure

*   **`frontend/`**: React + Vite governance dashboard.
*   **`backend/`**: FastAPI gateway and management API.
*   **`ai_engine/`**: Deterministic detectors, ML classification, risk aggregation, routing and sanitisation.
*   **`agents/`**: LangGraph multi-agent orchestration (optional; requires `OPENAI_API_KEY`).
*   **`file_processor/`**: File validation, ClamAV scanning and text extraction.
*   **`ml/`**: Model training, evaluation and transformer management.
*   **`policy_engine/`**: Policy evaluation, versioning and conflict detection.
*   **`database/`**: SQLAlchemy models, configuration and Alembic migrations.
*   **`security/`**: Password hashing, JWT issuance and RBAC dependencies.
*   **`tests/`**: Backend unit and integration tests.
*   **`datasets/`**: Data for training and evaluating ML models.
*   **`scripts/`**: Seeding and maintenance utilities.
*   **`docs/`**: Architecture notes and ADRs.
*   **`docker/`**: Container definitions and compose files.
*   **`extension/`**: Chrome MV3 browser extension that enforces gateway decisions.

See `implementation.md` for the build plan and `learn.md` for the development
journal.

## Quick start (local development)

### 1. Backend

```bash
python -m venv venv
venv\Scripts\activate            # Windows
# source venv/bin/activate       # macOS / Linux

pip install -r requirements.txt
copy .env.example .env           # cp .env.example .env on macOS/Linux
```

Edit `.env` if needed. The defaults use SQLite (`eaisg.db`), create tables on
startup, and generate an ephemeral JWT signing key. In production
(`ENVIRONMENT=production`) `SECRET_KEY` is required and must be at least 32
random characters:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Start the API:

```bash
uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
```

Interactive API docs: <http://127.0.0.1:8000/docs>.

### 2. Seed the first administrator

```bash
python scripts/seed_db.py
```

The script prints a randomly generated admin password **once**. To choose it
yourself, set `SEED_ADMIN_PASSWORD` in `.env` before seeding. If an admin
already exists and you need to rotate the password:

```bash
python scripts/seed_db.py --reset-admin-password
```

The seed also creates the known AI platforms (ChatGPT, Claude, Gemini, Copilot,
Perplexity) and a default high-risk block policy. Set
`SEED_EMPLOYEE_PASSWORD` before seeding if you want a ready-to-use employee
account for testing the extension.

There are no built-in default credentials.

### 3. Frontend dashboard

```bash
cd frontend
npm install
npm run dev
```

The dashboard runs at <http://localhost:5173> and proxies `/api` to
`http://127.0.0.1:8000`. Start the backend first, then sign in with the admin
account created by the seed script.

### 4. Browser extension

```bash
cd extension
npm install
npm run build
```

Load `extension/dist/` as an unpacked extension from `chrome://extensions`.
Sign in through the extension popup with an EAISG account. The extension
defaults to `http://127.0.0.1:8000`; set `VITE_EAISG_API_BASE` before building
to target another gateway and add that origin to `host_permissions` in
`manifest.json`. See `extension/README.md` for the security model.

## Database migrations

Alembic is the source of truth for schema changes:

```bash
alembic upgrade head
```

An existing SQLite database that was created before migrations were introduced
already has the tables but no `alembic_version` row. Mark it as current before
applying future migrations:

```bash
alembic stamp head
```

Production deployments should set `AUTO_CREATE_TABLES=false` and run
`alembic upgrade head` (the provided compose file does this in a dedicated
migration service).

## Docker (production)

```bash
cd docker
copy .env.example .env          # cp on macOS/Linux
# set POSTGRES_PASSWORD, SECRET_KEY and CORS_ORIGINS
docker compose -f docker-compose.prod.yml up -d --build
```

The stack includes PostgreSQL, the API, the nginx-served dashboard and a
ClamAV sidecar. Uploads fail closed if ClamAV is unavailable, so do not run the
backend without a scanner in production unless you explicitly set
`FAIL_OPEN_ON_SCANNER_DOWN=true` for a development environment.

## Testing

```bash
venv\Scripts\python.exe -m pytest -q
```

The suite covers authentication, RBAC, policy actions (WARN, SANITIZE,
REVIEW), destination validation, deduplication, risk weights, malware
fail-closed behaviour and dashboard scoping.

Frontend and extension build checks:

```bash
cd frontend && npm run build
cd extension && npm run build && npm run lint
```

## Security defaults

*   JWT signing keys are never hardcoded. Production refuses to start without a
    strong `SECRET_KEY`; development generates an ephemeral key per process.
*   Login is rate limited, refresh tokens are single-use, and roles are
    enforced server-side (`ADMIN`, `ANALYST`, `EMPLOYEE`).
*   Employees only see their own requests, findings and risk data.
*   `WARN` allows the request but records the warning. `BLOCK`, `REVIEW`
    (`APPROVAL_PENDING`) and `FAILED` prevent the request. `SANITIZE` redacts
    findings and re-scans the result before it is routed.
*   Uploads are size-limited, type-checked and scanned; scanner failures reject
    the upload by default.
*   Policy evaluation is not cached, and request deduplication is opt-in.
*   The extension fails closed on gateway errors, timeouts or unknown
    decisions, and stores only session tokens in memory
    (`chrome.storage.session`). Passwords are never persisted.
