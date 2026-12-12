# EAISG Hardening Plan

Step-by-step plan for an AI coding agent (opencode) to fix crashes, close bypasses, improve performance, and clean up the EAISG repo.

## Rules for the agent (read first)

1. Work on ONE phase at a time. Finish it, verify it, then stop and report before starting the next phase.
2. Inside a phase, do the items in order. Tick the checkbox (`[x]`) in this file when an item is done.
3. Before changing code, read the files involved. Do not guess file contents.
4. After each item run the relevant checks:
   - Backend: `python -m pytest -q`
   - Frontend: `cd frontend && npm run build`
   - Extension: `cd extension && npm run build && npm run lint`
5. Never weaken security to make a test pass. If a test is wrong, fix the test and explain why.
6. Do not commit secrets, `.env`, or `*.db` files.
7. Do not rewrite git history or force-push.
8. Commit after each finished phase with a short 2-3 word message (for example `Fixed Crashes`, `Hardened Detectors`), per `ANTIGRAVITY_GIT_INSTRUCTIONS.md`.
9. If something is unclear or a change is large and risky, stop and ask instead of guessing.
10. Note: `extension/src/page-world.js` and `frontend/src/pages/Playground.tsx` were not reviewed in the original audit. Read them yourself when a task touches them.

---

## Phase 1: Make it install, build, and test correctly

Goal: a clean clone installs, builds, and has meaningful tests.

- [x] Add `cachetools` to `requirements.txt` (used by `core/cache.py`).
- [x] Split requirements: `requirements.in` (top-level deps), `requirements.txt` (pinned), `requirements-dev.txt` (pytest, pytest-cov, locust). Remove unused packages (`asyncpg`, `python-docx`) after confirming with grep.
- [x] Use environment markers: `python-magic-bin; sys_platform == "win32"` and `python-magic; sys_platform != "win32"`. Make sure `Dockerfile.backend` builds on Linux.
- [x] Fix passlib/bcrypt incompatibility: replace passlib with direct `bcrypt` (or `argon2-cffi`) in `security/auth.py`. Keep old bcrypt hashes verifiable.
- [x] Frontend `package.json`: add missing `class-variance-authority` and `@base-ui/react` (or switch `button.tsx` to the Radix Slot version and delete base-ui usage). Remove unused `i18next`/`react-i18next` if not used.
- [x] Fix Tailwind mismatch: either pin Tailwind v3 or migrate to v4 (`@tailwindcss/postcss`, `@import "tailwindcss"`). Pick one and make `npm run build` pass.
- [x] Fix infinite loop in `ai_engine/router.py` `route_request`: track visited destination IDs and stop on a cycle. Also reject fallback cycles (including self-reference) when saving destinations in `backend/routes/settings.py`.
- [x] Fix user deletion crash: replace hard delete with deactivation, or add cascade/`passive_deletes` on `User.sessions` and handle `requests.user_id`. Keep audit history intact.
- [x] In `delete_destination` and `delete_policy`, read `name` before deleting, and write the audit row in the same transaction.
- [x] Fix `sessions.refresh_token` length: store a SHA-256 hash of the token instead of the raw token. Add an Alembic migration.
- [x] Fix timezone handling in `dashboard.py`: use `.astimezone(timezone.utc)` (treat naive values as UTC) instead of `.replace(tzinfo=...)`.
- [x] Remove the duplicate migration run: keep `alembic upgrade head` only in the `migrate` service, not in the Dockerfile `CMD`.
- [x] Remove `ports: "8000:8000"` from the backend in `docker-compose.prod.yml` (replicas conflict). Let nginx proxy to it.
- [x] Frontend null safety: guard `risk_score` and `final_action` in `Requests.tsx` and `Overview.tsx` (`?? 0`, `?? 'UNKNOWN'`). Add a top-level React ErrorBoundary.
- [x] In `App.tsx`, only log the user out when `getCurrentUser()` fails with 401. Show a retry state for network or 5xx errors.
- [x] Make the tests real:
  - Adversarial and resilience tests must authenticate and assert exact expected actions (not `in [200, 401]`).
  - `test_presidio_pii_detector`: do not swallow `AssertionError`; use the correct category names (`PII_...`).
  - Locust: log in once in `on_start` and send the token; do not count 401 as success.

Acceptance: `pip install -r requirements.txt` works on a clean Linux container, `pytest` passes, `npm run build` passes in `frontend/` and `extension/`.

