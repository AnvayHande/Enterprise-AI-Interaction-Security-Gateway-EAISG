import { useState, useEffect, type ReactNode, Component, type ErrorInfo } from 'react';
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import { DashboardLayout } from './components/layout/DashboardLayout';
import { Overview } from './pages/Overview';
import { Playground } from './pages/Playground';
import { Requests } from './pages/Requests';
import { Findings } from './pages/Findings';
import { Policies } from './pages/Policies';
import { Reviews } from './pages/Reviews';
import { Users } from './pages/Users';
import { Settings } from './pages/Settings';
import { LoginPage } from './pages/LoginPage';
import { api } from './lib/api';

export interface CurrentUser {
  id: number;
  username: string;
  email: string;
  role: string;
  department_id?: number | null;
  department_name?: string;
}

interface ErrorBoundaryState {
  hasError: boolean;
  error?: Error;
}

class ErrorBoundary extends Component<{ children: ReactNode }, ErrorBoundaryState> {
  constructor(props: { children: ReactNode }) {
    super(props);
    this.state = { hasError: false };
  }

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { hasError: true, error };
  }

  componentDidCatch(error: Error, errorInfo: ErrorInfo) {
    console.error('ErrorBoundary caught an error:', error, errorInfo);
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="p-12 text-center space-y-4 bg-card rounded-lg border max-w-md mx-auto mt-12">
          <p className="text-destructive font-medium text-sm">
            Something went wrong. Please refresh the page.
          </p>
          <details className="text-left text-xs text-muted-foreground max-h-60 overflow-auto p-4 bg-muted rounded">
            <summary>Error details</summary>
            <pre>{this.state.error?.toString()}</pre>
          </details>
        </div>
      );
    }
    return this.props.children;
  }
}

function RequireRole({
  user,
  roles,
  children,
}: {
  user: CurrentUser | null;
  roles: string[];
  children: ReactNode;
}) {
  if (!user) {
    return (
      <div className="p-12 text-center text-sm text-muted-foreground">
        Loading your account...
      </div>
    );
  }
  if (!roles.includes(user.role.toUpperCase())) {
    return <Navigate to="/" replace />;
  }
  return <>{children}</>;
}

function App() {
  const [isAuthenticated, setIsAuthenticated] = useState<boolean>(() => {
    return !!localStorage.getItem('access_token');
  });
  const [currentUser, setCurrentUser] = useState<CurrentUser | null>(null);
  const [authError, setAuthError] = useState<string | null>(null);

  useEffect(() => {
    const handleAuthExpired = () => {
      setIsAuthenticated(false);
      setCurrentUser(null);
    };
    window.addEventListener('auth_expired', handleAuthExpired);
    return () => {
      window.removeEventListener('auth_expired', handleAuthExpired);
    };
  }, []);

  useEffect(() => {
    if (!isAuthenticated) {
      setCurrentUser(null);
      setAuthError(null);
      return;
    }

    let cancelled = false;
    api
      .getCurrentUser()
      .then((user) => {
        if (!cancelled) {
          setCurrentUser(user);
          setAuthError(null);
        }
      })
      .catch((err: any) => {
        if (!cancelled) {
          const status = err?.response?.status;
          if (status === 401) {
            setIsAuthenticated(false);
            setCurrentUser(null);
            setAuthError(null);
          } else {
            // Network error or 5xx - show retry state, don't log out
            setAuthError('Failed to verify session. Check your connection and try again.');
          }
        }
      });

    return () => {
      cancelled = true;
    };
  }, [isAuthenticated]);

  const handleLoginSuccess = () => {
    setIsAuthenticated(true);
  };

  const handleLogout = async () => {
    await api.logout();
    setCurrentUser(null);
    setIsAuthenticated(false);
  };

  if (!isAuthenticated) {
    return <LoginPage onSuccess={handleLoginSuccess} />;
  }

  if (authError) {
    return (
      <BrowserRouter>
        <ErrorBoundary>
          <div className="p-12 text-center space-y-4 bg-card rounded-lg border max-w-md mx-auto mt-12">
            <p className="text-destructive font-medium text-sm">{authError}</p>
            <button
              className="px-4 py-2 bg-primary text-primary-foreground rounded-md hover:bg-primary/90"
              onClick={() => {
                setAuthError(null);
                // Trigger re-fetch by toggling isAuthenticated
                setIsAuthenticated(false);
                setTimeout(() => setIsAuthenticated(true), 0);
              }}
            >
              Retry
            </button>
          </div>
        </ErrorBoundary>
      </BrowserRouter>
    );
  }

  return (
    <BrowserRouter>
      <ErrorBoundary>
        <Routes>
        <Route
          path="/"
          element={<DashboardLayout onLogout={handleLogout} currentUser={currentUser} />}
        >
          <Route index element={<Overview />} />
          <Route path="playground" element={<Playground />} />
          <Route path="requests" element={<Requests />} />
          <Route path="findings" element={<Findings />} />
          <Route
            path="policies"
            element={
              <RequireRole user={currentUser} roles={['ADMIN', 'ANALYST']}>
                <Policies canEdit={currentUser?.role?.toUpperCase() === 'ADMIN'} />
              </RequireRole>
            }
          />
          <Route
            path="reviews"
            element={
              <RequireRole user={currentUser} roles={['ADMIN', 'ANALYST']}>
                <Reviews />
              </RequireRole>
            }
          />
          <Route
            path="users"
            element={
              <RequireRole user={currentUser} roles={['ADMIN']}>
                <Users />
              </RequireRole>
            }
          />
          <Route
            path="settings"
            element={
              <RequireRole user={currentUser} roles={['ADMIN']}>
                <Settings />
              </RequireRole>
            }
          />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
      </ErrorBoundary>
    </BrowserRouter>
  );
}

export default App;
