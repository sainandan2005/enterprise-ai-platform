"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { fetchCurrentUser } from "@/lib/api-client";
import type { User } from "@/lib/types";

/**
 * Authenticated app shell.
 *
 * - 64px top bar (canvas, hairline bottom border) holding the wordmark,
 *   the workspace nav and the signed-in user + logout, so the full page width
 *   goes to content instead of a permanent left rail.
 * - Nav items sit flush in the bar; the active one is marked by a primary
 *   underline against the bottom hairline.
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
    <div className="flex min-h-screen flex-col">
      <header className="flex h-16 shrink-0 items-center gap-4 border-b border-hairline bg-canvas px-4 sm:px-6">
        <Link href="/chat" className="flex shrink-0 items-center gap-2">
          {/* Wordmark: monochrome triangle + name */}
          <svg width="18" height="18" viewBox="0 0 18 18" fill="none" aria-hidden>
            <path d="M9 1.5 17 16.5H1L9 1.5Z" fill="#171717" />
          </svg>
          <span className="hidden text-sm leading-5 font-medium tracking-body-sm sm:block">
            Enterprise AI
          </span>
        </Link>

        <nav
          aria-label="Workspace"
          className="flex min-w-0 items-stretch gap-1 overflow-x-auto"
        >
          {NAV_ITEMS.map((item) => {
            const active =
              pathname === item.href || pathname.startsWith(`${item.href}/`);
            return (
              <Link
                key={item.href}
                href={item.href}
                aria-current={active ? "page" : undefined}
                className={[
                  "relative flex shrink-0 items-center gap-2 whitespace-nowrap px-3 h-16",
                  "text-sm leading-5 tracking-body-sm transition-colors",
                  active
                    ? "font-medium text-ink"
                    : "text-body hover:text-ink",
                ].join(" ")}
              >
                {item.icon}
                {item.label}
                {active && (
                  <span
                    aria-hidden
                    className="absolute inset-x-1 bottom-0 h-0.5 rounded-full bg-primary"
                  />
                )}
              </Link>
            );
          })}
        </nav>

        <div className="ml-auto flex shrink-0 items-center gap-3">
          <div className="hidden text-right md:block">
            <p className="caption-mono truncate">{user?.email ?? "—"}</p>
            <p className="text-xs leading-4 text-mute">
              {user?.role ?? user?.full_name ?? "Signed in"}
            </p>
          </div>
          <button
            onClick={handleLogout}
            className="h-7 shrink-0 rounded-sm bg-canvas px-2 text-sm leading-5 font-medium tracking-body-sm text-ink shadow-level-1 transition-colors hover:bg-canvas-soft"
          >
            Log out
          </button>
        </div>
      </header>

      <main className="min-w-0 flex-1 px-4 py-6 sm:px-6 sm:py-8">
        <div className="mx-auto w-full max-w-page">{children}</div>
      </main>
    </div>
  );
}