---

## Phase 2: Fix detector bugs and bypasses

Goal: close the easiest ways to slip sensitive data past detection.

- [x] `regex_secret.py`: fix the allowlist so it compares the whole token exactly, not as a substring (`password=your_api_key_here_Rn4$kP9z` must still be flagged).
- [x] `regex_secret.py`: precompile all patterns. Add `\b` and remove `(?i)` from `AWS_ACCESS_KEY`. Make `_validate_aws_key` actually validate (prefix and length).
- [x] `regex_secret.py`: match full PEM blocks (`-----BEGIN ... PRIVATE KEY-----` through `END`) including plain `PRIVATE KEY` (PKCS8) and `ENCRYPTED PRIVATE KEY`, so SANITIZE removes the body too.
- [x] `regex_secret.py`: bound the email regex quantifiers (`{1,64}@...{1,255}`) to prevent ReDoS. Add a test with a 100k-character string without `@` that finishes in under 1 second.
- [x] `presidio_pii.py`: replace the substring check in `_DISABLED_PERSON_VALUES` with exact whole-value matching (names like Williams, Andrew, Amrit, Ana, Ed must not be ignored).
- [x] `presidio_pii.py`: make score thresholds and disabled entities configurable per entity (default PHONE_NUMBER and EMAIL_ADDRESS to enabled, or admin-configurable). Lower the global 0.9 threshold per entity type.
- [x] Add an input-normalization step before all detectors: Unicode NFKC, strip zero-width and control characters, map non-ASCII digits to ASCII, collapse spaces between single characters. Run detectors on the normalized text and keep an offset map so SANITIZE still works.
- [x] Add decoding passes: find base64/hex/URL-encoded blobs (length-bounded), decode, and re-scan.
- [x] Add a `family` field to findings (PII, CREDENTIALS, SOURCE_CODE, FINANCIAL, LEGAL, OTHER) and map every detector and ML category to a family. Aggregate and match policies by family or category prefix so ML `CREDENTIALS` and regex `AWS_ACCESS_KEY` are treated as the same family.
- [x] `file_processor/extractors.py`: stop truncating at 500k chars before scanning. Scan in chunks, or block files over the limit (fail closed).
- [x] Detect text encoding (use `charset-normalizer`); reject undecodable files instead of decoding with `errors="replace"`.
- [x] DOCX: also read headers, footers, comments, footnotes, endnotes. XLSX: read cell comments and hidden sheets; do not drop formulas that have no cached value. PDF: if a page has no extractable text, treat as unanalysable (block or flag).
- [x] `validator.py`: handle `text/csv`, code MIME types (`text/x-python`, etc.), and `.md`/`.log` safely, or document that they are rejected.
- [x] LLM reasoning layer: add `timeout` (8s) and `max_retries=1` to `ChatOpenAI`. Redact already-detected spans before sending text to the LLM, and truncate input. Make it opt-in via a setting.
- [x] If the LLM layer is unavailable in the gray-risk band, apply a configurable fail-closed action (REVIEW or BLOCK) instead of falling through to WARN. Update `docs/DEMO_SCENARIOS.md` to match.
- [x] Verify the joblib model before loading (compare a stored SHA-256).

Acceptance: new unit tests for each bypass (spaced-out key, zero-width characters, full-width digits, base64 key, PKCS8 key, allowlist-suffix trick, names like "Williams"/"Andrew", padded 600k-char file with a secret at the end, UTF-16 file) all produce a finding or a block.

---

## Phase 3: Performance and denial-of-service protection

