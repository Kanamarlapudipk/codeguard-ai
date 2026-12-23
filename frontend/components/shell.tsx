"use client";

import Link from "next/link";
import Image from "next/image";
import { usePathname } from "next/navigation";
import { ThemeToggle } from "./theme-toggle";
import { useAuth } from "./auth-provider";

const nav = [
  { label: "Overview", href: "/overview", icon: "grid" },
  { label: "Repositories", href: "/repositories", icon: "repo" },
  { label: "Pull requests", href: "/pull-requests", icon: "git" },
  { label: "Findings", href: "/findings", icon: "bug" },
  { label: "Progress", href: "/progress", icon: "pulse" },
  { label: "Analytics", href: "/analytics", icon: "chart" },
];

function Icon({ name }: { name: string }) {
  const paths: Record<string, React.ReactNode> = {
    grid: <><rect x="3" y="3" width="7" height="7" rx="1" /><rect x="14" y="3" width="7" height="7" rx="1" /><rect x="3" y="14" width="7" height="7" rx="1" /><rect x="14" y="14" width="7" height="7" rx="1" /></>,
    repo: <><path d="M4 4h16v16H4z" /><path d="M8 8h8M8 12h8M8 16h5" /></>,
    git: <><circle cx="6" cy="6" r="2" /><circle cx="18" cy="18" r="2" /><circle cx="18" cy="6" r="2" /><path d="M8 6h4a6 6 0 0 1 6 6v4M6 8v10" /></>,
    bug: <><rect x="7" y="7" width="10" height="12" rx="5" /><path d="M12 7V3M8 3l4 4 4-4M4 11h3M17 11h3M4 16h3M17 16h3" /></>,
    pulse: <><path d="M3 12h4l2-5 4 10 2-5h6" /></>,
    chart: <><path d="M4 20V10M10 20V4M16 20v-7M22 20H2" /></>,
  };
  return <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{paths[name]}</svg>;
}

export function Shell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const {status,user}=useAuth();
  return (
    <div className="min-h-screen lg:grid lg:grid-cols-[248px_1fr]">
      <aside className="border-b bg-white px-3 py-3 lg:min-h-screen lg:border-b-0 lg:border-r lg:px-4 lg:py-5 dark:bg-slate-950">
        <Link href="/overview" className="flex h-11 items-center gap-3 px-2">
          <span className="grid h-9 w-9 place-items-center rounded-xl bg-violet-600 text-white">
            <svg width="19" height="19" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M12 2.5 19 5v6.2c0 4.5-2.9 8.2-7 10.3-4.1-2.1-7-5.8-7-10.3V5l7-2.5Z" stroke="currentColor" strokeWidth="1.8"/><path d="m8.5 12 2.2 2.2 4.8-5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"/></svg>
          </span>
          <div><p className="text-sm font-bold leading-4">CodeGuard</p><p className="text-[10px] font-medium text-slate-400">AI review workspace</p></div>
        </Link>
        <nav className="mt-3 flex gap-1 overflow-x-auto lg:mt-7 lg:flex-col" aria-label="Primary navigation">
          {nav.map((item) => {
            const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
            return (
              <Link key={item.href} href={item.href} className={`flex min-w-max items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition lg:min-w-0 ${active ? "bg-violet-50 text-violet-700 dark:bg-violet-950/70 dark:text-violet-300" : "text-slate-500 hover:bg-slate-50 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-900 dark:hover:text-white"}`}>
                <Icon name={item.icon} /><span>{item.label}</span>
              </Link>
            );
          })}
        </nav>
        <div className="mt-auto hidden border-t pt-4 lg:block">
          <Link href="/settings" className="flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium text-slate-500 hover:bg-slate-50 dark:hover:bg-slate-900">
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.9l.1.1-1.8 1.8-.1-.1a1.7 1.7 0 0 0-1.9-.3 1.7 1.7 0 0 0-1 1.6v.2h-2.6V20a1.7 1.7 0 0 0-1-1.6 1.7 1.7 0 0 0-1.9.3l-.1.1L7.6 17l.1-.1a1.7 1.7 0 0 0 .3-1.9A1.7 1.7 0 0 0 6.4 14H6v-2.6h.4A1.7 1.7 0 0 0 8 10.4a1.7 1.7 0 0 0-.3-1.9L7.6 8l1.8-1.8.1.1a1.7 1.7 0 0 0 1.9.3A1.7 1.7 0 0 0 12.4 5V4.8H15V5a1.7 1.7 0 0 0 1 1.6 1.7 1.7 0 0 0 1.9-.3l.1-.1L19.8 8l-.1.1a1.7 1.7 0 0 0-.3 1.9 1.7 1.7 0 0 0 1.6 1h.2V14H21a1.7 1.7 0 0 0-1.6 1Z"/></svg>
            Settings
          </Link>
        </div>
      </aside>
      <div className="min-w-0 bg-slate-50/70 dark:bg-slate-950">
        <header className="sticky top-0 z-30 flex h-16 items-center justify-between border-b bg-white/90 px-5 backdrop-blur-xl dark:border-slate-800 dark:bg-slate-950/90 lg:px-8">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-[0.16em] text-slate-400">Workspace</p>
            <p className="text-sm font-semibold">Code review operations</p>
          </div>
          <div className="flex items-center gap-2">
            {status==="authenticated"?(
              <Link href="/settings" className="hidden items-center gap-2 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-1.5 text-xs text-emerald-700 sm:flex dark:border-emerald-900 dark:bg-emerald-950 dark:text-emerald-300">
                {user?.avatar_url?<Image src={user.avatar_url} alt="" width={20} height={20} unoptimized className="h-5 w-5 rounded-full"/>:<span className="h-5 w-5 rounded-full bg-emerald-500"/>}
                <span>{user?.username||"GitHub connected"}</span>
              </Link>
            ):<span className="hidden rounded-full border px-3 py-1.5 text-xs text-slate-500 sm:inline">GitHub not connected</span>}
            <ThemeToggle />
          </div>
        </header>
        <main className="mx-auto max-w-[1500px] p-5 lg:p-8">{children}</main>
      </div>
    </div>
  );
}
