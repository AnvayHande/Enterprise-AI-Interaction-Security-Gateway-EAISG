import {
  Shield,
  ShieldAlert,
  ShieldCheck,
  Activity,
  User,
  RefreshCw,
  LogOut,
  AlertTriangle,
  Clock,
  XCircle,
} from 'lucide-react';
import { useCallback, useEffect, useState } from 'react';

interface Profile {
  username: string;
  role: string;
}

interface ProfileResponse {
  success?: boolean;
  authenticated?: boolean;
  username?: string;
  role?: string;
  lastUsername?: string;
  error?: string;
}

interface ActivityResponse {
  success?: boolean;
  authRequired?: boolean;
  data?: Array<Record<string, unknown>>;
  error?: string;
}

interface LoginResponse {
  success?: boolean;
  error?: string;
}

function sendMessage<T>(message: unknown): Promise<T> {
  return new Promise((resolve, reject) => {
    if (
      typeof chrome === 'undefined' ||
      !chrome.runtime ||
      !chrome.runtime.sendMessage
    ) {
      reject(new Error('Extension APIs are unavailable.'));
      return;
    }

    chrome.runtime.sendMessage(message, (response) => {
      const error = chrome.runtime.lastError;
      if (error) {
        reject(new Error(error.message));
        return;
      }
      resolve(response as T);
    });
  });
}

function friendlySendError(error: unknown): string {
  const message = error instanceof Error ? error.message : '';
  if (
    message.includes('Extension context invalidated') ||
    message.includes('Cannot read properties of undefined') ||
    message.includes('TypeError') ||
    message.includes('sendMessage') ||
    message.includes('Receiving end does not exist') ||
    message.includes('message port closed') ||
    message.includes('Extension APIs are unavailable')
  ) {
    return 'The EAISG extension was reloaded or updated. Refresh this page and reopen the popup.';
  }
  return 'Cannot reach the EAISG extension service worker.';
}

function getActionColor(action: string) {
  switch (action) {
    case 'ALLOW':
      return 'bg-emerald-100 text-emerald-700';
    case 'WARN':
      return 'bg-yellow-100 text-yellow-800';
    case 'SANITIZE':
      return 'bg-amber-100 text-amber-700';
    case 'APPROVAL_PENDING':
      return 'bg-sky-100 text-sky-700';
    case 'BLOCK':
    case 'FAILED':
      return 'bg-red-100 text-red-700';
    default:
      return 'bg-slate-100 text-slate-700';
  }
}

function getActionIcon(action: string) {
  switch (action) {
    case 'ALLOW':
      return <Activity className="w-4 h-4 text-emerald-500" />;
    case 'WARN':
      return <AlertTriangle className="w-4 h-4 text-yellow-500" />;
    case 'SANITIZE':
      return <ShieldAlert className="w-4 h-4 text-amber-500" />;
    case 'APPROVAL_PENDING':
      return <Clock className="w-4 h-4 text-sky-500" />;
    case 'BLOCK':
      return <ShieldAlert className="w-4 h-4 text-red-500" />;
    case 'FAILED':
      return <XCircle className="w-4 h-4 text-red-500" />;
    default:
      return <Activity className="w-4 h-4 text-slate-500" />;
  }
}

function getActionLabel(action: string) {
  switch (action) {
    case 'ALLOW':
      return 'Approved';
    case 'WARN':
      return 'Allowed with warning';
    case 'SANITIZE':
      return 'Sanitized';
    case 'APPROVAL_PENDING':
      return 'Held for review';
    case 'FAILED':
      return 'Delivery failed';
    case 'BLOCK':
      return 'Blocked';
    default:
      return action || 'Unknown';
  }
}