- [x] Stop blocking the event loop: make analyze endpoints plain `def` (FastAPI runs them in a threadpool) and implement the rate limiter as a dependency, or wrap blocking calls in `run_in_threadpool`. `analyze_file` must not run blocking extraction/scanning inside `async def`.
- [x] Run cheap detectors first (regex/secrets). If a hard-block category matches with high confidence, skip Presidio and ML.
- [x] Load Presidio lazily and consider `en_core_web_md`/`sm`; disable unused spaCy pipes; chunk very long text.
- [x] Merge keyword lists in `financial_legal.py` into one precompiled alternation. Precompile everything in `source_code.py`.
- [x] ZIP and XML safety in `extractors.py`: use `defusedxml`; cap total uncompressed size and compression ratio; cap PDF pages and XLSX rows/cells; stop extraction early at the limit.
- [x] Cap findings stored and returned per request (aggregate duplicates, for example "37 emails").
- [x] Cache policy list and risk weights with a short TTL (5-10s), invalidated on admin changes.
- [x] Add DB indexes: `requests.created_at`, `requests.final_action`, `findings.category`, `audit_logs.created_at`. Add an Alembic migration.
- [ ] Configure SQLAlchemy pool (`pool_size`, `max_overflow`, `pool_recycle`) for Postgres.
- [ ] Combine dashboard overview queries and cache for a few seconds.
- [ ] Metrics middleware: use the route template (`request.scope["route"].path`) as the label, not the raw path, to avoid unbounded Prometheus cardinality.
- [ ] Replace the thread-per-alert webhook with a bounded queue and worker. Add an HMAC signature header.
- [x] Rate limiter: bound memory (evict old keys), key by user ID, and note Redis for multi-worker setups.
- [ ] Frontend: server-side pagination and filtering for requests, lazy-load routes (`React.lazy`), pause polling when the tab is hidden.

Acceptance: a load test with valid auth stays within the SLOs in `docs/PERFORMANCE_AND_CAPACITY.md`; a single huge or malicious input cannot stall other requests.

---

## Phase 4: Policy, auth, and privacy hardening

Policy and authorization:
- [ ] Policy evaluation: use deny-overrides (most restrictive matching action wins: BLOCK > REVIEW > SANITIZE > WARN > ALLOW). Add a non-overridable hard-deny list (private keys, cloud credentials) that no ALLOW policy can bypass.
- [ ] Add destination-aware conditions: `trust_level` and `destination_id`. Pass the destination into `PolicyEvaluator`.
- [ ] Require approval for `?force=true` policy changes (or remove `force`). Add an audit alert on every policy change.
- [ ] Restrict `GET /policies/`, `/settings/risk-weights`, `/settings/destinations` to ADMIN/ANALYST. Give employees a minimal endpoint listing only active destination names.
- [ ] Employee-facing analyze responses: return action plus a generic reason. Keep detailed findings, scores, and `aggregation_breakdown` for ADMIN/ANALYST. Alert on repeated BLOCKs from one user.
- [ ] Reviews: show findings (masked) to the reviewer. Prevent self-approval. Implement an approved-content-hash allowlist with expiry so approving actually lets the resubmitted prompt through. Never overwrite the original `final_action`; add a `review_outcome` column.
- [ ] Replace raw `Dict[str, Any]` bodies in `settings.py` with Pydantic models (strict booleans, ints, enums).

Auth:
- [ ] Refresh token rotation: issue a new refresh token on every refresh, invalidate the old one, and revoke the whole family on reuse.
- [ ] Logout: accept the token in a POST body, not a query string.
- [ ] Login limiter: key on IP + username, honor trusted proxy headers, evict old entries.
- [ ] Constant-time login: run a dummy hash verify when the user does not exist.
- [ ] Revoke all sessions on password change or deactivation. Purge expired sessions on a schedule.
- [ ] Do not `.strip()` passwords on create/update unless login does the same.
- [ ] Treat any `ENVIRONMENT` other than explicit `development`/`test` as production-strict.
- [ ] Frontend: move tokens from `localStorage` to httpOnly cookies with CSRF protection (or document the risk), and add a Content-Security-Policy.
- [ ] Protect or disable `/docs`, `/openapi.json`, `/api/v1/metrics` in production.

Privacy and audit:
- [ ] Do not store raw matched values. Use `Sanitizer.mask_evidence` (or store only category + offsets + a short masked hint). Keep raw values only in memory for redaction.
- [ ] Replace plain SHA-256 prompt hashes with HMAC-SHA256 using a server secret.
- [ ] Persist the decision BEFORE forwarding to the provider; update the row with the provider outcome afterwards.
- [ ] Add DB-level protection for `audit_logs` (Postgres trigger or revoked UPDATE/DELETE) and hash-chain rows for tamper evidence.
- [ ] Extension `content.ts`: replace `window.postMessage(..., '*')` with a `MessageChannel` or exact-origin check plus a per-request nonce.

Acceptance: tests for deny-overrides, hard-deny, refresh reuse detection, employee response redaction, and no raw evidence in the DB.

---

## Phase 5: Cleanup and refactor

