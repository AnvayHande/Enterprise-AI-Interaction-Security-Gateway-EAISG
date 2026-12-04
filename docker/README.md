# Docker deployment

Container definitions and compose files for EAISG.

## Production stack

`docker-compose.prod.yml` runs:

*   **db** – PostgreSQL with a persisted volume.
*   **migrate** – one-shot `alembic upgrade head`, run before the API starts.
*   **backend** – FastAPI on Python 3.11; startup tables are disabled.
*   **clamav** – malware scanner used by the file pipeline.
*   **frontend** – nginx serving the built React app and proxying `/api`.

### Setup

1. Copy the example environment file:

   ```bash
   cd docker
   cp .env.example .env
   ```

2. Set real values in `docker/.env`:

   *   `POSTGRES_PASSWORD` – required, strong database password.
   *   `SECRET_KEY` – required, at least 32 random characters. Generate with
       `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
   *   `CORS_ORIGINS` – the public dashboard origin, e.g.
       `https://eaisg.example.com`.
   *   Optionally `ESCALATION_WEBHOOK_URL` and `OPENAI_API_KEY`.

3. Build and start:

   ```bash
   docker compose -f docker-compose.prod.yml up -d --build
   ```

4. Create the first administrator inside the backend container:

   ```bash
   docker compose -f docker-compose.prod.yml exec backend python scripts/seed_db.py
   ```

   The generated password is printed once. Set `SEED_ADMIN_PASSWORD` to choose
   your own. There are no default credentials.

5. Open the dashboard on port 80 (or the port mapped by your reverse proxy).

### Important notes

*   `AUTO_CREATE_TABLES=false` in production; schema changes must go through
    Alembic.
*   ClamAV takes some time to download signatures on first start. The backend
    fails closed while the scanner is unavailable, so uploads may be rejected
    until ClamAV reports healthy (`docker compose ... ps`).
*   The nginx config allows request bodies up to 25 MB, matching the backend
    file limit of 20 MB plus multipart overhead.
*   Redis and the Celery worker are not part of the stack; the application does
    not require a background task queue.
