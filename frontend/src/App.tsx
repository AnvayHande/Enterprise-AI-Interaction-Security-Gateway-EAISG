import { useState, useEffect, type ReactNode } from 'react';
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
      return;
    }

    let cancelled = false;
    api
      .getCurrentUser()
      .then((user) => {
        if (!cancelled) setCurrentUser(user);
      })
      .catch(() => {
        if (!cancelled) {
          setIsAuthenticated(false);
          setCurrentUser(null);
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

  return (
    <BrowserRouter>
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
    </BrowserRouter>
  );
}

export default App;