- [ ] Delete dead code: `core/escalation.py`, empty top-level `agents/` folder, `frontend/@/components/ui/` duplicate folder, `App.css` in frontend and extension, unused `ModelRegistry`, `RetentionRequest`, and `Department.parent_id` (or implement them), unused schemas in `backend/schemas/auth.py`, `RoutingManager._adapters` cache.
- [ ] Remove duplicate detectors (EMAIL/SSN exist in both regex and Presidio). Keep one owner per entity type.
- [ ] Fix `scripts/rotate_secrets.sh` to rotate `SECRET_KEY` (not `JWT_SECRET`). Remove the hard-coded personal path from `scripts/setup_readmes.py` or delete the script.
- [ ] Move `ANTIGRAVITY_GIT_INSTRUCTIONS.md` into `docs/`.
- [ ] Expose `PolicyManager.simulate` as `POST /api/v1/policies/simulate`, or delete it.
- [ ] Refactor `backend/routes/analyze.py`: move logic into an `AnalysisService` class shared by prompt and file routes; create detectors lazily via dependency injection, not at import time.
- [ ] Docker: multi-stage builds, run as non-root, add healthchecks, add security headers and TLS notes to `nginx.conf`, expand `.dockerignore` (`*.db`, `extension/`, `docs/`).
- [ ] Fix docs that describe things that do not exist (Celery/Redis, DeBERTa, PyMuPDF, `reprocess_failed.py`, `BYPASS_ML_CLASSIFIER`, `ml_worker`, `implementation.md`) or implement them.
- [ ] Set real HTML titles and favicon in `frontend/index.html` and `extension/index.html`. Replace the template `frontend/README.md`.
- [ ] Add GitHub Actions CI: pytest, ruff, frontend and extension builds, `pip-audit`, `npm audit`, bandit, gitleaks.

---

## Phase 6: Honest evaluation

- [ ] Mark `scripts/evaluate.py` and `datasets/evaluation_report.md` as SIMULATED, or delete them. `full_system` currently returns the expected label, so its metrics are meaningless.
- [ ] Fix `scripts/evaluate_ablations.py`: remove random/`time.sleep` simulation of the LLM or label the results clearly as simulated. Update `docs/RESEARCH_EVALUATION.md` accordingly.
- [ ] Build a real benchmark: public datasets (for example `ai4privacy/pii-masking-300k` for PII, Enron emails for financial/legal, CodeSearchNet for code, secret-scanner test corpora) plus hand-labelled adversarial cases.
- [ ] Split train/test by SOURCE sentence (not by augmented row) to avoid leakage. Report per-class precision/recall.
- [ ] Update `ml/MODEL_CARD.md` with real numbers and known limits.

---

## Phase 7: New features (only after Phases 1-4 pass)

Pick one at a time, in this priority order:

1. [ ] Shadow/dry-run mode (log decisions, do not enforce) plus the policy simulation endpoint.
2. [ ] Cross-request correlation: per-user sliding window of hashed sensitive entities to catch split secrets.
3. [ ] Better secret rules: connection strings, `.env` `KEY=VALUE` lines, GCP service-account JSON, `hf_` tokens, Luhn-validated cards, IBAN, Indian IDs (Aadhaar, PAN).
4. [ ] Better code detection with Pygments `guess_lexer` or tree-sitter instead of a few regexes.
5. [ ] Prompt-injection / jailbreak classifier.
6. [ ] More file types: PPTX, images via OCR, ZIP (with recursion and size limits), source files.
7. [ ] Real proxy mode: OpenAI-compatible `/v1/chat/completions` with streaming, real provider adapters, encrypted per-destination API keys.
8. [ ] Reviewer notifications (Slack/Teams/email), "report false positive" button, SSO/OIDC, admin MFA, retention and erasure jobs, SIEM export.

---

## Known limitation to document (cannot be fixed in code alone)

The browser extension is advisory. Users can disable it, use another browser, a phone, or an AI site not in `manifest.json`. Real enforcement needs Chrome enterprise policy (`ExtensionInstallForcelist`), network/egress blocking of unapproved AI domains, or proxy mode (Phase 7, item 7). Add this to `docs/SCOPE.md`.

---

## Final checklist before calling it done

- [ ] All phase checkboxes above are ticked or explicitly deferred with a reason.
- [ ] `pytest` green, frontend and extension builds green, CI green.
- [ ] No raw sensitive values in the DB, logs, or API responses for employees.
- [ ] `README.md` and `docs/` match what the code actually does.
