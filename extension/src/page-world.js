// EAISG Main World Gateway Interceptor
// Runs in MAIN world at document_start

if (window.__EAISG_INITIALIZED__) {
  console.log('[EAISG] Gateway Interceptor already initialized.');
} else {
  window.__EAISG_INITIALIZED__ = true;

  const originalFetch = window.fetch.bind(window);
  const originalXHROpen = XMLHttpRequest.prototype.open;
  const originalXHRSend = XMLHttpRequest.prototype.send;
  const originalWebSocketSend = WebSocket.prototype.send;

  const pendingChecks = new Map();
  const PROMPT_CHECK_TIMEOUT_MS = 12000;
  const FILE_CHECK_TIMEOUT_MS = 30000;
  const MAX_FILE_BYTES = 20 * 1024 * 1024;

  // --- File Fingerprint Registry ---
  // Tracks original filenames for files selected via input/drop so we can
  // preserve them when the fetch/XHR interceptors see raw Blob uploads.
  const fileFingerprintRegistry = new Map(); // key: "size:firstBytesBase64" -> filename
  const FINGERPRINT_BYTES = 8192; // Read first 8KB for fingerprinting
  const REGISTRY_MAX_AGE_MS = 5 * 60 * 1000; // 5 minutes

  function computeFileFingerprint(file) {
    return new Promise((resolve) => {
      const size = file.size;
      const reader = new FileReader();
      const readSize = Math.min(size, FINGERPRINT_BYTES);
      reader.readAsArrayBuffer(file.slice(0, readSize));
      reader.onload = () => {
        const buffer = reader.result;
        const bytes = new Uint8Array(buffer);
        // Create a simple hash from first bytes + size
        let hash = size;
        for (let i = 0; i < bytes.length; i++) {
          hash = ((hash << 5) - hash) + bytes[i];
          hash |= 0; // 32-bit int
        }
        resolve(`${size}:${hash}`);
      };
      reader.onerror = () => resolve(`${size}:unknown`);
    });
  }

  async function registerFile(file) {
    const key = await computeFileFingerprint(file);
    fileFingerprintRegistry.set(key, { name: file.name, timestamp: Date.now() });
    // Cleanup old entries
    const now = Date.now();
    for (const [k, v] of fileFingerprintRegistry.entries()) {
      if (now - v.timestamp > REGISTRY_MAX_AGE_MS) {
        fileFingerprintRegistry.delete(k);
      }
    }
  }

  async function getOriginalFilename(blob) {
    const key = await computeFileFingerprint(blob);
    const entry = fileFingerprintRegistry.get(key);
    return entry?.name;
  }

  window.addEventListener('message', (event) => {
    if (event.source !== window) return;
    if (event.data && event.data.type === 'EAISG_CHECK_RESPONSE') {
      const { id, response } = event.data;
      if (pendingChecks.has(id)) {
        const resolver = pendingChecks.get(id);
        pendingChecks.delete(id);
        resolver(response);
      }
    }
  });

  // Trusted-Types-safe modal builder (pure DOM APIs, zero innerHTML/insertAdjacentHTML)
  function showEaisgAlert(title, message, findings, severity = 'block') {
    try {
      const warning = severity === 'warning';
      const mountTarget = document.body || document.documentElement;
      if (!mountTarget) return;

      const existingModal = document.getElementById('eaisg-alert-modal');
      if (existingModal) existingModal.remove();

      const modal = document.createElement('div');
      modal.id = 'eaisg-alert-modal';
      Object.assign(modal.style, {
        position: 'fixed',
        top: '0',
        left: '0',
        width: '100%',
        height: '100%',
        backgroundColor: 'rgba(15, 23, 42, 0.6)',
        backdropFilter: 'blur(8px)',
        WebkitBackdropFilter: 'blur(8px)',
        display: 'flex',
        justifyContent: 'center',
        alignItems: 'center',
        zIndex: '2147483647',
        fontFamily: 'system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif',
        opacity: '0',
        transition: 'opacity 0.25s ease-out',
      });

      const content = document.createElement('div');
      Object.assign(content.style, {
        backgroundColor: '#1e293b',
        color: '#f8fafc',
        padding: '32px',
        borderRadius: '24px',
        maxWidth: '480px',
        width: '90%',
        boxShadow: '0 25px 50px -12px rgba(0, 0, 0, 0.5), 0 0 0 1px rgba(255, 255, 255, 0.1) inset',
        display: 'flex',
        flexDirection: 'column',
        gap: '20px',
        transform: 'translateY(20px) scale(0.95)',
        transition: 'all 0.35s cubic-bezier(0.16, 1, 0.3, 1)',
        position: 'relative',
        overflow: 'hidden',
      });

      const accent = document.createElement('div');
      Object.assign(accent.style, {
        position: 'absolute',
        top: '0',
        left: '0',
        right: '0',
        height: '4px',
        background: warning
          ? 'linear-gradient(90deg, #f59e0b, #f97316)'
          : 'linear-gradient(90deg, #ef4444, #f43f5e)',
        boxShadow: warning
          ? '0 0 20px rgba(245, 158, 11, 0.5)'
          : '0 0 20px rgba(244, 63, 94, 0.5)',
      });
      content.appendChild(accent);

      // Header row
      const header = document.createElement('div');
      Object.assign(header.style, {
        display: 'flex',
        alignItems: 'flex-start',
        gap: '16px',
        zIndex: '1',
      });

      const iconWrap = document.createElement('div');
      Object.assign(iconWrap.style, {
        background: warning ? 'rgba(245, 158, 11, 0.1)' : 'rgba(244, 63, 94, 0.1)',
        padding: '12px',
        borderRadius: '16px',
        color: warning ? '#f59e0b' : '#f43f5e',
        flexShrink: '0',
      });

      const svgNS = 'http://www.w3.org/2000/svg';
      const svg = document.createElementNS(svgNS, 'svg');
      svg.setAttribute('width', '32');
      svg.setAttribute('height', '32');
      svg.setAttribute('viewBox', '0 0 24 24');
      svg.setAttribute('fill', 'none');
      svg.setAttribute('stroke', 'currentColor');
      svg.setAttribute('stroke-width', '2');
      svg.setAttribute('stroke-linecap', 'round');
      svg.setAttribute('stroke-linejoin', 'round');

      const path = document.createElementNS(svgNS, 'path');
      path.setAttribute(
        'd',
        'M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z'
      );
      svg.appendChild(path);
      iconWrap.appendChild(svg);

      const textWrap = document.createElement('div');
      const h2 = document.createElement('h2');
      Object.assign(h2.style, {
        margin: '0 0 8px 0',
        fontSize: '22px',
        color: '#f8fafc',
        fontWeight: '700',
        letterSpacing: '-0.01em',
      });
      h2.textContent = title || 'EAISG Security Alert';

      const p = document.createElement('p');
      Object.assign(p.style, {
        margin: '0',
        fontSize: '15px',
        lineHeight: '1.6',
        color: '#94a3b8',
      });
      p.textContent = message || 'This request was blocked due to security policy violations.';

      textWrap.appendChild(h2);
      textWrap.appendChild(p);
      header.appendChild(iconWrap);
      header.appendChild(textWrap);
      content.appendChild(header);

      // Findings list
      if (Array.isArray(findings) && findings.length > 0) {
        const findingsBox = document.createElement('div');
        Object.assign(findingsBox.style, {
          marginTop: '4px',
          maxHeight: '220px',
          overflowY: 'auto',
          backgroundColor: 'rgba(15, 23, 42, 0.6)',
          padding: '16px',
          borderRadius: '12px',
          border: '1px solid rgba(255,255,255,0.05)',
        });

        const h4 = document.createElement('h4');
        Object.assign(h4.style, {
          margin: '0 0 12px 0',
          color: '#94a3b8',
          fontSize: '12px',
          textTransform: 'uppercase',
          letterSpacing: '0.05em',
          fontWeight: '600',
        });
        h4.textContent = 'Detected Policy Violations';
        findingsBox.appendChild(h4);

        const ul = document.createElement('ul');
        Object.assign(ul.style, {
          listStyleType: 'none',
          padding: '0',
          margin: '0',
          display: 'flex',
          flexDirection: 'column',
          gap: '12px',
        });

        for (const f of findings) {
          const li = document.createElement('li');
          Object.assign(li.style, {
            fontSize: '14px',
            background: 'rgba(255,255,255,0.03)',
            padding: '12px 16px',
            borderRadius: '8px',
            borderLeft: warning ? '3px solid #f59e0b' : '3px solid #f43f5e',
            position: 'relative',
          });

          const row = document.createElement('div');
          Object.assign(row.style, {
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            marginBottom: f.evidence ? '6px' : '0',
          });

          const strong = document.createElement('strong');
          Object.assign(strong.style, {
            color: '#e2e8f0',
            fontWeight: '600',
            letterSpacing: '0.02em',
          });
          strong.textContent = String(f.category || 'POLICY_VIOLATION');

          const badge = document.createElement('span');
          Object.assign(badge.style, {
            color: warning ? '#f59e0b' : '#f43f5e',
            fontSize: '11px',
            fontWeight: '700',
            background: warning ? 'rgba(245,158,11,0.1)' : 'rgba(244,63,94,0.1)',
            padding: '2px 8px',
            borderRadius: '12px',
          });
          const pct = typeof f.confidence === 'number' ? (f.confidence * 100).toFixed(0) : '100';
          badge.textContent = `${pct}% Match`;

          row.appendChild(strong);
          row.appendChild(badge);
          li.appendChild(row);

          if (f.evidence) {
            const ev = document.createElement('div');
            Object.assign(ev.style, {
              color: '#cbd5e1',
              wordBreak: 'break-all',
              fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace',
              fontSize: '13px',
              lineHeight: '1.5',
              background: 'rgba(0,0,0,0.2)',
              padding: '8px 12px',
              borderRadius: '6px',
              border: '1px solid rgba(255,255,255,0.02)',
            });
            ev.textContent = String(f.evidence);
            li.appendChild(ev);
          }

          ul.appendChild(li);
        }

        findingsBox.appendChild(ul);
        content.appendChild(findingsBox);
      }

      // Footer button
      const footer = document.createElement('div');
      Object.assign(footer.style, {
        display: 'flex',
        justifyContent: 'flex-end',
        marginTop: '8px',
      });

      const closeBtn = document.createElement('button');
      closeBtn.id = 'eaisg-alert-close';
      closeBtn.type = 'button';
      Object.assign(closeBtn.style, {
        background: 'linear-gradient(135deg, #3b82f6, #2563eb)',
        color: '#ffffff',
        border: 'none',
        padding: '12px 28px',
        borderRadius: '9999px',
        fontWeight: '600',
        fontSize: '15px',
        cursor: 'pointer',
        transition: 'all 0.2s ease',
        boxShadow: '0 4px 14px 0 rgba(37, 99, 235, 0.39)',
      });
      closeBtn.textContent = warning ? 'Continue' : 'Acknowledge';

      const closeModal = () => {
        modal.style.opacity = '0';
        content.style.transform = 'translateY(10px) scale(0.95)';
        setTimeout(() => modal.remove(), 250);
      };

      closeBtn.addEventListener('click', closeModal);
      footer.appendChild(closeBtn);
      content.appendChild(footer);

      modal.appendChild(content);
      mountTarget.appendChild(modal);

      requestAnimationFrame(() => {
        modal.style.opacity = '1';
        content.style.transform = 'translateY(0) scale(1)';
      });
    } catch (err) {
      console.error('[EAISG] Failed to render alert modal:', err);
    }
  }

  function detectAIModel(url = '') {
    const hostname = (window.location.hostname || '').toLowerCase();
    const lowerUrl = String(url || '').toLowerCase();
    if (lowerUrl.includes('chatgpt.com') || lowerUrl.includes('openai.com') || hostname.includes('chatgpt.com') || hostname.includes('openai.com')) return 'ChatGPT';
    if (lowerUrl.includes('claude.ai') || hostname.includes('claude.ai')) return 'Claude';
    if (lowerUrl.includes('gemini.google.com') || lowerUrl.includes('bardchatui') || lowerUrl.includes('assistant.lamda') || hostname.includes('gemini.google.com')) return 'Gemini';
    if (lowerUrl.includes('sydney.bing.com') || lowerUrl.includes('copilot.microsoft.com') || hostname.includes('bing.com') || hostname.includes('copilot.microsoft.com')) return 'Copilot';
    if (lowerUrl.includes('perplexity.ai') || hostname.includes('perplexity.ai')) return 'Perplexity';
    return 'Unknown AI';
  }

  function checkPromptWithEAISG(prompt, aiModel = 'Unknown AI') {
    return new Promise((resolve) => {
      const id = `${Date.now().toString(36)}_${Math.random().toString(36).substring(2, 9)}`;
      const timer = setTimeout(() => {
        if (pendingChecks.has(id)) {
          pendingChecks.delete(id);
          resolve({ success: false, error: 'timeout' });
        }
      }, PROMPT_CHECK_TIMEOUT_MS);

      pendingChecks.set(id, (resp) => {
        clearTimeout(timer);
        resolve(resp);
      });
      window.postMessage({ type: 'EAISG_CHECK_PROMPT', prompt, id, aiModel }, '*');
    });
  }

  function fileToBase64(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.readAsDataURL(file);
      reader.onload = () => {
        const result = reader.result;
        const base64 = typeof result === 'string' ? result.split(',')[1] : '';
        resolve(base64);
      };
      reader.onerror = (error) => reject(error);
    });
  }

  async function checkFileWithEAISG(file, aiModel = 'Unknown AI') {
    if (!file || typeof file.size !== 'number') {
      return { success: false, error: 'No readable file was provided.' };
    }

    if (file.size > MAX_FILE_BYTES) {
      return {
        success: true,
        data: {
          final_action: 'BLOCK',
          findings: [
            {
              category: 'FILE_TOO_LARGE',
              confidence: 1,
              evidence: `The file exceeds the ${Math.round(
                MAX_FILE_BYTES / (1024 * 1024),
              )} MB gateway limit.`,
            },
          ],
          message: `The file is larger than the ${Math.round(
            MAX_FILE_BYTES / (1024 * 1024),
          )} MB gateway limit, so it was blocked.`,
        },
      };
    }

    const id = `${Date.now().toString(36)}_${Math.random().toString(36).substring(2, 9)}`;
    let timer;
    const pending = new Promise((resolve) => {
      pendingChecks.set(id, (resp) => {
        clearTimeout(timer);
        resolve(resp);
      });
    });

    timer = setTimeout(() => {
      const resolver = pendingChecks.get(id);
      if (resolver) {
        pendingChecks.delete(id);
        resolver({ success: false, error: 'timeout' });
      }
    }, FILE_CHECK_TIMEOUT_MS);

    try {
      const fileData = await fileToBase64(file);
      window.postMessage(
        {
          type: 'EAISG_CHECK_FILE',
          fileData,
          fileName: file.name,
          fileType: file.type,
          id,
          aiModel,
        },
        '*',
      );
    } catch {
      pendingChecks.delete(id);
      clearTimeout(timer);
      return { success: false, error: 'The file could not be read.' };
    }

    return pending;
  }

  // ─── Decision evaluation (fail closed) ─────────────────────────────────────

  function getResultAction(data) {
    return String(data?.final_action || data?.action || '').toUpperCase();
  }

  function isContextInvalidatedError(text) {
    const value = String(text || '');
    return (
      value.includes('Extension context invalidated') ||
      value.includes('Cannot read properties of undefined') ||
      value.includes('sendMessage') ||
      value.includes('message port closed') ||
      value.includes('Receiving end does not exist') ||
      value.includes('TypeError')
    );
  }

  function friendlyGatewayError(raw) {
    const text = typeof raw === 'string' ? raw.trim() : '';
    if (isContextInvalidatedError(text)) {
      return 'The EAISG extension was updated or reloaded. Refresh this page, then try again.';
    }
    if (text === 'timeout') {
      return 'The EAISG gateway did not respond in time, so the request was blocked. Try again in a moment.';
    }
    return text;
  }

  function gatewayFailure(result) {
    if (!result || result.success !== true || !result.data) {
      const isAuth = !!result?.authRequired;
      if (isAuth) {
        return {
          block: true,
          authRequired: true,
          message: 'Your EAISG session has expired. Sign in from the EAISG extension, then retry this request.',
        };
      }

      const message =
        friendlyGatewayError(result?.error) ||
        friendlyGatewayError(result?.message) ||
        'EAISG could not verify this request, so it was blocked. Try again, and refresh the page if the problem continues.';
      return { block: true, message };
    }
    return null;
  }

  function evaluatePromptResult(result, promptText) {
    const failure = gatewayFailure(result);
    if (failure) return failure;

    const data = result.data;
    const action = getResultAction(data);
    const findings = Array.isArray(data.findings) ? data.findings : [];

    switch (action) {
      case 'ALLOW':
        return { block: false };
      case 'WARN':
        return { block: false, warning: true, findings };
      case 'SANITIZE':
        if (
          typeof data.sanitized_content !== 'string' ||
          data.sanitized_content.length === 0
        ) {
          return {
            block: true,
            findings,
            message:
              'The gateway required sanitisation but did not return safe replacement content, so the request was blocked.',
          };
        }
        return {
          block: false,
          sanitized: data.sanitized_content,
          original: promptText,
          findings,
        };
      case 'BLOCK':
        return {
          block: true,
          findings,
          message: 'This prompt was blocked due to security policy violations.',
        };
      case 'APPROVAL_PENDING':
        return {
          block: true,
          findings,
          message:
            'This prompt was held for manual review and was not sent to the AI provider.',
        };
      case 'FAILED':
        return {
          block: true,
          findings,
          message:
            'The gateway could not deliver this prompt to the selected AI provider, so it was blocked.',
        };
      default:
        return {
          block: true,
          findings,
          message:
            'The gateway returned an unrecognised decision, so the request was blocked.',
        };
    }
  }

  function evaluateFileResult(result) {
    const failure = gatewayFailure(result);
    if (failure) return failure;

    const data = result.data;
    const action = getResultAction(data);
    const findings = Array.isArray(data.findings) ? data.findings : [];

    if (action === 'ALLOW') return { block: false };
    if (action === 'WARN') {
      // Files cannot be sanitised in flight, and a warning cannot be
      // enforced once the bytes have left the browser. Fail closed so a
      // sensitive file is never uploaded just because the user dismisses
      // the alert.
      return {
        block: true,
        findings,
        message:
          'This file contains sensitive content and was blocked. Remove or redact the sensitive information, then upload it again.',
      };
    }
    if (action === 'SANITIZE') {
      return {
        block: true,
        findings,
        message:
          'This file contains sensitive content that cannot be sanitised in flight. Redact the file before uploading it.',
      };
    }
    if (action === 'APPROVAL_PENDING') {
      return {
        block: true,
        findings,
        message: 'This file was held for manual review and was not uploaded.',
      };
    }
    if (action === 'FAILED') {
      return {
        block: true,
        findings,
        message:
          'The gateway could not deliver this file to the selected AI provider, so the upload was blocked.',
      };
    }
    if (action === 'BLOCK') {
      return {
        block: true,
        findings,
        message:
          'This file was blocked because it contains sensitive content. Remove or redact the sensitive information, then upload it again.',
      };
    }

    return {
      block: true,
      findings,
      message:
        data.message || 'This file was blocked due to security policy violations.',
    };
  }

  function showDecisionAlert(evaluation, fallbackTitle) {
    if (!evaluation || !evaluation.block) return;
    const title = evaluation.authRequired
      ? 'EAISG Sign-In Required'
      : fallbackTitle;
    showEaisgAlert(
      title,
      evaluation.message || 'This request was blocked by the EAISG gateway.',
      evaluation.findings,
    );
  }

  function showWarningAlert(evaluation, message) {
    if (!evaluation || !evaluation.warning) return;
    showEaisgAlert('EAISG Warning', message, evaluation.findings, 'warning');
  }

  // ─── Sanitisation helpers ──────────────────────────────────────────────────

  function replaceFirst(text, original, replacement) {
    if (typeof text !== 'string' || !original) return null;
    const index = text.indexOf(original);
    if (index === -1) return null;
    return (
      text.slice(0, index) + replacement + text.slice(index + original.length)
    );
  }

  function rewriteBodyValue(value, original, replacement) {
    if (typeof value === 'string') {
      return replaceFirst(value, original, replacement);
    }

    if (value instanceof URLSearchParams) {
      let changed = false;
      const copy = new URLSearchParams();
      for (const [key, item] of value.entries()) {
        const next = replaceFirst(item, original, replacement);
        if (next !== null) changed = true;
        copy.append(key, next !== null ? next : item);
      }
      return changed ? copy : null;
    }

    if (value instanceof FormData) {
      let changed = false;
      const copy = new FormData();
      for (const [key, item] of value.entries()) {
        if (typeof item === 'string') {
          const next = replaceFirst(item, original, replacement);
          if (next !== null) changed = true;
          copy.append(key, next !== null ? next : item);
        } else {
          copy.append(key, item);
        }
      }
      return changed ? copy : null;
    }

    return null;
  }

  async function applySanitizedFetch(args, evaluation) {
    const [resource, config] = args;
    const { original, sanitized } = evaluation;

    if (config && config.body !== undefined) {
      let rewritten = rewriteBodyValue(config.body, original, sanitized);
      if (rewritten === null && config.body instanceof Blob) {
        try {
          const text = await config.body.text();
          const next = replaceFirst(text, original, sanitized);
          if (next !== null) {
            rewritten = new Blob([next], { type: config.body.type });
          }
        } catch {
          rewritten = null;
        }
      }
      if (rewritten === null) return false;
      args[1] = { ...config, body: rewritten };
      return true;
    }

    if (resource instanceof Request) {
      try {
        const text = await resource.clone().text();
        const next = replaceFirst(text, original, sanitized);
        if (next === null) return false;
        args[0] = new Request(resource, { body: next });
        return true;
      } catch {
        return false;
      }
    }

    return false;
  }


  // --- Endpoint Classification (Prevents telemetry/auth/init false positives) ---
  function parseUrlSafe(rawUrl) {
    try {
      return new URL(String(rawUrl || ''), window.location.origin);
    } catch {
      return null;
    }
  }

  const IGNORED_PATH_PARTS = [
    '/event_logging',
    '/analytics',
    '/telemetry',
    '/statsig',
    '/sentry',
    '/datadog',
    '/ces/v1/',
    '/v1/rgstr',
    '/lat/r',
    '/sentinel/',
    '/api/auth/',
    '/auth/',
    '/cdn-cgi/',
    '/jserror',
    '/conversation/init',
    '/conversation/prepare',
    '/backend-api/accounts',
    '/backend-api/settings',
    '/backend-api/me',
    '/backend-api/models',
    '/backend-api/gizmos',
    '/backend-api/conversations',
    '/rest/event',
    '/rest/analytics',
    '/rest/user',
    '/batchexecute',
  ];

  const IGNORED_HOSTS = [
    'play.google.com',
    'ogads-pa.clients6.google.com',
    'accounts.google.com',
    'browser-intake-datadoghq.com',
    'sentry.io',
    'statsigapi.net',
    'segment.io',
    'api.segment.io',
    'intercom.io',
    'launchdarkly.com',
  ];

  function isIgnoredUrl(rawUrl) {
    const parsed = parseUrlSafe(rawUrl);
    if (!parsed) return false;
    const host = parsed.hostname.toLowerCase();
    const path = parsed.pathname.toLowerCase();

    if (IGNORED_HOSTS.some((h) => host === h || host.endsWith('.' + h))) {
      return true;
    }
    if (path === '/log' || path.endsWith('/log')) {
      return true;
    }
    return IGNORED_PATH_PARTS.some((part) => path.includes(part));
  }

  function isPromptEndpoint(rawUrl, platform) {
    if (platform === 'Unknown AI') return false;
    if (isIgnoredUrl(rawUrl)) return false;

    const parsed = parseUrlSafe(rawUrl);
    if (!parsed) return false;
    const path = parsed.pathname.toLowerCase();

    switch (platform) {
      case 'ChatGPT':
        return (
          path === '/backend-api/conversation' ||
          path === '/backend-api/f/conversation' ||
          path === '/public-api/conversation' ||
          path.endsWith('/chat/completions') ||
          path.endsWith('/responses')
        );
      case 'Claude':
        return (
          path.endsWith('/completion') ||
          path.endsWith('/retry_completion') ||
          path.endsWith('/append_message') ||
          path.endsWith('/messages') ||
          path.includes('/chat_conversations') ||
          path.includes('/convert_document') ||
          // Main chat page: /chat/<uuid> (some SPAs POST directly to the chat URL)
          path.startsWith('/chat/') ||
          // Staging pages that POST to the above endpoints
          path === '/api/new' ||
          path === '/api/code' ||
          path.endsWith('/api/new') ||
          path.endsWith('/api/code') ||
          // Additional Claude API endpoints
          path === '/api/append_message' ||
          path === '/api/messages' ||
          path === '/api/v1/messages' ||
          path.endsWith('/stop_response') ||
          path.endsWith('/title') ||
          path.endsWith('/upload')
        );
      case 'Perplexity':
        return (
          path.includes('/rest/sse/perplexity_ask') ||
          path.includes('/rest/sse/') ||
          path.includes('/rest/ask') ||
          path.includes('/api/query') ||
          (path.includes('/rest/thread/') && !path.includes('/delete'))
        );
      case 'Gemini':
        return (
          path.includes('streamgenerate') ||
          path.includes('generatecontent')
        );
      case 'Copilot':
        return (
          path.includes('/c/api/conversations') ||
          path.includes('/c/api/chat') ||
          path.includes('/turing/conversation')
        );
      default:
        return false;
    }
  }

  // File uploads are not always sent as FormData. Some providers (e.g.
  // Gemini) stream the raw File/Blob to a dedicated upload endpoint.
  function isLikelyFileUploadUrl(rawUrl) {
    const parsed = parseUrlSafe(rawUrl);
    if (!parsed) return false;
    const host = parsed.hostname.toLowerCase();
    const path = parsed.pathname.toLowerCase();
    if (host.includes('content-push') || host.includes('upload')) return true;
    return (
      path.includes('upload') ||
      path.includes('/files') ||
      path.includes('file-upload') ||
      path.includes('attachments')
    );
  }

  function looksLikeFileContentType(rawType) {
    const type = String(rawType || '').toLowerCase();
    if (!type) return false;
    return (
      type.includes('pdf') ||
      type.includes('word') ||
      type.includes('officedocument') ||
      type.includes('excel') ||
      type.includes('spreadsheet') ||
      type.includes('presentation') ||
      type.includes('csv') ||
      type.includes('octet-stream') ||
      type.includes('image/')
    );
  }

  function looksLikeFileBlob(blob) {
    if (!(blob instanceof Blob)) return false;
    return looksLikeFileContentType(blob.type);
  }

  function isBinaryBody(body) {
    return body instanceof ArrayBuffer || ArrayBuffer.isView(body);
  }

  function headerContentType(headers) {
    try {
      if (!headers) return '';
      if (typeof headers.get === 'function') {
        return String(headers.get('content-type') || '');
      }
      if (Array.isArray(headers)) {
        for (const pair of headers) {
          if (
            Array.isArray(pair) &&
            String(pair[0]).toLowerCase() === 'content-type'
          ) {
            return String(pair[1] || '');
          }
        }
        return '';
      }
      if (typeof headers === 'object') {
        for (const key of Object.keys(headers)) {
          if (key.toLowerCase() === 'content-type') {
            return String(headers[key] || '');
          }
        }
      }
    } catch {}
    return '';
  }

  function fileNameForBlob(blob) {
    // If it's already a File with a name, keep it — this preserves the
    // original extension so the backend validator sees a matching extension/MIME.
    if (blob instanceof File && blob.name) return blob.name;

    const type = String(blob?.type || '').toLowerCase();
    if (type.includes('pdf')) return 'upload.pdf';
    if (type.includes('wordprocessingml') || type.includes('msword')) {
      return 'upload.docx';
    }
    if (type.includes('spreadsheetml') || type.includes('ms-excel')) {
      return 'upload.xlsx';
    }
    if (type.includes('json')) return 'upload.json';
    if (type.includes('text/plain') || type.includes('csv')) return 'upload.txt';
    return 'upload.bin';
  }

  function uploadFilesFromBody(body) {
    if (body instanceof FormData) {
      const files = [];
      for (const [, value] of body.entries()) {
        if (value instanceof File || value instanceof Blob) files.push(value);
      }
      return files;
    }
    if (body instanceof File) return [body];
    return [];
  }

  async function asFile(value) {
    if (value instanceof File) return value;
    // Try to look up original filename from registry (for raw Blob uploads)
    const originalName = await getOriginalFilename(value);
    const name = originalName || (value.name && typeof value.name === 'string' ? value.name : fileNameForBlob(value));
    return new File([value], name, {
      type: value.type || 'application/octet-stream',
    });
  }

  function containsFilePayload(data) {
    if (data instanceof File) return true;
    if (data instanceof Blob) return looksLikeFileBlob(data);
    if (data instanceof FormData) {
      for (const [, value] of data.entries()) {
        if (value instanceof File || value instanceof Blob) return true;
      }
    }
    return false;
  }

  // --- Body Normalization Helpers ---
  function bodyToText(body) {
    if (!body) return '';
    if (typeof body === 'string') return body;
    if (body instanceof URLSearchParams) return body.toString();
    if (body instanceof ArrayBuffer || ArrayBuffer.isView(body)) {
      try {
        return new TextDecoder().decode(body);
      } catch {
        return '';
      }
    }
    return '';
  }

  // --- Gemini StreamGenerate f.req Prompt Extractor ---
  function extractGeminiPrompt(body) {
    let fReqStr = null;

    if (body instanceof FormData) {
      const val = body.get('f.req');
      if (typeof val === 'string') fReqStr = val;
    } else if (body instanceof URLSearchParams) {
      fReqStr = body.get('f.req');
    } else {
      const bodyStr = bodyToText(body);
      if (bodyStr) {
        try {
          const params = new URLSearchParams(bodyStr);
          fReqStr = params.get('f.req');
        } catch {}

        // If raw JSON was sent instead of form-encoded f.req
        if (!fReqStr && bodyStr.trim().startsWith('[')) {
          fReqStr = bodyStr.trim();
        }
      }
    }

    if (!fReqStr) {
      // Check if JSON object format (e.g., generateContent)
      let jsonObj = null;
      if (typeof body === 'string') {
        try { jsonObj = JSON.parse(body); } catch {}
      } else if (body && typeof body === 'object' && !(body instanceof FormData) && !(body instanceof URLSearchParams) && !(body instanceof ArrayBuffer) && !ArrayBuffer.isView(body)) {
        jsonObj = body;
      }
      if (jsonObj && Array.isArray(jsonObj.contents)) {
        const parts = [];
        for (const c of jsonObj.contents) {
          if (c && Array.isArray(c.parts)) {
            for (const p of c.parts) {
              if (typeof p?.text === 'string' && p.text.trim()) parts.push(p.text.trim());
            }
          }
        }
        if (parts.length > 0) return parts[parts.length - 1];
      }
      return '';
    }

    try {
      const outer = JSON.parse(fReqStr);
      let inner = null;
      if (Array.isArray(outer)) {
        for (const item of outer) {
          if (typeof item === 'string' && item.trim().startsWith('[')) {
            try {
              inner = JSON.parse(item);
              break;
            } catch {}
          } else if (Array.isArray(item)) {
            inner = item;
            break;
          }
        }
      }

      if (Array.isArray(inner)) {
        // StreamGenerate shape: [["PROMPT_TEXT", 0, ...], ["en"], ...]
        if (Array.isArray(inner[0]) && typeof inner[0][0] === 'string' && inner[0][0].trim()) {
          return inner[0][0].trim();
        }
        // Nested array shape: [[["PROMPT_TEXT", ...]]]
        if (Array.isArray(inner[0]) && Array.isArray(inner[0][0]) && typeof inner[0][0][0] === 'string' && inner[0][0][0].trim()) {
          return inner[0][0][0].trim();
        }
        // Direct string shape: ["PROMPT_TEXT", ...]
        if (typeof inner[0] === 'string' && inner[0].trim()) {
          return inner[0].trim();
        }
      }
    } catch {}

    return '';
  }

  function extractLastUserMessageText(messages) {
    if (!Array.isArray(messages) || messages.length === 0) return '';
    const userMessages = messages.filter(
      (m) => m && (m.role === 'user' || m?.author?.role === 'user' || (!m.role && !m.author))
    );
    const lastMessage = userMessages[userMessages.length - 1] || messages[messages.length - 1];
    if (!lastMessage) return '';

    if (Array.isArray(lastMessage?.content?.parts)) {
      const textParts = lastMessage.content.parts
        .map((p) => (typeof p === 'string' ? p : (typeof p?.text === 'string' ? p.text : '')))
        .filter((s) => s && s.trim());
      if (textParts.length > 0) return textParts.join('\n').trim();
    }
    if (typeof lastMessage?.content?.text === 'string' && lastMessage.content.text.trim()) {
      return lastMessage.content.text.trim();
    }
    if (typeof lastMessage?.content === 'string' && lastMessage.content.trim()) {
      return lastMessage.content.trim();
    }
    if (Array.isArray(lastMessage?.content)) {
      const textBlocks = lastMessage.content
        .map((b) => (typeof b === 'string' ? b : (typeof b?.text === 'string' ? b.text : '')))
        .filter((s) => s && s.trim());
      if (textBlocks.length > 0) return textBlocks.join('\n').trim();
    }
    if (typeof lastMessage?.text === 'string' && lastMessage.text.trim()) {
      return lastMessage.text.trim();
    }
    return '';
  }

  // --- Strict Structured Prompt Extraction (NO raw JSON/string fallback!) ---
  function extractPrompt(body, url = '', platformOverride = null) {
    if (!body) return '';
    const platform = platformOverride || detectAIModel(url);

    if (platform === 'Gemini') {
      return extractGeminiPrompt(body);
    }

    let bodyObj = null;
    if (typeof body === 'string') {
      try {
        bodyObj = JSON.parse(body);
      } catch {
        return '';
      }
    } else if (body instanceof ArrayBuffer || ArrayBuffer.isView(body)) {
      const text = bodyToText(body);
      if (!text) return '';
      try {
        bodyObj = JSON.parse(text);
      } catch {
        return '';
      }
    } else if (
      typeof body === 'object' &&
      !(body instanceof FormData) &&
      !(body instanceof URLSearchParams)
    ) {
      bodyObj = body;
    }

    if (!bodyObj || typeof bodyObj !== 'object') return '';

    if (platform === 'Perplexity') {
      if (typeof bodyObj.query_str === 'string' && bodyObj.query_str.trim()) return bodyObj.query_str.trim();
      if (bodyObj.params && typeof bodyObj.params.query_str === 'string' && bodyObj.params.query_str.trim()) return bodyObj.params.query_str.trim();
      if (bodyObj.params && typeof bodyObj.params.query === 'string' && bodyObj.params.query.trim()) return bodyObj.params.query.trim();
      if (typeof bodyObj.query === 'string' && bodyObj.query.trim()) return bodyObj.query.trim();
      if (typeof bodyObj.search_term === 'string' && bodyObj.search_term.trim()) return bodyObj.search_term.trim();
      return '';
    }

    if (platform === 'ChatGPT') {
      const msgText = extractLastUserMessageText(bodyObj.messages);
      if (msgText) return msgText;
      if (typeof bodyObj.input === 'string' && bodyObj.input.trim()) return bodyObj.input.trim();
      return '';
    }

    if (platform === 'Claude') {
      const claudeParts = [];
      if (typeof bodyObj.prompt === 'string' && bodyObj.prompt.trim()) {
        claudeParts.push(bodyObj.prompt.trim());
      }
      if (bodyObj.completion && typeof bodyObj.completion.prompt === 'string' && bodyObj.completion.prompt.trim()) {
        claudeParts.push(bodyObj.completion.prompt.trim());
      }
      const msgText = extractLastUserMessageText(bodyObj.messages);
      if (msgText) {
        claudeParts.push(msgText);
      }
      const attachmentLists = [
        ...(Array.isArray(bodyObj.attachments) ? bodyObj.attachments : []),
        ...(Array.isArray(bodyObj.completion?.attachments) ? bodyObj.completion.attachments : []),
      ];
      for (const att of attachmentLists) {
        if (att && typeof att.extracted_content === 'string' && att.extracted_content.trim()) {
          claudeParts.push(att.extracted_content.trim());
        } else if (att && typeof att.content === 'string' && att.content.trim()) {
          claudeParts.push(att.content.trim());
        } else if (att && typeof att.text === 'string' && att.text.trim()) {
          claudeParts.push(att.text.trim());
        }
      }
      if (claudeParts.length === 0) {
        if (typeof bodyObj.content === 'string' && bodyObj.content.trim()) {
          claudeParts.push(bodyObj.content.trim());
        } else if (Array.isArray(bodyObj.content)) {
          const blocks = bodyObj.content
            .map((b) => (typeof b === 'string' ? b : (typeof b?.text === 'string' ? b.text : '')))
            .filter((s) => s && s.trim());
          if (blocks.length > 0) claudeParts.push(blocks.join('\n').trim());
        } else if (typeof bodyObj.text === 'string' && bodyObj.text.trim()) {
          claudeParts.push(bodyObj.text.trim());
        }
      }
      return claudeParts.join('\n\n');
    }

    if (platform === 'Copilot') {
      if (bodyObj.event === 'send' && Array.isArray(bodyObj.content)) {
        const parts = bodyObj.content
          .map((c) => (typeof c?.text === 'string' ? c.text : ''))
          .filter((s) => s && s.trim());
        if (parts.length > 0) return parts.join('\n').trim();
      }
      if (Array.isArray(bodyObj.arguments) && bodyObj.arguments[0]?.messages) {
        const msgText = extractLastUserMessageText(bodyObj.arguments[0].messages);
        if (msgText) return msgText;
      }
      const msgText = extractLastUserMessageText(bodyObj.messages);
      if (msgText) return msgText;
      if (typeof bodyObj.prompt === 'string' && bodyObj.prompt.trim()) return bodyObj.prompt.trim();
      if (typeof bodyObj.text === 'string' && bodyObj.text.trim()) return bodyObj.text.trim();
      return '';
    }

    return '';
  }

  // --- 1. File Upload Listeners ---
  document.addEventListener('change', async (event) => {
    const target = event.target;
    if (
      target &&
      target.tagName === 'INPUT' &&
      target.type === 'file' &&
      target.files &&
      target.files.length > 0
    ) {
      for (const file of Array.from(target.files)) {
        await registerFile(file);
        const eaisgResult = await checkFileWithEAISG(file, detectAIModel());
        const evaluation = evaluateFileResult(eaisgResult);

        if (evaluation.block) {
          showDecisionAlert(evaluation, 'EAISG Security Alert');
          target.value = '';
          return;
        }
      }
    }
  }, true);

  document.addEventListener('drop', async (event) => {
    if (
      event.dataTransfer &&
      event.dataTransfer.files &&
      event.dataTransfer.files.length > 0
    ) {
      for (const file of Array.from(event.dataTransfer.files)) {
        await registerFile(file);
        const eaisgResult = await checkFileWithEAISG(file, detectAIModel());
        const evaluation = evaluateFileResult(eaisgResult);

        if (evaluation.block) {
          // The page may already have accepted the drop; the fetch/XHR
          // interceptors independently block the actual upload.
          event.preventDefault();
          event.stopPropagation();
          showDecisionAlert(
            evaluation,
            'EAISG Security Alert',
          );
          return;
        }
      }
    }
  }, true);

  // --- 1b. Form Submit Interceptor ---
  // Intercept form submissions to AI providers so file uploads via <form>
  // are scanned before leaving the browser.
  document.addEventListener('submit', async (event) => {
    const form = event.target;
    if (!(form instanceof HTMLFormElement)) return;
    const actionUrl = form.action || window.location.href;
    const platform = detectAIModel(actionUrl);
    if (platform === 'Unknown AI' || isIgnoredUrl(actionUrl)) return;

    // Check if form contains file inputs with files.
    const fileInputs = form.querySelectorAll('input[type="file"]');
    let hasFiles = false;
    for (const input of fileInputs) {
      if (input.files && input.files.length > 0) {
        hasFiles = true;
        break;
      }
    }
    if (!hasFiles) return;

    // Block the form submission while we scan.
    event.preventDefault();
    event.stopPropagation();

    try {
      for (const input of fileInputs) {
        if (input.files && input.files.length > 0) {
          for (const file of Array.from(input.files)) {
            await registerFile(file);
            const eaisgResult = await checkFileWithEAISG(file, platform);
            const evaluation = evaluateFileResult(eaisgResult);
            if (evaluation.block) {
              showDecisionAlert(evaluation, 'EAISG Security Alert');
              return;
            }
          }
        }
      }
      // All files clean — allow the form to submit normally.
      form.submit();
    } catch (error) {
      showEaisgAlert(
        'EAISG Security Alert',
        'The EAISG extension could not verify this file upload, so it was blocked.',
        [],
      );
    }
  }, true);

  // --- 2. Fetch Interceptor ---
  window.fetch = async (...args) => {
    const [resource, config] = args;
    let url = '';
    if (typeof resource === 'string') {
      url = resource;
    } else if (resource instanceof Request) {
      url = resource.url;
    } else if (resource && typeof resource.toString === 'function') {
      url = resource.toString();
    }

    const method = (config?.method || (resource instanceof Request ? resource.method : 'GET')).toUpperCase();
    const platform = detectAIModel(url);

    if (platform !== 'Unknown AI' && (method === 'POST' || method === 'PUT' || method === 'PATCH')) {
      try {
        let body = config?.body;
      if (body === undefined && resource instanceof Request) {
        try {
          const clone = resource.clone();
          const contentType = (
            clone.headers.get('content-type') || ''
          ).toLowerCase();
          if (contentType.includes('multipart/form-data')) {
            body = await clone.formData();
          } else if (
            isLikelyFileUploadUrl(url) ||
            looksLikeFileContentType(contentType)
          ) {
            body = await clone.blob();
          } else {
            body = await clone.text();
          }
        } catch {}
      } else if (
        body instanceof Blob &&
        !(body instanceof File) &&
        !isLikelyFileUploadUrl(url) &&
        !looksLikeFileBlob(body)
      ) {
        try {
          body = await body.text();
        } catch {}
      }

      if (body) {
        // Check file uploads on non-ignored URLs. A file that cannot be
        // classified (network error, timeout, auth failure) is blocked.
        const rawFileBody =
          body instanceof Blob &&
          (body instanceof File ||
            isLikelyFileUploadUrl(url) ||
            looksLikeFileBlob(body));
        const rawBinaryBody =
          isBinaryBody(body) && isLikelyFileUploadUrl(url);

        let uploadFiles = [];
        if (rawFileBody) {
          uploadFiles = [await asFile(body)];
        } else if (rawBinaryBody) {
          uploadFiles = [
            await asFile(
              new Blob([body], {
                type:
                  headerContentType(config?.headers) ||
                  (resource instanceof Request
                    ? resource.headers.get('content-type') || ''
                    : '') ||
                  'application/octet-stream',
              }),
            ),
          ];
        } else if (body instanceof FormData && !isIgnoredUrl(url)) {
          const filesFromForm = uploadFilesFromBody(body);
          uploadFiles = [];
          for (const f of filesFromForm) {
            uploadFiles.push(await asFile(f));
          }
        }

        if (uploadFiles.length > 0 && !isIgnoredUrl(url)) {
          for (const file of uploadFiles) {
            const eaisgResult = await checkFileWithEAISG(file, platform);
            const evaluation = evaluateFileResult(eaisgResult);

            if (evaluation.block) {
              showDecisionAlert(evaluation, 'EAISG Security Alert');
              return Promise.reject(new Error('EAISG Blocked File Upload'));
            }
          }
        }

        // Only inspect prompts on actual prompt-submission endpoints
        if (isPromptEndpoint(url, platform)) {
          const promptText = extractPrompt(body, url, platform);
          if (promptText && promptText.length >= 3) {
            const eaisgResult = await checkPromptWithEAISG(promptText, platform);
            const evaluation = evaluatePromptResult(eaisgResult, promptText);

            if (evaluation.block) {
              console.warn(`[EAISG] ${platform} request blocked by gateway.`);
              showDecisionAlert(evaluation, 'EAISG Security Alert');
              return Promise.reject(new Error('EAISG Blocked Request'));
            }

            showWarningAlert(
              evaluation,
              'This prompt was allowed with a warning. Sensitive content may leave the organisation.',
            );

            if (evaluation.sanitized) {
              const applied = await applySanitizedFetch(args, evaluation);
              if (!applied) {
                showEaisgAlert(
                  'EAISG Security Alert',
                  'The gateway required sanitisation, but this request could not be rewritten safely. The request was blocked.',
                  evaluation.findings,
                );
                return Promise.reject(new Error('EAISG Sanitisation Failed'));
              }
            }
          }
        }
      }
      } catch (error) {
        // Never send an unchecked body because our own inspection threw.
        showEaisgAlert(
          'EAISG Security Alert',
          'The EAISG extension could not verify this request, so it was blocked. Refresh the page and try again.',
          [],
        );
        return Promise.reject(new Error('EAISG Verification Failed'));
      }
    }

    return originalFetch(...args);
  };

  // --- 2b. Beacon guard ---
  // sendBeacon is synchronous and cannot be scanned in flight, so a beacon
  // carrying a file is dropped rather than sent unchecked.
  try {
    if (typeof navigator.sendBeacon === 'function') {
      const originalSendBeacon = navigator.sendBeacon.bind(navigator);
      navigator.sendBeacon = function(url, data) {
        try {
          const platform = detectAIModel(String(url || ''));
          if (
            platform !== 'Unknown AI' &&
            !isIgnoredUrl(url) &&
            containsFilePayload(data)
          ) {
            showEaisgAlert(
              'EAISG Security Alert',
              'A background file upload was blocked because it could not be scanned before sending.',
              [],
            );
            return false;
          }
        } catch {}
        return originalSendBeacon(url, data);
      };
    }
  } catch {
    // If the beacon API cannot be wrapped, the fetch/XHR interceptors still
    // cover normal uploads.
  }

  // --- 3. XMLHttpRequest Interceptor ---
  XMLHttpRequest.prototype.open = function(method, url) {
    this._eaisgMethod = typeof method === 'string' ? method.toUpperCase() : 'GET';
    this._url = typeof url === 'string' ? url : (url ? url.toString() : '');
    return originalXHROpen.apply(this, arguments);
  };

  const originalXHRSetRequestHeader = XMLHttpRequest.prototype.setRequestHeader;
  XMLHttpRequest.prototype.setRequestHeader = function(name, value) {
    if (String(name).toLowerCase() === 'content-type') {
      this._eaisgContentType = String(value);
    }
    return originalXHRSetRequestHeader.apply(this, arguments);
  };

  XMLHttpRequest.prototype.send = function(body) {
    const url = this._url || '';
    const method = this._eaisgMethod || 'GET';
    const platform = detectAIModel(url);

    if (platform !== 'Unknown AI' && (method === 'POST' || method === 'PUT' || method === 'PATCH') && body && !isIgnoredUrl(url)) {
      const hasFileForm = body instanceof FormData;
      const hasRawFile =
        body instanceof Blob &&
        (body instanceof File ||
          isLikelyFileUploadUrl(url) ||
          looksLikeFileBlob(body));
      const hasRawBinary =
        isBinaryBody(body) && isLikelyFileUploadUrl(url);
      const shouldCheckPrompt = isPromptEndpoint(url, platform);

      if (hasFileForm || hasRawFile || hasRawBinary || shouldCheckPrompt) {
        const xhr = this;

        const abortXhr = () => {
          try {
            Object.defineProperty(xhr, 'readyState', { value: 4, configurable: true });
            Object.defineProperty(xhr, 'status', { value: 0, configurable: true });
            Object.defineProperty(xhr, 'statusText', { value: 'EAISG Blocked', configurable: true });
          } catch {}
          xhr.dispatchEvent(new Event('readystatechange'));
          xhr.dispatchEvent(new ProgressEvent('error'));
          xhr.dispatchEvent(new ProgressEvent('loadend'));
        };

        const processXHR = async () => {
          let blocked = false;
          let nextBody = body;
          try {
            if (hasFileForm || hasRawFile || hasRawBinary) {
              let uploadFiles = [];
              if (hasFileForm) {
                const filesFromForm = uploadFilesFromBody(body);
                uploadFiles = [];
                for (const f of filesFromForm) {
                  uploadFiles.push(await asFile(f));
                }
              } else if (hasRawFile) {
                uploadFiles = [await asFile(body)];
              } else {
                uploadFiles = [
                  await asFile(
                    new Blob([body], {
                      type:
                        xhr._eaisgContentType ||
                        'application/octet-stream',
                    }),
                  ),
                ];
              }

              for (const file of uploadFiles) {
                const eaisgResult = await checkFileWithEAISG(file, platform);
                const evaluation = evaluateFileResult(eaisgResult);

                if (evaluation.block) {
                  blocked = true;
                  showDecisionAlert(evaluation, 'EAISG Security Alert');
                  break;
                }
              }
            }

            if (!blocked && shouldCheckPrompt) {
              let normalizedBody = body;
              if (
                body instanceof Blob &&
                !(body instanceof File) &&
                !isLikelyFileUploadUrl(url) &&
                !looksLikeFileBlob(body)
              ) {
                try {
                  normalizedBody = await body.text();
                } catch {
                  blocked = true;
                }
              }
              const promptText = blocked
                ? ''
                : extractPrompt(normalizedBody, url, platform);

              if (promptText && promptText.length >= 3) {
                const eaisgResult = await checkPromptWithEAISG(promptText, platform);
                const evaluation = evaluatePromptResult(eaisgResult, promptText);

                if (evaluation.block) {
                  blocked = true;
                  console.warn(`[EAISG XHR] ${platform} request blocked by gateway.`);
                  showDecisionAlert(evaluation, 'EAISG Security Alert');
                } else {
                  showWarningAlert(
                    evaluation,
                    'This prompt was allowed with a warning. Sensitive content may leave the organisation.',
                  );

                  if (evaluation.sanitized) {
                    const rewritten = rewriteBodyValue(
                      body,
                      evaluation.original,
                      evaluation.sanitized,
                    );
                    if (rewritten === null) {
                      blocked = true;
                      showEaisgAlert(
                        'EAISG Security Alert',
                        'The gateway required sanitisation, but this request body could not be rewritten safely. The request was blocked.',
                        evaluation.findings,
                      );
                    } else {
                      nextBody = rewritten;
                    }
                  }
                }
              }
            }
          } catch (e) {
            // Any unexpected verification error must fail closed.
            blocked = true;
            console.error('[EAISG XHR] Verification failed:', e);
          }

          if (blocked) {
            abortXhr();
            return;
          }

          originalXHRSend.call(xhr, nextBody);
        };

        processXHR();
        return;
      }
    }

    return originalXHRSend.call(this, body);
  };

  // --- 4. WebSocket Interceptor ---
