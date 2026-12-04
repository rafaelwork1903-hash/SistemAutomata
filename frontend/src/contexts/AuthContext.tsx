"use client";

import {
  createContext,
  useContext,
  useCallback,
  useEffect,
  useMemo,
  useState,
} from "react";
import { api, getTokens, setTokens, clearTokens, ApiError } from "../lib/api-client";
import type { OrganizationRead, UserRead } from "../lib/types";

interface AuthContextType {
  user: UserRead | null;
  organizations: OrganizationRead[];
  currentOrganization: OrganizationRead | null;
  tokens: { accessToken: string | null; refreshToken: string | null };
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (body: {
    email: string;
    password: string;
    full_name?: string;
    org_name: string;
  }) => Promise<void>;
  selectOrganization: (orgId: string) => Promise<void>;
  logout: () => void;
  refreshSession: () => Promise<void>;
  error: string | null;
  setError: (msg: string | null) => void;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<UserRead | null>(null);
  const [organizations, setOrganizations] = useState<OrganizationRead[]>([]);
  const [currentOrg, setCurrentOrg] = useState<OrganizationRead | null>(null);
  const [tokens, setTokenState] = useState<{
    accessToken: string | null;
    refreshToken: string | null;
  }>(() => getTokens());
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const syncTokens = useCallback(() => {
    setTokenState({ ...getTokens() });
  }, []);

  const logout = useCallback(() => {
    clearTokens();
    syncTokens();
    setUser(null);
    setOrganizations([]);
    setCurrentOrg(null);
    setError(null);
    setLoading(false);
  }, [syncTokens]);

  const loadMe = useCallback(async () => {
    const [me, orgs, activeOrg] = await Promise.all([
      api.me(),
      api.myOrganizations(),
      api.currentOrganization().catch(() => null),
    ]);
    setUser(me);
    setOrganizations(orgs);
    setCurrentOrg(activeOrg ?? orgs[0] ?? null);
  }, []);

  const login = useCallback(
    async (email: string, password: string) => {
      setError(null);
      try {
        const pair = await api.login(email, password);
        setTokens(pair);
        syncTokens();
        await loadMe();
      } catch (e) {
        if (e instanceof ApiError) setError(e.message);
        else setError("Error de red al iniciar sesión");
        throw e;
      }
    },
    [loadMe, syncTokens],
  );

  const register = useCallback(
    async (body: {
      email: string;
      password: string;
      full_name?: string;
      org_name: string;
    }) => {
      setError(null);
      try {
        const pair = await api.register(body);
        setTokens(pair);
        syncTokens();
        await loadMe();
      } catch (e) {
        if (e instanceof ApiError) setError(e.message);
        else setError("Error de red al registrarse");
        throw e;
      }
    },
    [loadMe, syncTokens],
  );

  const selectOrganization = useCallback(
    async (orgId: string) => {
      setError(null);
      const pair = await api.selectOrganization(orgId);
      setTokens(pair);
      syncTokens();
      const org = organizations.find((o) => o.id === orgId) ?? (await api.currentOrganization());
      setCurrentOrg(org);
    },
    [organizations, syncTokens],
  );

  const refreshSession = useCallback(async () => {
    try {
      const pair = await api.refresh();
      setTokens(pair);
      syncTokens();
      await loadMe();
    } catch {
      logout();
    }
  }, [loadMe, logout, syncTokens]);

  useEffect(() => {
    const current = getTokens();
    if (current.accessToken) {
      loadMe()
        .catch(() => logout())
        .finally(() => setLoading(false));
    } else {
      setLoading(false);
    }
  }, [loadMe, logout]);

  const value = useMemo(
    () => ({
      user,
      organizations,
      currentOrganization: currentOrg,
      tokens,
      loading,
      login,
      register,
      selectOrganization,
      logout,
      refreshSession,
      error,
      setError,
    }),
    [
      user,
      organizations,
      currentOrg,
      tokens,
      loading,
      login,
      register,
      selectOrganization,
      logout,
      refreshSession,
      error,
    ],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth debe usarse dentro de AuthProvider");
  return ctx;
}
