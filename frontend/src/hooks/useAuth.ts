import { useCallback, useEffect, useState } from "react";
import { fetchProfile } from "../api/client";
import type { UserProfile } from "../api/types";

const TOKEN_STORAGE_KEY = "twiggy_genie_token";

export function useAuth() {
  const [token, setTokenState] = useState<string | null>(() =>
    localStorage.getItem(TOKEN_STORAGE_KEY),
  );
  const [user, setUser] = useState<UserProfile | null>(null);
  const [loading, setLoading] = useState<boolean>(Boolean(token));

  const setAuth = useCallback((nextToken: string, nextUser: UserProfile) => {
    localStorage.setItem(TOKEN_STORAGE_KEY, nextToken);
    setTokenState(nextToken);
    setUser(nextUser);
    setLoading(false);
  }, []);

  const logout = useCallback(() => {
    localStorage.removeItem(TOKEN_STORAGE_KEY);
    setTokenState(null);
    setUser(null);
    setLoading(false);
  }, []);

  useEffect(() => {
    if (!token) {
      setLoading(false);
      return;
    }
    let cancelled = false;
    setLoading(true);
    fetchProfile(token)
      .then((profile) => {
        if (!cancelled) setUser(profile);
      })
      .catch(() => {
        if (!cancelled) logout();
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [token, logout]);

  return { token, user, setUser, setAuth, logout, loading };
}
