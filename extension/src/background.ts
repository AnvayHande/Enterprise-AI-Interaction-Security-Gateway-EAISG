/// <reference types="chrome" />

// ─────────────────────────────────────────────────────────────────────────────
// EAISG browser-extension service worker
//
// Security invariants:
//   * No built-in credentials and no password persisted anywhere.
//   * Tokens live in chrome.storage.session (memory only) and are restored
//     across service-worker restarts while the browser session is alive.
//   * Every gateway call fails closed: a timeout, network error, expired
//     session or unexpected response is reported to the page as a failure so
//     the interceptor can block the outbound prompt/file.
// ─────────────────────────────────────────────────────────────────────────────

const API_BASE = (
  import.meta.env.VITE_EAISG_API_BASE || 'http://127.0.0.1:8000'
).replace(/\/+$/, '');

const SESSION_KEY = 'eaisg_session';
const LAST_USERNAME_KEY = 'eaisg_last_username';
const PROMPT_TIMEOUT_MS = 9_000;
const FILE_TIMEOUT_MS = 25_000;
const AUTH_TIMEOUT_MS = 8_000;

interface Profile {
  id?: number;
  username: string;
  role: string;
}

interface StoredSession {
  accessToken: string;
  refreshToken: string;
  profile: Profile;
}

interface GatewayResult<T = unknown> {
  success: boolean;
  data?: T;
  error?: string;
  authRequired?: boolean;
}

let memorySession: StoredSession | null = null;
let refreshInFlight: Promise<StoredSession | null> | null = null;

// ─────────────────────────────────────────────────────────────────────────────
// Session storage helpers
// ─────────────────────────────────────────────────────────────────────────────

function hasSessionStorage(): boolean {
  try {
    return typeof chrome !== 'undefined' && !!chrome.storage?.session;
  } catch {
    return false;
  }
}

async function readSession(): Promise<StoredSession | null> {
  if (!hasSessionStorage()) return memorySession;

  return new Promise((resolve) => {
    try {
      chrome.storage.session.get([SESSION_KEY], (result) => {
        if (chrome.runtime.lastError) {
          resolve(memorySession);
          return;
        }
        const stored = result?.[SESSION_KEY] as StoredSession | undefined;
        memorySession = stored ?? null;
        resolve(memorySession);
      });
    } catch {
      resolve(memorySession);
    }
  });
}

async function writeSession(session: StoredSession): Promise<void> {
  memorySession = session;
  if (!hasSessionStorage()) return;

  await new Promise<void>((resolve) => {
    try {
      chrome.storage.session.set({ [SESSION_KEY]: session }, () => {
        void chrome.runtime.lastError;
        resolve();
      });
    } catch {
      resolve();
    }
  });
}

async function clearSession(): Promise<void> {
  memorySession = null;
  if (!hasSessionStorage()) return;

  await new Promise<void>((resolve) => {
    try {
      chrome.storage.session.remove([SESSION_KEY], () => {
        void chrome.runtime.lastError;
        resolve();
      });
    } catch {
      resolve();
    }
  });
}

async function rememberUsername(username: string): Promise<void> {
  try {
    if (typeof chrome !== 'undefined' && chrome.storage?.local) {
      await chrome.storage.local.set({ [LAST_USERNAME_KEY]: username });
    }
  } catch {
    // Remembering the username is a convenience, never a security control.
  }
}

async function readLastUsername(): Promise<string> {
  try {
    if (typeof chrome !== 'undefined' && chrome.storage?.local) {
      const result = await chrome.storage.local.get([LAST_USERNAME_KEY]);
      return typeof result?.[LAST_USERNAME_KEY] === 'string'
        ? result[LAST_USERNAME_KEY]
        : '';
    }
  } catch {
    // Ignore storage errors.
  }
  return '';
}

// ─────────────────────────────────────────────────────────────────────────────
// HTTP helpers
// ─────────────────────────────────────────────────────────────────────────────

async function apiFetch(
  path: string,
  init: RequestInit = {},
  timeoutMs: number = PROMPT_TIMEOUT_MS,
): Promise<Response> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(`${API_BASE}${path}`, {
      ...init,
      signal: controller.signal,
    });
  } finally {
    clearTimeout(timer);
  }
}

