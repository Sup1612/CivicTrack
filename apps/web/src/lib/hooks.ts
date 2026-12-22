"use client";
import { useCallback, useEffect, useState } from "react";
import { api, getSession, type Region, type Session } from "./api";

export function useSession(): Session | null {
  const [s, setS] = useState<Session | null>(null);
  useEffect(() => {
    const read = () => setS(getSession());
    read();
    window.addEventListener("ct-session", read);
    window.addEventListener("storage", read);
    return () => {
      window.removeEventListener("ct-session", read);
      window.removeEventListener("storage", read);
    };
  }, []);
  return s;
}

/** GET a path; `reload()` refetches. `path = null` skips the call. */
export function useApi<T>(path: string | null, refreshMs = 0) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [n, setN] = useState(0);
  const reload = useCallback(() => setN((x) => x + 1), []);
  useEffect(() => {
    if (!path) return;
    let live = true;
    setLoading(true);
    api<T>(path)
      .then((d) => { if (live) { setData(d); setError(null); } })
      .catch((e: Error) => { if (live) setError(e.message); })
      .finally(() => { if (live) setLoading(false); });
    return () => { live = false; };
  }, [path, n]);
  useEffect(() => {
    if (!refreshMs || !path) return;
    const t = setInterval(reload, refreshMs);
    return () => clearInterval(t);
  }, [refreshMs, path, reload]);
  return { data, error, loading, reload };
}

let regionCache: Promise<Region> | null = null;

export function useRegion(): Region | null {
  const [r, setR] = useState<Region | null>(null);
  useEffect(() => {
    regionCache ??= api<Region>("/v1/region");
    regionCache.then(setR).catch(() => { regionCache = null; });
  }, []);
  return r;
}
