"use client";

import React, { useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  BarChart3,
  Bot,
  CalendarDays,
  Camera,
  ClipboardCheck,
  Database,
  Eye,
  Home,
  LockKeyhole,
  LogOut,
  Mail,
  Menu,
  ShieldAlert,
  ShieldCheck,
  UserCheck,
  Users,
  X,
} from "lucide-react";
import { OfflineBanner } from "@/components/OfflineBanner";
import { ThemeToggle } from "@/components/ThemeToggle";
import { useAuth } from "@/context/AuthContext";
import { UserRole } from "@/types/api";

interface NavItem {
  href: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
}

const STUDENT_NAV: NavItem[] = [
  { href: "/student", label: "Home", icon: Home },
  { href: "/student/monitor", label: "Camera Monitor", icon: Camera },
  { href: "/student/quiz", label: "Quizzes & Review", icon: ClipboardCheck },
  { href: "/student/attention-dataset", label: "Dataset Collector", icon: Database },
  { href: "/student/planner", label: "Exam Planner", icon: CalendarDays },
  { href: "/student/chat", label: "AI Chat", icon: Bot },
  { href: "/student/performance", label: "Performance", icon: BarChart3 },
  { href: "/student/profile", label: "Profile", icon: UserCheck },
  { href: "/student/security", label: "Account Security", icon: LockKeyhole },
  { href: "/student/privacy", label: "Privacy Dashboard", icon: ShieldAlert },
];

const PARENT_NAV: NavItem[] = [
  { href: "/parent", label: "Parent Dashboard", icon: Users },
  { href: "/parent/emails", label: "Email Reports", icon: Mail },
];

export function AppShell({
  role,
  title,
  subtitle,
  children,
}: {
  role: UserRole;
  title: string;
  subtitle?: string;
  children: React.ReactNode;
}) {
  const pathname = usePathname();
  const router = useRouter();
  const { user, logout } = useAuth();
  const [mobileOpen, setMobileOpen] = useState(false);

  const navItems = role === "student" ? STUDENT_NAV : PARENT_NAV;

  const handleLogout = () => {
    logout();
    router.push("/");
  };

  const renderNavLinks = (onNavigate?: () => void) => (
    <nav className="space-y-1" aria-label="Main Navigation">
      {navItems.map((item) => {
        const Icon = item.icon;
        const active =
          item.href === "/student" || item.href === "/parent"
            ? pathname === item.href
            : pathname.startsWith(item.href);

        return (
          <Link
            key={item.href}
            href={item.href}
            onClick={onNavigate}
            className={`flex items-center gap-3 rounded-xl px-3.5 py-2.5 text-sm font-medium transition ${
              active
                ? "border border-cyanbrand-500/40 bg-gradient-to-r from-electric-600/20 to-cyanbrand-500/15 text-cyanbrand-600 dark:text-cyanbrand-400 shadow-sm"
                : "text-slate-700 dark:text-slate-300 hover:bg-navy-800/80 hover:text-slate-900 dark:hover:text-white"
            }`}
          >
            <Icon className="h-4 w-4 shrink-0" />
            <span className="truncate">{item.label}</span>
          </Link>
        );
      })}
    </nav>
  );

  return (
    <div className="min-h-screen bg-navy-950 text-slate-900 dark:text-slate-100 lg:flex">
      {/* Desktop Sidebar */}
      <aside className="hidden w-64 shrink-0 flex-col justify-between border-r border-slate-200 dark:border-slate-800/80 bg-navy-900/95 p-5 lg:flex">
        <div>
          <Link href="/" className="mb-6 flex items-center gap-2.5">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-electric-600 to-cyanbrand-500 shadow-md shadow-electric-600/30 sg-preserve-white">
              <Eye className="h-5 w-5 text-white" />
            </div>
            <div>
              <p className="text-sm font-bold tracking-tight text-slate-900 dark:text-white">EyeLock</p>
              <p className="text-xs font-medium text-cyanbrand-600 dark:text-cyanbrand-400">StudyGuard</p>
            </div>
          </Link>

          <div className="mb-5 rounded-xl border border-slate-200 dark:border-slate-800 bg-navy-950/70 px-3 py-2.5">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
              {role === "student" ? "Student Workspace" : "Parent Portal"}
            </p>
            <p className="truncate text-sm font-semibold text-slate-900 dark:text-white">
              {user?.full_name || "Loading..."}
            </p>
            <p className="truncate text-xs text-slate-500 dark:text-slate-400">{user?.email}</p>
          </div>

          {renderNavLinks()}
        </div>

        <div className="space-y-3 border-t border-slate-200 dark:border-slate-800 pt-4">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">Theme</span>
            <ThemeToggle compact />
          </div>
          <div className="flex items-center gap-2 text-xs text-slate-500 dark:text-slate-400">
            <ShieldCheck className="h-4 w-4 text-cyanbrand-500 dark:text-cyanbrand-400 shrink-0" />
            <span>Role-Isolated Session</span>
          </div>
          <button
            type="button"
            onClick={handleLogout}
            className="flex w-full items-center justify-center gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-sm font-semibold text-rose-600 dark:text-rose-300 transition hover:bg-rose-500/20"
          >
            <LogOut className="h-4 w-4" />
            <span>Sign Out</span>
          </button>
        </div>
      </aside>

      {/* Mobile / Tablet Top Header */}
      <div className="sticky top-0 z-30 flex items-center justify-between border-b border-slate-200 dark:border-slate-800 bg-navy-900/95 px-4 py-3 backdrop-blur lg:hidden">
        <Link href="/" className="flex items-center gap-2">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-gradient-to-br from-electric-600 to-cyanbrand-500 sg-preserve-white">
            <Eye className="h-4 w-4 text-white" />
          </div>
          <span className="text-sm font-bold text-slate-900 dark:text-white">EyeLock StudyGuard</span>
        </Link>
        <div className="flex items-center gap-2">
          <ThemeToggle compact />
          <button
            type="button"
            onClick={() => setMobileOpen((prev) => !prev)}
            aria-label="Toggle Menu"
            className="rounded-lg border border-slate-300 dark:border-slate-700 bg-navy-800 p-2 text-slate-700 dark:text-slate-200"
          >
            {mobileOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
          </button>
        </div>
      </div>

      {/* Mobile Drawer */}
      {mobileOpen && (
        <div className="border-b border-slate-200 dark:border-slate-800 bg-navy-900 px-4 py-4 lg:hidden">
          {renderNavLinks(() => setMobileOpen(false))}
          <button
            type="button"
            onClick={handleLogout}
            className="mt-4 flex w-full items-center justify-center gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-sm font-semibold text-rose-600 dark:text-rose-300"
          >
            <LogOut className="h-4 w-4" />
            <span>Sign Out</span>
          </button>
        </div>
      )}

      {/* Main Content */}
      <main className="flex-1 min-w-0 px-4 py-6 sm:px-6 lg:px-10 lg:py-8">
        <div className="mx-auto max-w-6xl">
          <OfflineBanner />
          <header className="mb-6 flex flex-wrap items-start justify-between gap-3">
            <div>
              <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white sm:text-3xl">
                {title}
              </h1>
              {subtitle && <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">{subtitle}</p>}
            </div>
          </header>
          {children}
        </div>
      </main>
    </div>
  );
}