async function readErrorMessage(response: Response): Promise<string> {
  try {
    const payload = await response.json();
    const detail = payload?.detail ?? payload?.message;
    if (typeof detail === 'string' && detail.trim()) return detail;

    const errors = Array.isArray(detail)
      ? detail
      : Array.isArray(payload?.details)
        ? payload.details
        : [];
    const messages = errors
      .map((item: { msg?: unknown }) =>
        item && typeof item.msg === 'string' ? item.msg : '',
      )
      .filter(Boolean);
    if (messages.length > 0) return messages.join('; ');
  } catch {
    // Fall through to the status-based message.
  }
  return `The EAISG gateway returned HTTP ${response.status}.`;
}

async function loadProfile(
  accessToken: string,
): Promise<{ profile: Profile | null; unauthorized: boolean }> {
  try {
    const response = await apiFetch(
      '/api/v1/auth/me',
      { headers: { Authorization: `Bearer ${accessToken}` } },
      AUTH_TIMEOUT_MS,
    );
    if (response.status === 401) {
      return { profile: null, unauthorized: true };
    }
    if (!response.ok) {
      return { profile: null, unauthorized: false };
    }
    const data = await response.json();
    return {
      profile: {
        id: typeof data.id === 'number' ? data.id : undefined,
        username: String(data.username || ''),
        role: String(data.role || 'EMPLOYEE').toUpperCase(),
      },
      unauthorized: false,
    };
  } catch {
    return { profile: null, unauthorized: false };
  }
}

function refreshSession(): Promise<StoredSession | null> {
  if (refreshInFlight) return refreshInFlight;

  const run = (async (): Promise<StoredSession | null> => {
    const session = await readSession();
    if (!session?.refreshToken) return null;

    try {
      const response = await apiFetch(
        '/api/v1/auth/refresh',
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ refresh_token: session.refreshToken }),
        },
        AUTH_TIMEOUT_MS,
      );

      if (!response.ok) {
        await clearSession();
        return null;
      }

      const data = await response.json();
      const accessToken = String(data.access_token || '');
      if (!accessToken) {
        await clearSession();
        return null;
      }

      const { profile, unauthorized } = await loadProfile(accessToken);
      if (unauthorized) {
        await clearSession();
        return null;
      }

      const next: StoredSession = {
        accessToken,
        refreshToken: String(data.refresh_token || session.refreshToken),
        profile: profile ?? session.profile,
      };
      await writeSession(next);
      return next;
    } catch {
      // A transient outage must not destroy a still-valid session. The caller
      // reports the failure and the page blocks the outbound request.
      return null;
    }
  })();

  refreshInFlight = run;
  void run.finally(() => {
    if (refreshInFlight === run) refreshInFlight = null;
  });
  return run;
}

async function authorizedFetch(
  path: string,
  init: RequestInit,
  timeoutMs: number = PROMPT_TIMEOUT_MS,
): Promise<
  | { response: Response; authRequired: false }
  | { response: null; authRequired: boolean; error: string }
> {
  let session = await readSession();
  if (!session) {
    return {
      response: null,
      authRequired: true,
      error: 'Sign in from the EAISG extension before using AI tools.',
    };
  }

  const send = (token: string): Promise<Response> => {
    const headers = new Headers(init.headers || {});
    headers.set('Authorization', `Bearer ${token}`);
    return apiFetch(path, { ...init, headers }, timeoutMs);
  };

  let response: Response;
  try {
    response = await send(session.accessToken);
  } catch {
    return {
      response: null,
      authRequired: false,
      error: 'The EAISG gateway is unreachable. The request was blocked.',
    };
  }

  if (response.status === 401) {
    session = await refreshSession();
    if (!session) {
      return {
        response: null,
        authRequired: true,
        error: 'Your EAISG session expired. Sign in again and retry.',
      };
    }
    try {
      response = await send(session.accessToken);
    } catch {
      return {
        response: null,
        authRequired: false,
        error: 'The EAISG gateway is unreachable. The request was blocked.',
      };
    }
  }

  return { response, authRequired: false };
}

// ─────────────────────────────────────────────────────────────────────────────
// Authentication
// ─────────────────────────────────────────────────────────────────────────────

async function loginToBackend(
  username: string,
  password: string,
): Promise<{ success: boolean; error?: string }> {
  if (!username || !password) {
    return { success: false, error: 'Enter your username and password.' };
  }

  try {
    const response = await apiFetch(
      '/api/v1/auth/login',
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
        body: new URLSearchParams({ username, password }),
      },
      10_000,
    );

    if (!response.ok) {
      return { success: false, error: await readErrorMessage(response) };
    }

    const data = await response.json();
    if (!data.access_token || !data.refresh_token) {
      return {
        success: false,
        error: 'The gateway returned an invalid session.',
      };
    }

    const { profile } = await loadProfile(String(data.access_token));
    const finalProfile: Profile = profile ?? {
      username,
      role: 'UNKNOWN',
    };

    await writeSession({
      accessToken: String(data.access_token),
      refreshToken: String(data.refresh_token),
      profile: finalProfile,
    });
    await rememberUsername(finalProfile.username);
    return { success: true };
  } catch {
    return {
      success: false,
      error: 'Cannot reach the EAISG gateway. Check that the backend is running.',
    };
  }
}

