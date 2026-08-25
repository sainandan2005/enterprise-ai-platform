"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { fetchCurrentUser } from "@/lib/api-client";
import type { User } from "@/lib/types";

/**
 * Authenticated app shell.
 *
 * - Left sidebar with ex-app-shell-row nav rows (active = primary left-edge
 *   indicator bar), mono eyebrows for section labels.
 * - 64px top nav-bar (canvas, hairline bottom border) with product name and
 *   the signed-in user + logout.
 */

const NAV_ITEMS = [
  {
    href: "/chat",
    label: "Chat",
    icon: (
      <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden>
        <path
          d="M2 3.5A1.5 1.5 0 0 1 3.5 2h9A1.5 1.5 0 0 1 14 3.5v6a1.5 1.5 0 0 1-1.5 1.5H6l-3.2 2.4A.5.5 0 0 1 2 13V3.5Z"
          stroke="currentColor"
          strokeWidth="1.2"
        />
      </svg>
    ),
  },
  {
    href: "/documents",
    label: "Documents",
    icon: (
      <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden>
        <path
          d="M4 1.5h5.5L12 4v9.5a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1v-11a1 1 0 0 1 1-1Z"
          stroke="currentColor"
          strokeWidth="1.2"
        />
        <path d="M9 1.5V5h3.5" stroke="currentColor" strokeWidth="1.2" />
      </svg>
    ),
  },
  {
    href: "/evaluation",
    label: "Evaluation",
    icon: (
      <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden>
        <path
          d="M2.5 12.5v-4M6 12.5v-8M9.5 12.5V6M13 12.5V3.5"
          stroke="currentColor"
          strokeWidth="1.2"
          strokeLinecap="round"
        />
      </svg>
    ),
  },
  {
    href: "/admin",
    label: "Administration",
    icon: (
      <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden>
        <circle cx="8" cy="8" r="2.5" stroke="currentColor" strokeWidth="1.2" />
        <path
          d="M8 1.5v2M8 12.5v2M1.5 8h2M12.5 8h2M3.4 3.4l1.4 1.4M11.2 11.2l1.4 1.4M12.6 3.4l-1.4 1.4M4.8 11.2 3.4 12.6"
          stroke="currentColor"
          strokeWidth="1.2"
          strokeLinecap="round"
        />
      </svg>
    ),
  },
];

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);

  useEffect(() => {
    fetchCurrentUser()
      .then(setUser)
      .catch(() => setUser(null));
  }, []);

  async function handleLogout() {
    await fetch("/api/auth/logout", { method: "POST" }).catch(() => undefined);
    router.replace("/login");
    router.refresh();
  }

  return (
    <div className="flex min-h-screen">
      {/* Sidebar */}
      <aside className="flex w-60 shrink-0 flex-col border-r border-hairline bg-canvas">
        <div className="flex h-16 items-center gap-2 border-b border-hairline px-6">
          {/* Wordmark: monochrome triangle + name */}
          <svg width="18" height="18" viewBox="0 0 18 18" fill="none" aria-hidden>
            <path d="M9 1.5 17 16.5H1L9 1.5Z" fill="#171717" />
          </svg>
          <span className="text-sm leading-5 font-medium tracking-body-sm">
            Enterprise AI
          </span>
        </div>

        <nav className="flex flex-col gap-1 px-3 py-4">
          <p className="eyebrow px-3 pb-2">Workspace</p>
          {NAV_ITEMS.map((item) => {
            const active =
              pathname === item.href || pathname.startsWith(`${item.href}/`);
            return (
              <Link
                key={item.href}
                href={item.href}
                className={[
                  "relative flex items-center gap-2 rounded-sm px-3 py-2",
                  "text-sm leading-5 tracking-body-sm transition-colors",
                  active
                    ? "bg-canvas-soft font-medium text-ink"
                    : "text-body hover:bg-canvas-soft hover:text-ink",
                ].join(" ")}
              >
                {active && (
                  <span
                    aria-hidden
                    className="absolute left-0 top-1/2 h-4 w-0.5 -translate-y-1/2 rounded-full bg-primary"
                  />
                )}
                {item.icon}
                {item.label}
              </Link>
            );
          })}
        </nav>

        <div className="mt-auto border-t border-hairline px-6 py-4">
          <p className="caption-mono truncate">{user?.email ?? "—"}</p>
          <p className="text-xs leading-4 text-mute">
            {user?.role ?? user?.full_name ?? "Signed in"}
          </p>
        </div>
      </aside>

      {/* Main column */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-16 items-center justify-end gap-3 border-b border-hairline bg-canvas px-6">
          <span className="caption-mono mr-auto hidden sm:block">
            api/v1
          </span>
          <button
            onClick={handleLogout}
            className="h-7 rounded-sm bg-canvas px-2 text-sm leading-5 font-medium tracking-body-sm text-ink shadow-level-1 transition-colors hover:bg-canvas-soft"
          >
            Log out
          </button>
        </header>
        <main className="min-w-0 flex-1 px-6 py-8">
          <div className="mx-auto w-full max-w-page">{children}</div>
        </main>
      </div>
    </div>
  );
}
