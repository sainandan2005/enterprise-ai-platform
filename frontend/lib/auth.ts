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
  if (typeof window !== "undefined") {
    window.location.href = "/login";
  }
}
