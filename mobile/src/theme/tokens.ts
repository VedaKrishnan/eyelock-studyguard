export type ThemeMode = "light" | "dark" | "system";

export interface ThemePalette {
  bg: string;
  surface: string;
  surfaceAlt: string;
  inputBg: string;
  primary: string;
  primaryLight: string;
  accent: string;
  warning: string;
  danger: string;
  success: string;
  text: string;
  textMuted: string;
  border: string;
  heroCardBg: string;
  heroCardSub: string;
  successBg: string;
  successBorder: string;
  successText: string;
  warningBg: string;
  warningBorder: string;
  warningText: string;
  dangerBg: string;
  dangerBorder: string;
  dangerText: string;
  infoBg: string;
  infoBorder: string;
  infoText: string;
  chartZoneBg: string;
  tabBarBg: string;
  headerBg: string;
  overlayCardBg: string;
}

export const lightColors: ThemePalette = {
  bg: "#F4F7FB",
  surface: "#FFFFFF",
  surfaceAlt: "#EEF2FF",
  inputBg: "#FFFFFF",
  primary: "#1E40AF",
  primaryLight: "#3B82F6",
  accent: "#0D9488",
  warning: "#D97706",
  danger: "#DC2626",
  success: "#15803D",
  text: "#0F172A",
  textMuted: "#64748B",
  border: "#E2E8F0",
  heroCardBg: "#1E40AF",
  heroCardSub: "#DBEAFE",
  successBg: "#ECFDF5",
  successBorder: "#6EE7B7",
  successText: "#047857",
  warningBg: "#FFFBEB",
  warningBorder: "#FCD34D",
  warningText: "#B45309",
  dangerBg: "#FEF2F2",
  dangerBorder: "#FCA5A5",
  dangerText: "#B91C1C",
  infoBg: "#E0E7FF",
  infoBorder: "#A5B4FC",
  infoText: "#1E40AF",
  chartZoneBg: "#FEE2E2",
  tabBarBg: "#FFFFFF",
  headerBg: "#FFFFFF",
  overlayCardBg: "rgba(15, 23, 42, 0.72)",
};

export const darkColors: ThemePalette = {
  bg: "#0B1120",
  surface: "#111827",
  surfaceAlt: "#1E293B",
  inputBg: "#0F172A",
  primary: "#3B82F6",
  primaryLight: "#60A5FA",
  accent: "#14B8A6",
  warning: "#F59E0B",
  danger: "#EF4444",
  success: "#22C55E",
  text: "#F8FAFC",
  textMuted: "#94A3B8",
  border: "#293548",
  heroCardBg: "#1E3A8A",
  heroCardSub: "#BFDBFE",
  successBg: "#052E16",
  successBorder: "#166534",
  successText: "#86EFAC",
  warningBg: "#422006",
  warningBorder: "#92400E",
  warningText: "#FCD34D",
  dangerBg: "#450A0A",
  dangerBorder: "#991B1B",
  dangerText: "#FCA5A5",
  infoBg: "#172554",
  infoBorder: "#1E40AF",
  infoText: "#93C5FD",
  chartZoneBg: "#7F1D1D",
  tabBarBg: "#0F172A",
  headerBg: "#0F172A",
  overlayCardBg: "rgba(2, 6, 23, 0.84)",
};

// Backwards-compatible default reference for static fallbacks
export const colors = lightColors;

export const spacing = {
  xs: 6,
  sm: 10,
  md: 16,
  lg: 22,
  xl: 28,
};

export const radius = {
  sm: 8,
  md: 14,
  lg: 20,
};
