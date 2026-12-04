const BASE_URL = '/api/v1';
const ACCESS_TOKEN_KEY = 'access_token';
const REFRESH_TOKEN_KEY = 'refresh_token';

export class APIError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
    this.name = 'APIError';
  }
}

function parseErrorMessage(payload: unknown): string | null {
  if (!payload || typeof payload !== 'object') return null;
  const body = payload as {
    detail?: unknown;
    message?: unknown;
    details?: unknown;
  };

  const detail = body.detail ?? body.message;
  if (typeof detail === 'string' && detail.trim()) return detail;
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => {
        if (item && typeof item === 'object' && 'msg' in item) {
          return String((item as { msg: unknown }).msg);
        }
        return null;
      })
      .filter((value): value is string => Boolean(value));
    if (messages.length > 0) return messages.join('; ');
  }
  if (Array.isArray(body.details)) {
    const messages = body.details
      .map((item) => {
        if (item && typeof item === 'object' && 'msg' in item) {
          return String((item as { msg: unknown }).msg);
        }
        return null;
      })
      .filter((value): value is string => Boolean(value));
    if (messages.length > 0) return messages.join('; ');
  }
  return null;
}

async function parseError(response: Response): Promise<string> {
  try {
    const payload = await response.json();
    const message = parseErrorMessage(payload);
    if (message) return message;
  } catch {
    // Response was not JSON.
  }
  return response.statusText || `Request failed with status ${response.status}`;
}

function clearTokens() {
  localStorage.removeItem(ACCESS_TOKEN_KEY);
  localStorage.removeItem(REFRESH_TOKEN_KEY);
}

let refreshPromise: Promise<boolean> | null = null;

async function refreshAccessToken(): Promise<boolean> {
  if (refreshPromise) return refreshPromise;

  refreshPromise = (async () => {
    const refreshToken = localStorage.getItem(REFRESH_TOKEN_KEY);
    if (!refreshToken) return false;

    try {
      const response = await fetch(`${BASE_URL}/auth/refresh`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: refreshToken }),
      });
      if (!response.ok) return false;
      const data = await response.json();
      localStorage.setItem(ACCESS_TOKEN_KEY, data.access_token);
      if (data.refresh_token) {
        localStorage.setItem(REFRESH_TOKEN_KEY, data.refresh_token);
      }
      return true;
    } catch {
      return false;
    } finally {
      refreshPromise = null;
    }
  })();

  return refreshPromise;
}

