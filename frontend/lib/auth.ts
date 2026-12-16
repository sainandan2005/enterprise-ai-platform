"use client";

/**
 * Client-side auth helpers.
 *
 * The JWT access token is stored by the Next.js route handlers
 * (`/api/auth/login`, `/api/auth/logout`) as a cookie so it can be sent as a
 * bearer token on API requests and inspected by middleware for route guards.
 */

/** Best-effort JWT expiry check. Returns true when the token looks expired. */
export function isTokenExpired(token: string): boolean {
  try {
    const [, payload] = token.split(".");
    if (!payload) return false;
    const decoded = JSON.parse(
      atob(payload.replace(/-/g, "+").replace(/_/g, "/")),
    ) as { exp?: number };
    if (!decoded.exp) return false;
    return decoded.exp * 1000 <= Date.now();
  } catch {
    return false;
  }
}

/** Redirect helper used when a protected page detects a missing session client-side. */
export function redirectToLogin(): void {
  if (typeof window === "undefined" || window.location.pathname === "/login") return;
  const next = `${window.location.pathname}${window.location.search}`;
  window.location.replace(`/login?next=${encodeURIComponent(next)}`);
}

/**
 * Validate a post-login `next` target.
 *
 * Only same-origin absolute paths are allowed. Protocol-relative URLs
 * (`//evil.com`), backslash variants (`/\evil.com`), absolute URLs, control
 * characters, and `/login` or `/api/*` targets fall back to `/chat`.
 */
export function safeNextPath(
  candidate: string | null | undefined,
  fallback = "/chat",
): string {
  if (!candidate || !candidate.startsWith("/")) return fallback;
  if (candidate.startsWith("//")) return fallback;
  // Browsers and URL parsers disagree about backslashes and control
  // characters; refuse them rather than trying to normalise.
  if (candidate.includes("\\")) return fallback;
  for (let index = 0; index < candidate.length; index += 1) {
    if (candidate.charCodeAt(index) < 0x20) return fallback;
  }
  try {
    const url = new URL(candidate, "http://internal.invalid");
    if (url.origin !== "http://internal.invalid") return fallback;
    if (url.pathname === "/login" || url.pathname.startsWith("/api/")) {
      return fallback;
    }
    return `${url.pathname}${url.search}${url.hash}`;
  } catch {
    return fallback;
  }
}
