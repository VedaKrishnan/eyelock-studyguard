"use client";

import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { apiRequest, getToken } from "@/lib/api";
import { ThemePreference } from "@/types/api";

export type ResolvedTheme = "light" | "dark";

const THEME_STORAGE_KEY = "eyelock_web_theme";

interface ThemeContextValue {
  mode: ThemePreference;
  resolvedTheme: ResolvedTheme;
  setMode: (next: ThemePreference) => void;
  applyAccountTheme: (pref?: ThemePreference) => void;
}

const ThemeContext = createContext<ThemeContextValue | undefined>(undefined);

function getSystemTheme(): ResolvedTheme {
  if (typeof window === "undefined" || !window.matchMedia) return "light";
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

function applyHtmlThemeClass(resolved: ResolvedTheme) {
  if (typeof document === "undefined") return;
  const root = document.documentElement;
  root.classList.remove("light", "dark");
  root.classList.add(resolved);
}

export function ThemeProvider({ children }: { children: React.ReactNode }) {
  const [mode, setModeState] = useState<ThemePreference>("light");
  const [systemTheme, setSystemTheme] = useState<ResolvedTheme>("light");

  useEffect(() => {
    const saved = window.localStorage.getItem(THEME_STORAGE_KEY) as ThemePreference | null;
    if (saved === "light" || saved === "dark" || saved === "system") {
      setModeState(saved);
    }
    setSystemTheme(getSystemTheme());

    if (!window.matchMedia) return;
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const listener = (ev: MediaQueryListEvent) => {
      setSystemTheme(ev.matches ? "dark" : "light");
    };
    mq.addEventListener("change", listener);
    return () => mq.removeEventListener("change", listener);
  }, []);

  const resolvedTheme: ResolvedTheme = mode === "system" ? systemTheme : mode;

  useEffect(() => {
    applyHtmlThemeClass(resolvedTheme);
  }, [resolvedTheme]);

  const setMode = useCallback((next: ThemePreference) => {
    setModeState(next);
    if (typeof window !== "undefined") {
      window.localStorage.setItem(THEME_STORAGE_KEY, next);
    }
    if (getToken()) {
      apiRequest("/auth/theme-preference", {
        method: "PATCH",
        body: { theme_preference: next },
      }).catch(() => {});
    }
  }, []);

  const applyAccountTheme = useCallback((pref?: ThemePreference) => {
    if (!pref) return;
    if (typeof window !== "undefined") {
      const localExplicit = window.localStorage.getItem(THEME_STORAGE_KEY);
      if (!localExplicit && (pref === "light" || pref === "dark" || pref === "system")) {
        setModeState(pref);
      }
    }
  }, []);

  return (
    <ThemeContext.Provider value={{ mode, resolvedTheme, setMode, applyAccountTheme }}>
      {children}
    </ThemeContext.Provider>
  );
}

export function useTheme(): ThemeContextValue {
  const ctx = useContext(ThemeContext);
  if (!ctx) throw new Error("useTheme must be used inside ThemeProvider");
  return ctx;
}