async function request<T>(
  endpoint: string,
  options: RequestInit = {},
  allowRetry = true,
): Promise<T> {
  const headers = new Headers(options.headers || {});
  if (options.body && !(options.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }

  const token = localStorage.getItem(ACCESS_TOKEN_KEY);
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }

  let response: Response;
  try {
    response = await fetch(`${BASE_URL}${endpoint}`, { ...options, headers });
  } catch {
    throw new APIError(0, 'Cannot reach the EAISG backend. Is the server running?');
  }

  if (response.status === 401 && allowRetry && !endpoint.startsWith('/auth/')) {
    const refreshed = await refreshAccessToken();
    if (refreshed) {
      return request<T>(endpoint, options, false);
    }
    clearTokens();
    window.dispatchEvent(new Event('auth_expired'));
    throw new APIError(401, 'Your session has expired. Please sign in again.');
  }

  if (response.status === 401) {
    clearTokens();
    window.dispatchEvent(new Event('auth_expired'));
  }

  if (!response.ok) {
    throw new APIError(response.status, await parseError(response));
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return response.json();
}

export const api = {
  // Auth
  login: async (username: string, password: string) => {
    const formData = new URLSearchParams();
    formData.append('username', username);
    formData.append('password', password);

    let response: Response;
    try {
      response = await fetch(`${BASE_URL}/auth/login`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
        body: formData,
      });
    } catch {
      throw new APIError(0, 'Cannot reach the EAISG backend. Is the server running?');
    }

    if (!response.ok) {
      throw new APIError(response.status, await parseError(response));
    }

    const data = await response.json();
    localStorage.setItem(ACCESS_TOKEN_KEY, data.access_token);
    localStorage.setItem(REFRESH_TOKEN_KEY, data.refresh_token);
    return data;
  },

  logout: async () => {
    const refreshToken = localStorage.getItem(REFRESH_TOKEN_KEY);
    if (refreshToken) {
      try {
        await fetch(
          `${BASE_URL}/auth/logout?refresh_token=${encodeURIComponent(refreshToken)}`,
          { method: 'POST' },
        );
      } catch {
        // Local sign-out must still succeed if the backend is unreachable.
      }
    }
    clearTokens();
  },

  // Analyze
  analyzePrompt: (prompt: string, destinationId: number, aiModel?: string) =>
    request<any>('/analyze/prompt', {
      method: 'POST',
      body: JSON.stringify({ prompt, destination_id: destinationId, ai_model: aiModel }),
    }),

  analyzeFile: (file: File, destinationId: number, aiModel?: string) => {
    const formData = new FormData();
    formData.append('file', file);
    formData.append('destination_id', String(destinationId));
    if (aiModel) formData.append('ai_model', aiModel);
    return request<any>('/analyze/file', {
      method: 'POST',
      body: formData,
    });
  },

  // Dashboard Overview
  getOverviewStats: (days: number = 7) =>
    request<any>(`/dashboard/overview?days=${days}`),

  // Requests
  getRequests: (skip: number = 0, limit: number = 50) =>
    request<any[]>(`/dashboard/requests?skip=${skip}&limit=${limit}`),

  getCriticalEvents: (limit: number = 5) =>
    request<any[]>(`/dashboard/critical?limit=${limit}`),

  getRequestFindings: (requestId: string) =>
    request<any[]>(`/dashboard/requests/${requestId}/findings`),

  // Findings
  getFindingsStats: (days: number = 7) =>
    request<any[]>(`/dashboard/findings?days=${days}`),

  // Users
  getUsersRisk: (days: number = 30) =>
    request<any[]>(`/dashboard/users?days=${days}`),

  // Policies
  getPolicies: () =>
    request<any[]>('/policies/'),

  createPolicy: (policy: any) =>
    request<any>('/policies/', {
      method: 'POST',
      body: JSON.stringify(policy),
    }),

  updatePolicy: (id: number, policy: any) =>
    request<any>(`/policies/${id}`, {
      method: 'PUT',
      body: JSON.stringify(policy),
    }),

  deletePolicy: (id: number) =>
    request<any>(`/policies/${id}`, {
      method: 'DELETE',
    }),

  // Reviews & appeals
  getPendingReviews: () =>
    request<any[]>('/reviews/pending'),

  decideReview: (requestId: number, action: 'ALLOW' | 'BLOCK', reason?: string) =>
    request<any>(`/reviews/${requestId}/approve`, {
      method: 'POST',
      body: JSON.stringify({ action, reason }),
    }),

  getAppeals: (status?: string) =>
    request<any[]>(`/reviews/appeals${status ? `?status_filter=${status}` : ''}`),

  resolveAppeal: (appealId: number, decision: 'APPROVED' | 'REJECTED', reason?: string) =>
    request<any>(`/reviews/appeals/${appealId}/resolve`, {
      method: 'POST',
      body: JSON.stringify({ decision, reason }),
    }),

  // Settings / Destinations
  getDestinations: () =>
    request<any[]>('/settings/destinations'),

  createDestination: (dest: any) =>
    request<any>('/settings/destinations', {
      method: 'POST',
      body: JSON.stringify(dest),
    }),

  updateDestination: (id: number, dest: any) =>
    request<any>(`/settings/destinations/${id}`, {
      method: 'PUT',
      body: JSON.stringify(dest),
    }),

  deleteDestination: (id: number) =>
    request<any>(`/settings/destinations/${id}`, {
      method: 'DELETE',
    }),

  // Settings / User Management
  getSettingsUsers: () =>
    request<any[]>('/settings/users'),

  createSettingsUser: (user: any) =>
    request<any>('/settings/users', {
      method: 'POST',
      body: JSON.stringify(user),
    }),

  updateSettingsUser: (id: number, user: any) =>
    request<any>(`/settings/users/${id}`, {
      method: 'PUT',
      body: JSON.stringify(user),
    }),

  deleteSettingsUser: (id: number) =>
    request<any>(`/settings/users/${id}`, {
      method: 'DELETE',
    }),

  getDepartments: () =>
    request<any[]>('/settings/departments'),

  createDepartment: (dept: any) =>
    request<any>('/settings/departments', {
      method: 'POST',
      body: JSON.stringify(dept),
    }),

  // Settings / Risk Weights
  getRiskWeights: () =>
    request<any>('/settings/risk-weights'),

  updateRiskWeights: (weights: any) =>
    request<any>('/settings/risk-weights', {
      method: 'PUT',
      body: JSON.stringify(weights),
    }),

  // Current User
  getCurrentUser: () =>
    request<any>('/auth/me'),
};