async function logoutFromBackend(): Promise<void> {
  const session = await readSession();
  if (session?.refreshToken) {
    try {
      await apiFetch(
        `/api/v1/auth/logout?refresh_token=${encodeURIComponent(session.refreshToken)}`,
        { method: 'POST' },
        5_000,
      );
    } catch {
      // Local sign-out must succeed even if the backend is unreachable.
    }
  }
  await clearSession();
}

async function getProfileState(): Promise<{
  success: boolean;
  authenticated: boolean;
  username: string;
  role: string;
  lastUsername: string;
}> {
  const lastUsername = await readLastUsername();
  let session = await readSession();
  if (!session) {
    return {
      success: false,
      authenticated: false,
      username: '',
      role: '',
      lastUsername,
    };
  }

  let profile = session.profile;
  if (!profile?.username || profile.role === 'UNKNOWN') {
    const loaded = await loadProfile(session.accessToken);
    if (loaded.unauthorized) {
      session = await refreshSession();
      profile = session?.profile ?? profile;
    } else if (loaded.profile) {
      profile = loaded.profile;
      await writeSession({ ...session, profile });
    }
  }

  if (!session || !profile?.username) {
    return {
      success: false,
      authenticated: false,
      username: '',
      role: '',
      lastUsername,
    };
  }

  return {
    success: true,
    authenticated: true,
    username: profile.username,
    role: profile.role,
    lastUsername,
  };
}

// ─────────────────────────────────────────────────────────────────────────────
// Analysis
// ─────────────────────────────────────────────────────────────────────────────

function resolveModelName(aiModel?: string): string | undefined {
  if (!aiModel || aiModel === 'Unknown AI') return undefined;
  return aiModel;
}

async function analyzePrompt(
  payload: { prompt: string; aiModel?: string },
  sendResponse: (response: GatewayResult) => void,
): Promise<void> {
  if (typeof payload.prompt !== 'string' || payload.prompt.length === 0) {
    sendResponse({ success: false, error: 'No prompt content was received.' });
    return;
  }

  const result = await authorizedFetch(
    '/api/v1/analyze/prompt',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        prompt: payload.prompt,
        ai_model: resolveModelName(payload.aiModel),
        destination_id: 1,
      }),
    },
    PROMPT_TIMEOUT_MS,
  );

  if (!result.response) {
    sendResponse({
      success: false,
      authRequired: result.authRequired,
      error: result.error,
    });
    return;
  }

  if (!result.response.ok) {
    sendResponse({
      success: false,
      error: await readErrorMessage(result.response),
    });
    return;
  }

  try {
    sendResponse({ success: true, data: await result.response.json() });
  } catch {
    sendResponse({
      success: false,
      error: 'The EAISG gateway returned an unreadable response.',
    });
  }
}

function b64toBlob(
  b64Data: string,
  contentType: string = '',
  sliceSize: number = 512,
): Blob {
  const byteCharacters = atob(b64Data);
  const byteArrays: BlobPart[] = [];

  for (let offset = 0; offset < byteCharacters.length; offset += sliceSize) {
    const slice = byteCharacters.slice(offset, offset + sliceSize);
    const byteNumbers = new Array<number>(slice.length);
    for (let i = 0; i < slice.length; i += 1) {
      byteNumbers[i] = slice.charCodeAt(i);
    }
    byteArrays.push(new Uint8Array(byteNumbers));
  }

  return new Blob(byteArrays, { type: contentType });
}