// Per-socket send queues ensure messages are verified in order and none
// bypass the check. Verification runs synchronously in the event loop;
// if it fails or blocks, the original frame is dropped.
const wsQueues = new WeakMap();

function enqueueWsSend(ws, frame) {
  if (!wsQueues.has(ws)) {
    wsQueues.set(ws, { queue: [], processing: false });
  }
  const state = wsQueues.get(ws);
  return new Promise((resolve, reject) => {
    state.queue.push({ frame, resolve, reject });
    if (!state.processing) {
      processWsQueue(ws, state);
    }
  });
}

async function processWsQueue(ws, state) {
  state.processing = true;
  while (state.queue.length > 0) {
    const { frame, resolve, reject } = state.queue.shift();
    try {
      const shouldSend = await verifyAndMaybeRewriteWsFrame(ws, frame);
      if (shouldSend) {
        originalWebSocketSend.call(ws, shouldSend);
        resolve(true);
      } else {
        // Blocked or failed — frame dropped.
        reject(new Error('EAISG Blocked'));
      }
    } catch (e) {
      reject(e);
    }
  }
  state.processing = false;
}

async function verifyAndMaybeRewriteWsFrame(ws, data) {
  const wsUrl = ws.url || '';
  const platform = detectAIModel(wsUrl);

  if (typeof data !== 'string' || (platform !== 'Perplexity' && platform !== 'Copilot')) {
    return data; // Pass through binary/other platforms unchecked.
  }

  let promptText = '';
  try {
    if (data.startsWith('42')) {
      const bracketIdx = data.indexOf('[');
      if (bracketIdx !== -1) {
        const parsed = JSON.parse(data.substring(bracketIdx));
        if (Array.isArray(parsed) && parsed.length >= 2) {
          const eventName = String(parsed[0] || '').toLowerCase();
          const payload = parsed[1];
          if (platform === 'Perplexity' && (eventName.includes('ask') || eventName.includes('query'))) {
            if (typeof payload === 'string') {
              promptText = payload.trim();
            } else if (payload && typeof payload === 'object') {
              promptText = extractPrompt(payload, wsUrl, 'Perplexity');
            }
          } else if (payload && typeof payload === 'object') {
            promptText = extractPrompt(payload, wsUrl, platform);
          }
        }
      }
    } else if (data.trim().startsWith('{')) {
      const parsed = JSON.parse(data);
      if (parsed && typeof parsed === 'object') {
        promptText = extractPrompt(parsed, wsUrl, platform);
      }
    }
  } catch {}

  if (!promptText || promptText.length < 3) {
    return data; // Nothing to verify.
  }

  try {
    const eaisgResult = await checkPromptWithEAISG(promptText, platform);
    const evaluation = evaluatePromptResult(eaisgResult, promptText);

    if (evaluation.block) {
      console.warn(`[EAISG WS] ${platform} request blocked by gateway.`);
      showDecisionAlert(evaluation, 'EAISG Security Alert');
      return null; // Blocked.
    }

    showWarningAlert(
      evaluation,
      'This prompt was allowed with a warning. Sensitive content may leave the organisation.',
    );

    if (evaluation.sanitized) {
      const sanitizedData = data.replace(promptText, evaluation.sanitized);
      if (sanitizedData === data) {
        showEaisgAlert(
          'EAISG Security Alert',
          'The gateway required sanitisation, but this WebSocket message could not be rewritten safely. The message was blocked.',
          evaluation.findings,
        );
        return null; // Blocked.
      }
      return sanitizedData;
    }
    return data;
  } catch (e) {
    showEaisgAlert(
      'EAISG Security Alert',
      'The EAISG gateway could not verify this WebSocket message, so it was blocked.',
      [],
    );
    return null; // Fail closed on error.
  }
}

WebSocket.prototype.send = function(data) {
  enqueueWsSend(this, data).catch(() => {});
};

  console.log('[EAISG] Multi-Agent Security Gateway Interceptor Active.');
}
