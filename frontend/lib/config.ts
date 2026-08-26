/**
 * Runtime configuration for the frontend.
 *
 * The backend FastAPI service is versioned under /api/v1. NEXT_PUBLIC_API_BASE_URL
 * defaults to the local development backend.
 */

const rawBaseUrl =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

export const API_BASE_URL = rawBaseUrl.replace(/\/+$/, "");

export const API_V1 = `${API_BASE_URL}/api/v1`;

/**
 * Base URL for SERVER-side fetches (Next.js route handlers, middleware).
 * Inside Docker the backend is reachable at http://backend:8000, not
 * localhost:8000 — so server routes must use a different origin than the
 * browser. Falls back to API_BASE_URL for non-Docker (local dev) setups.
 */
const rawServerBaseUrl =
  process.env.SERVER_API_BASE_URL ?? rawBaseUrl;

export const SERVER_API_BASE_URL = rawServerBaseUrl.replace(/\/+$/, "");

export const SERVER_API_V1 = `${SERVER_API_BASE_URL}/api/v1`;

/** Cookie carrying the JWT access token (set by Next.js route handlers). */
export const AUTH_TOKEN_COOKIE = "eai_access_token";

/** Cookie carrying the long-lived refresh token (httpOnly, set at login). */
export const REFRESH_TOKEN_COOKIE = "eai_refresh_token";

/** Routes that never require authentication. */
export const PUBLIC_PATHS = ["/login"];