async function analyzeFile(
  payload: {
    fileName: string;
    fileType: string;
    fileData: string;
    aiModel?: string;
    destinationId?: number;
  },
  sendResponse: (response: GatewayResult) => void,
): Promise<void> {
  try {
    if (!payload.fileData || !payload.fileName) {
      sendResponse({ success: false, error: 'No file content was received.' });
      return;
    }

    const blob = b64toBlob(payload.fileData, payload.fileType);
    const formData = new FormData();
    // destination_id is a fallback; the gateway resolves by ai_model name first,
    // then falls back to this ID, then to any active destination.
    formData.append('destination_id', String(payload.destinationId ?? 1));
    const model = resolveModelName(payload.aiModel);
    if (model) formData.append('ai_model', model);
    formData.append('file', blob, payload.fileName);

    const result = await authorizedFetch(
      '/api/v1/analyze/file',
      { method: 'POST', body: formData },
      FILE_TIMEOUT_MS,
    );

    if (!result.response) {
      sendResponse({
        success: false,
        authRequired: result.authRequired,
        error: result.error,
      });
      return;
    }

    if (!result.response.ok) {
      sendResponse({
        success: false,
        error: await readErrorMessage(result.response),
      });
      return;
    }

    try {
      sendResponse({ success: true, data: await result.response.json() });
    } catch {
      sendResponse({
        success: false,
        error: 'The EAISG gateway returned an unreadable response.',
      });
    }
  } catch (error) {
    console.error('[EAISG] File analysis failed:', error);
    sendResponse({ success: false, error: 'File analysis failed.' });
  }
}

async function getRecentActivity(
  sendResponse: (response: GatewayResult<unknown[]>) => void,
): Promise<void> {
  const activity = await authorizedFetch(
    '/api/v1/dashboard/requests?limit=5',
    { method: 'GET' },
    AUTH_TIMEOUT_MS,
  );

  if (!activity.response) {
    sendResponse({
      success: false,
      authRequired: activity.authRequired,
      error: activity.error,
    });
    return;
  }

  if (!activity.response.ok) {
    sendResponse({
      success: false,
      error: await readErrorMessage(activity.response),
    });
    return;
  }

  const destinationsResult = await authorizedFetch(
    '/api/v1/settings/destinations',
    { method: 'GET' },
    AUTH_TIMEOUT_MS,
  );

  const requests = await activity.response.json();
  const destinations =
    destinationsResult.response?.ok ? await destinationsResult.response.json() : [];

  const destinationMap: Record<number, { name?: string; provider?: string }> = {};
  for (const destination of destinations ?? []) {
    destinationMap[destination.id] = destination;
  }

  const merged = (Array.isArray(requests) ? requests : []).map(
    (request: Record<string, unknown>) => ({
      ...request,
      destination:
        destinationMap[Number(request.destination_id)] || {
          name: String(request.ai_model || 'AI Model'),
          provider: String(request.ai_model || 'AI Model'),
        },
    }),
  );

  sendResponse({ success: true, data: merged });
}

// ─────────────────────────────────────────────────────────────────────────────
// Message routing
// ─────────────────────────────────────────────────────────────────────────────

async function routeMessage(
  request: { type?: string; payload?: Record<string, unknown> },
  sendResponse: (response: unknown) => void,
): Promise<void> {
  switch (request.type) {
    case 'GET_USER_PROFILE':
      sendResponse(await getProfileState());
      return;
    case 'LOGIN_USER': {
      const payload = request.payload ?? {};
      const username = typeof payload.username === 'string' ? payload.username : '';
      const password = typeof payload.password === 'string' ? payload.password : '';
      const result = await loginToBackend(username, password);
      sendResponse(result);
      return;
    }
    case 'LOGOUT_USER':
      await logoutFromBackend();
      sendResponse({ success: true });
      return;
    case 'ANALYZE_PROMPT':
      await analyzePrompt(
        (request.payload ?? {}) as { prompt: string; aiModel?: string },
        sendResponse,
      );
      return;
    case 'ANALYZE_FILE':
      await analyzeFile(
        (request.payload ?? {}) as {
          fileName: string;
          fileType: string;
          fileData: string;
          aiModel?: string;
        },
        sendResponse,
      );
      return;
    case 'GET_RECENT_ACTIVITY':
      await getRecentActivity(
        sendResponse as (response: GatewayResult<unknown[]>) => void,
      );
      return;
    default:
      sendResponse({ success: false, error: 'Unsupported extension message.' });
  }
}

chrome.runtime.onMessage.addListener((request, _sender, sendResponse) => {
  routeMessage(request, sendResponse).catch(() => {
    // A handler must always answer; otherwise the content-script callback
    // receives `undefined` and the page has to guess what happened.
    try {
      sendResponse({
        success: false,
        error:
          'The EAISG extension could not process this request, so it was blocked.',
      });
    } catch {
      // The message channel is already gone; nothing else to do.
    }
  });
  return true;
});

// Best-effort session restore; the interceptor still fails closed if this has
// not completed before the first prompt is submitted.
void getProfileState();
