import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { api, setUnauthorizedHandler, tokenStore, type User } from "./api";

interface AuthCtx {
  user: User | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  signup: (email: string, password: string, name?: string) => Promise<void>;
  logout: () => void;
  refresh: () => Promise<void>;
}

const Ctx = createContext<AuthCtx | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(!!tokenStore.get());
  const qc = useQueryClient();
  const navigate = useNavigate();

  const logout = useCallback(() => {
    tokenStore.clear();
    setUser(null);
    qc.clear();
    navigate("/auth");
  }, [qc, navigate]);

  const refresh = useCallback(async () => {
    if (!tokenStore.get()) return setLoading(false);
    try {
      const me = await api.me();
      setUser(me);
      // Keep the server's timezone in sync with the browser so reminders fire at the right local time.
      const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
      if (tz && me.settings.timezone === "UTC" && tz !== "UTC") setUser({ ...me, settings: await api.updateSettings({ timezone: tz }) });
    } catch {
      /* 401 handled globally; network errors keep the token for a retry */
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      setUser(null);
      qc.clear();
      navigate("/auth", { replace: true });
    });
    refresh();
  }, [refresh, qc, navigate]);

  const login = async (email: string, password: string) => {
    const r = await api.login(email, password);
    tokenStore.set(r.access_token);
    setUser(r.user);
  };
  const signup = async (email: string, password: string, name?: string) => {
    const r = await api.signup({ email, password, name });
    tokenStore.set(r.access_token);
    setUser(r.user);
  };

  return <Ctx.Provider value={{ user, loading, login, signup, logout, refresh }}>{children}</Ctx.Provider>;
}

export const useAuth = () => {
  const c = useContext(Ctx);
  if (!c) throw new Error("useAuth must be used inside AuthProvider");
  return c;
};

export function RequireAuth({ children }: { children: ReactNode }) {
  const { user, loading, refresh } = useAuth();
  const loc = useLocation();
  if (loading) return <div className="h-screen flex items-center justify-center text-muted-foreground">Loading…</div>;
  if (!user && tokenStore.get())
    return (
      <div className="h-screen flex flex-col gap-3 items-center justify-center text-muted-foreground">
        <p>Can't reach Palora right now. The server may be waking up.</p>
        <button className="btn-primary px-4 py-2 rounded-lg" onClick={() => refresh()}>Try again</button>
      </div>
    );
  if (!user) return <Navigate to="/auth" replace state={{ from: loc.pathname + loc.search }} />;
  return <>{children}</>;
}
