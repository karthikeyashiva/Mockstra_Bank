import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from 'react';
import type { AuthenticatedSession, BankAccount, CustomerProfile, DashboardSummary } from '@/types';
import { setCsrfToken, setUnauthorizedHandler } from '@/services/apiClient';
import { authService } from '@/services/authService';
import { dashboardService } from '@/services/dashboardService';

interface AuthContextValue {
  session: AuthenticatedSession | null;
  profile: CustomerProfile | null;
  account: BankAccount | null;
  dashboardSummary: DashboardSummary | null;
  isLoading: boolean;
  isAuthenticated: boolean;
  hydrateSession: () => Promise<void>;
  applyAuthenticatedSession: (sess: AuthenticatedSession) => Promise<void>;
  refreshAccountData: () => Promise<DashboardSummary | null>;
  signOut: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<AuthenticatedSession | null>(null);
  const [dashboardSummary, setDashboardSummary] = useState<DashboardSummary | null>(null);
  const [isLoading, setIsLoading] = useState(true);

  const clearLocalAuth = useCallback(() => {
    setCsrfToken(null);
    setSession(null);
    setDashboardSummary(null);
  }, []);

  const refreshAccountData = useCallback(async (): Promise<DashboardSummary | null> => {
    try {
      const summary = await dashboardService.getSummary();
      setDashboardSummary(summary);
      return summary;
    } catch {
      return null;
    }
  }, []);

  const applyAuthenticatedSession = useCallback(
    async (sess: AuthenticatedSession) => {
      setCsrfToken(sess.csrfToken);
      setSession(sess);
      await refreshAccountData();
    },
    [refreshAccountData]
  );

  const hydrateSession = useCallback(async () => {
    setIsLoading(true);
    try {
      const sess = await authService.getSession();
      setCsrfToken(sess.csrfToken);
      setSession(sess);
      await refreshAccountData();
    } catch {
      clearLocalAuth();
    } finally {
      setIsLoading(false);
    }
  }, [clearLocalAuth, refreshAccountData]);

  useEffect(() => {
    setUnauthorizedHandler(clearLocalAuth);
    void hydrateSession();
    return () => setUnauthorizedHandler(null);
  }, [clearLocalAuth, hydrateSession]);

  const signOut = useCallback(async () => {
    try {
      await authService.signOut();
    } catch {
      // Clear local client auth state regardless of server revocation errors
    } finally {
      clearLocalAuth();
    }
  }, [clearLocalAuth]);

  return (
    <AuthContext.Provider
      value={{
        session,
        profile: dashboardSummary?.profile ?? null,
        account: dashboardSummary?.account ?? null,
        dashboardSummary,
        isLoading,
        isAuthenticated: Boolean(session),
        hydrateSession,
        applyAuthenticatedSession,
        refreshAccountData,
        signOut,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used within AuthProvider.');
  return ctx;
}