function App() {
  const [profile, setProfile] = useState<Profile | null>(null);
  const [activities, setActivities] = useState<Array<Record<string, unknown>>>([]);
  const [loading, setLoading] = useState(true);
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [loginError, setLoginError] = useState('');
  const [loggingIn, setLoggingIn] = useState(false);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const profileResponse = await sendMessage<ProfileResponse>({
        type: 'GET_USER_PROFILE',
      });

      if (profileResponse?.success && profileResponse.authenticated) {
        setProfile({
          username: profileResponse.username || '',
          role: profileResponse.role || 'EMPLOYEE',
        });
        if (profileResponse.lastUsername && !username) {
          setUsername(profileResponse.lastUsername);
        }

        const activityResponse = await sendMessage<ActivityResponse>({
          type: 'GET_RECENT_ACTIVITY',
        });
        if (activityResponse?.success) {
          setActivities(activityResponse.data || []);
        } else if (activityResponse?.authRequired) {
          setProfile(null);
          setActivities([]);
        }
      } else {
        setProfile(null);
        setActivities([]);
        if (profileResponse?.lastUsername) {
          setUsername(profileResponse.lastUsername);
        }
      }
    } catch {
      setProfile(null);
      setActivities([]);
    } finally {
      setLoading(false);
    }
  }, [username]);

  useEffect(() => {
    void refresh();
    // The first load only needs the stored username; subsequent refreshes are
    // triggered explicitly by sign-in, sign-out and the refresh button.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleLogin = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!username.trim() || !password) {
      setLoginError('Enter your username and password.');
      return;
    }

    setLoggingIn(true);
    setLoginError('');
    try {
      const response = await sendMessage<LoginResponse>({
        type: 'LOGIN_USER',
        payload: { username: username.trim(), password },
      });

      if (response?.success) {
        setPassword('');
        await refresh();
      } else {
        setLoginError(response?.error || 'Sign-in failed. Check your credentials.');
      }
    } catch (error) {
      setLoginError(friendlySendError(error));
    } finally {
      setLoggingIn(false);
    }
  };

  const handleLogout = async () => {
    try {
      await sendMessage({ type: 'LOGOUT_USER' });
    } catch {
      // Local sign-out still clears the popup if the worker is unavailable.
    } finally {
      setProfile(null);
      setActivities([]);
      setPassword('');
    }
  };

  return (
    <div className="flex flex-col w-full h-full min-h-[460px] bg-white border-x border-b border-slate-200">
      <header className="bg-slate-900 text-white p-4 flex items-center justify-between shadow-md">
        <div className="flex items-center space-x-2">
          <Shield className="w-5 h-5 text-emerald-400" />
          <h1 className="font-semibold text-base tracking-wide">EAISG Gateway</h1>
        </div>
        <div className="flex items-center space-x-2">
          <span className="text-xs bg-slate-800 text-slate-300 px-2 py-0.5 rounded border border-slate-700">
            v1.0
          </span>
          {profile && (
            <button
              type="button"
              onClick={() => void handleLogout()}
              className="text-slate-300 hover:text-white cursor-pointer"
              title="Sign out"
            >
              <LogOut className="w-4 h-4" />
            </button>
          )}
        </div>
      </header>

      <main className="flex-1 p-4 space-y-4">
        {!profile ? (
          <section className="bg-slate-50 border border-slate-200 rounded-lg p-4 space-y-3">
            <div className="flex items-center space-x-2">
              <ShieldAlert className="w-4 h-4 text-amber-600" />
              <h2 className="text-sm font-semibold text-slate-800">
                Sign in to activate protection
              </h2>
            </div>
            <p className="text-xs text-slate-600">
              Use your EAISG account. Prompts and files are blocked until this
              extension can verify them with the gateway.
            </p>

            <form onSubmit={handleLogin} className="space-y-2">
              <input
                type="text"
                autoComplete="username"
                placeholder="Username"
                value={username}
                onChange={(event) => setUsername(event.target.value)}
                className="w-full text-xs p-2 border border-slate-300 rounded"
              />
              <input
                type="password"
                autoComplete="current-password"
                placeholder="Password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                className="w-full text-xs p-2 border border-slate-300 rounded"
              />
              {loginError && (
                <p className="text-xs text-red-600 font-medium">{loginError}</p>
              )}
              <button
                type="submit"
                disabled={loggingIn}
                className="w-full text-xs bg-slate-800 hover:bg-slate-700 disabled:opacity-60 text-white py-2 rounded font-medium cursor-pointer"
              >
                {loggingIn ? 'Signing in...' : 'Sign in'}
              </button>
            </form>
          </section>
        ) : (
          <>
            <div className="bg-slate-50 border border-slate-200 rounded-lg p-3">
              <div className="flex items-center justify-between">
                <div className="flex items-center space-x-2">
                  <div className="p-1.5 bg-blue-100 text-blue-700 rounded-full">
                    <User className="w-4 h-4" />
                  </div>
                  <div>
                    <p className="text-xs text-slate-500">Active User</p>
                    <p className="text-sm font-bold text-slate-800">
                      {profile.username}{' '}
                      <span className="text-xs font-normal px-1.5 py-0.2 bg-slate-200 text-slate-700 rounded">
                        {profile.role}
                      </span>
                    </p>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => void refresh()}
                  className="text-slate-400 hover:text-slate-600 cursor-pointer"
                  title="Refresh activity"
                >
                  <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
                </button>
              </div>
            </div>

            <section className="bg-emerald-50 border border-emerald-100 rounded-lg p-3 flex items-start space-x-2.5">
              <ShieldCheck className="w-4 h-4 text-emerald-600 mt-0.5 shrink-0" />
              <div>
                <h2 className="text-emerald-900 font-medium text-xs">
                  Protection Active
                </h2>
                <p className="text-emerald-700 text-xs mt-0.5">
                  Prompts and files sent from this browser are governed under
                  company policy as <strong>{profile.username}</strong>.
                </p>
              </div>
            </section>

            <section>
              <div className="flex items-center justify-between mb-2">
                <h3 className="text-xs font-semibold text-slate-500 uppercase tracking-wider">
                  Recent Interceptions
                </h3>
              </div>
              <div className="space-y-2">
                {loading ? (
                  <p className="text-xs text-slate-500 text-center py-3">
                    Loading activity...
                  </p>
                ) : activities.length === 0 ? (
                  <p className="text-xs text-slate-400 text-center py-3 bg-slate-50 rounded border border-slate-100">
                    No recent activity recorded.
                  </p>
                ) : (
                  activities.slice(0, 4).map((activity, index) => {
                    const action = String(activity.final_action || 'UNKNOWN');
                    return (
                      <div
                        key={String(activity.id ?? index)}
                        className="flex items-center justify-between p-2.5 bg-slate-50 border border-slate-100 rounded-md text-xs"
                      >
                        <div className="flex items-center space-x-2 truncate pr-2">
                          {getActionIcon(action)}
                          <span className="font-medium text-slate-700 truncate">
                            {String(
                              activity.ai_model ||
                                (activity.destination as { name?: string } | undefined)
                                  ?.name ||
                                'AI Model',
                            )}
                          </span>
                        </div>
                        <span
                          className={`px-2 py-0.5 rounded-full font-medium shrink-0 ${getActionColor(
                            action,
                          )}`}
                        >
                          {getActionLabel(action)}
                        </span>
                      </div>
                    );
                  })
                )}
              </div>
            </section>
          </>
        )}
      </main>

      <footer className="bg-slate-50 border-t border-slate-200 p-3 flex justify-between items-center text-xs text-slate-500">
        <span>Gateway: http://localhost:8000</span>
        <a
          href="http://localhost:5173"
          target="_blank"
          rel="noreferrer"
          className="text-blue-600 hover:underline"
        >
          Admin Dashboard ↗
        </a>
      </footer>
    </div>
  );
}

export default App;
