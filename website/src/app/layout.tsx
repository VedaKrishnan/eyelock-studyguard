import type { Metadata } from "next";
import { AuthProvider } from "@/context/AuthContext";
import { NetworkProvider } from "@/context/NetworkContext";
import { ThemeProvider } from "@/context/ThemeContext";
import "./globals.css";

export const metadata: Metadata = {
  title: "EyeLock StudyGuard — AI Study Monitoring & Adaptive Learning",
  description:
    "AI-powered student study monitoring, adaptive exam planning, Ollama Llama tutoring, and parent reporting.",
};

const THEME_INIT_SCRIPT = `(function(){try{var k=localStorage.getItem('eyelock_web_theme')||'light';var r=k==='system'?(window.matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light'):k;document.documentElement.classList.remove('light','dark');document.documentElement.classList.add(r==='dark'?'dark':'light');}catch(e){document.documentElement.classList.add('light');}})();`;

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className="light" suppressHydrationWarning>
      <body className="min-h-screen bg-navy-950 text-slate-900 dark:text-slate-100 antialiased">
        <script dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} />
        <ThemeProvider>
          <NetworkProvider>
            <AuthProvider>{children}</AuthProvider>
          </NetworkProvider>
        </ThemeProvider>
      </body>
    </html>
  );
}
