# EAISG Browser Extension

Chrome MV3 extension that intercepts prompts and file uploads sent to public AI
platforms (ChatGPT, Claude, Gemini, Copilot, Perplexity) and asks the EAISG
gateway for a policy decision before the request leaves the browser.

## Security behaviour

- **Fail closed.** If the gateway times out, is unreachable, rejects the
  session, or returns an unknown decision, the prompt or file is blocked.
- **Explicit sign-in.** There are no built-in credentials. The popup asks for
  an EAISG account and stores only a short-lived access token, a refresh token,
  and the display profile in `chrome.storage.session` (memory-only). Passwords
  are never persisted.
- **Sanitisation is verified.** A `SANITIZE` decision must include replacement
  text. If the outbound body cannot be rewritten safely, the request is
  blocked. File uploads cannot be sanitised in flight and are blocked when a
  policy requires it.
- **Manual review is enforced.** `APPROVAL_PENDING` and `FAILED` decisions
  block the request. Prompts with a `WARN` decision are sent with the detected
  findings shown. File uploads are fail-closed: a `WARN` decision blocks the
  upload, because a file cannot be recalled once its bytes leave the browser.
- **No prompt logging.** Prompt content is not written to the extension
  console.

## Build

```bash
cd extension
npm install
npm run build
```

Load the generated `dist/` directory as an unpacked extension in
`chrome://extensions`.

To point the extension at a different gateway, set `VITE_EAISG_API_BASE`
before building and add the matching origin to `host_permissions` in
`manifest.json`:

```bash
VITE_EAISG_API_BASE=https://eaisg.example.com npm run build
```

The default gateway is `http://127.0.0.1:8000`.

## Signing in

Use an account provisioned by the EAISG administrator. The extension does not
seed users; run `python scripts/seed_db.py` or create users from the dashboard.

For development, `SEED_EMPLOYEE_PASSWORD` can be set before seeding to create
an employee account for extension testing.
