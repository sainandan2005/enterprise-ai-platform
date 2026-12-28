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
 * - Nav items are ghost pills (DESIGN.md nav-link); the active one keeps a soft
 *   fill and ink text, with no icon set to compete at that size.
 */

const NAV_ITEMS: { href: string; label: string; roles?: string[] }[] = [
  { href: "/chat", label: "Chat" },
  { href: "/documents", label: "Documents" },
  { href: "/evaluation", label: "Evaluation", roles: ["Administrator", "Engineering"] },
  { href: "/admin", label: "Administration", roles: ["Administrator"] },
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

  const visibleNavItems = NAV_ITEMS.filter(
    (item) => !item.roles || !user || (!!user.role && item.roles.includes(user.role)),
  );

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
          className="flex min-w-0 items-center gap-1 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
        >
          {visibleNavItems.map((item) => {
            const active =
              pathname === item.href || pathname.startsWith(`${item.href}/`);
            return (
              <Link
                key={item.href}
                href={item.href}
                aria-current={active ? "page" : undefined}
                className={[
                  "shrink-0 whitespace-nowrap rounded-full px-3 py-1.5",
                  "text-sm leading-5 tracking-body-sm transition-colors",
                  active
                    ? "bg-canvas-soft-2 font-medium text-ink"
                    : "text-body hover:bg-canvas-soft-2 hover:text-ink",
                ].join(" ")}
              >
                {item.label}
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
