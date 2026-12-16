import { NextRequest, NextResponse } from "next/server";
import { SERVER_API_V1, AUTH_TOKEN_COOKIE, REFRESH_TOKEN_COOKIE } from "@/lib/config";
import type { ApiEnvelope, LoginResponse } from "@/lib/types";

const COOKIE_BASE = {
  secure: process.env.NODE_ENV === "production",
  sameSite: "lax" as const,
  path: "/",
};

function clearSessionCookies(response: NextResponse): void {
  response.cookies.set(AUTH_TOKEN_COOKIE, "", {
    ...COOKIE_BASE,
    httpOnly: false,
    maxAge: 0,
  });
  response.cookies.set(REFRESH_TOKEN_COOKIE, "", {
    ...COOKIE_BASE,
    httpOnly: true,
    maxAge: 0,
  });
}

/** POST /api/auth/refresh — exchange the refresh token for a new access token. */
export async function POST(request: NextRequest) {
  const refreshToken = request.cookies.get(REFRESH_TOKEN_COOKIE)?.value;
  if (!refreshToken) {
    const response = NextResponse.json(
      {
        success: false,
        error: {
          code: "AUTHENTICATION_FAILED",
          message: "No active session.",
        },
      },
      { status: 401 },
    );
    // No refresh token means the stale access cookie cannot be recovered.
    clearSessionCookies(response);
    return response;
  }

  // Backend contract: POST /auth/refresh {refresh_token} — the refresh token
  // travels in the body and must be token-type "refresh".
  const upstream = await fetch(`${SERVER_API_V1}/auth/refresh`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify({ refresh_token: refreshToken }),
  }).catch(() => null);

  const payload = upstream
    ? ((await upstream.json().catch(() => null)) as ApiEnvelope<LoginResponse> | null)
    : null;

  const newAccess = payload?.data?.access_token ?? null;
  const newRefresh = payload?.data?.refresh_token ?? null;
  if (!upstream || !upstream.ok || !payload?.success || !newAccess) {
    const serviceUnavailable = !upstream || upstream.status >= 500;
    const response = NextResponse.json(
      {
        success: false,
        error: {
          code:
            payload?.error?.code ??
            (serviceUnavailable ? "SERVICE_UNAVAILABLE" : "AUTHENTICATION_FAILED"),
          message:
            payload?.error?.message ??
            (serviceUnavailable
              ? "Authentication service is temporarily unavailable."
              : "Session refresh failed."),
        },
      },
      { status: upstream?.ok ? 401 : (upstream?.status ?? 502) },
    );
    // Only discard the session when the backend actually rejected the refresh
    // token. A network error or 5xx is transient and must not log the user out.
    const authRejected =
      upstream?.status === 401 ||
      upstream?.status === 403 ||
      (Boolean(upstream?.ok) && (!payload?.success || !newAccess));
    if (authRejected) clearSessionCookies(response);
    return response;
  }

  // Rotate both cookies: the backend returns a fresh pair.
  const accessMaxAge =
    typeof payload?.data?.expires_in === "number" ? payload.data.expires_in : 60 * 60;

  const response = NextResponse.json({ success: true, data: null });
  response.cookies.set(AUTH_TOKEN_COOKIE, newAccess, {
    ...COOKIE_BASE,
    httpOnly: false,
    maxAge: accessMaxAge,
  });
  if (newRefresh) {
    response.cookies.set(REFRESH_TOKEN_COOKIE, newRefresh, {
      ...COOKIE_BASE,
      httpOnly: true,
      maxAge: 60 * 60 * 24 * 7,
    });
  }
  return response;
}
