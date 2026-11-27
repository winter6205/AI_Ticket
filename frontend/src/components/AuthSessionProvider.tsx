"use client";

// Staff session state for the staff-only UI. Customer submission and lookup stay anonymous
// and must never read this context to gate themselves.

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";
import type { ReactNode } from "react";
import { fetchAuthSession, logoutStaff } from "@/lib/api";
import type { AuthSession } from "@/lib/types";

interface AuthSessionContextValue {
  session: AuthSession | null;
  isLoading: boolean;
  error: string | null;
  refresh: () => Promise<void>;
  logout: () => Promise<void>;
}

const AuthSessionContext = createContext<AuthSessionContextValue | null>(null);

export function AuthSessionProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<AuthSession | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    setIsLoading(true);
    try {
      const nextSession = await fetchAuthSession();
      setSession(nextSession);
      setError(null);
    } catch {
      // EXIT: Session probe failure leaves staff controls hidden; customer flows stay anonymous.
      setError("无法获取当前登录状态。");
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const logout = useCallback(async () => {
    await logoutStaff();
    setSession((current) =>
      current
        ? {
            ...current,
            authenticated: false,
            role: null,
            email: null,
            display_name: null,
          }
        : current,
    );
  }, []);

  const value = useMemo(
    () => ({ session, isLoading, error, refresh, logout }),
    [session, isLoading, error, refresh, logout],
  );

  return (
    <AuthSessionContext.Provider value={value}>
      {children}
    </AuthSessionContext.Provider>
  );
}

export function useAuthSession(): AuthSessionContextValue {
  const value = useContext(AuthSessionContext);
  if (!value) {
    throw new Error("useAuthSession must be used within AuthSessionProvider");
  }
  return value;
}
