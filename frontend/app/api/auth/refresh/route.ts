import { NextRequest, NextResponse } from "next/server";
import { SERVER_API_V1, AUTH_TOKEN_COOKIE, REFRESH_TOKEN_COOKIE } from "@/lib/config";
import type { ApiEnvelope, LoginResponse } from "@/lib/types";

/** POST /api/auth/refresh — exchange the refresh token for a new access token. */
export async function POST(request: NextRequest) {
  const refreshToken = request.cookies.get(REFRESH_TOKEN_COOKIE)?.value;
  if (!refreshToken) {
    return NextResponse.json(
      {
        success: false,
        error: {
          code: "AUTHENTICATION_FAILED",
          message: "No active session.",
        },
      },
      { status: 401 },
    );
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
    const response = NextResponse.json(
      {
        success: false,
        error: {
          code: payload?.error?.code ?? "AUTHENTICATION_FAILED",
          message: payload?.error?.message ?? "Session refresh failed.",
        },
      },
      { status: upstream?.ok ? 401 : (upstream?.status ?? 502) },
    );
    response.cookies.set(AUTH_TOKEN_COOKIE, "", { path: "/", maxAge: 0 });
    response.cookies.set(REFRESH_TOKEN_COOKIE, "", { path: "/", maxAge: 0 });
    return response;
  }

  // Rotate both cookies: the backend returns a fresh pair.
  const accessMaxAge =
    typeof payload?.data?.expires_in === "number" ? payload.data.expires_in : 60 * 60;

  const response = NextResponse.json({ success: true, data: null });
  response.cookies.set(AUTH_TOKEN_COOKIE, newAccess, {
    httpOnly: false,
    secure: process.env.NODE_ENV === "production",
    sameSite: "lax",
    path: "/",
    maxAge: accessMaxAge,
  });
  if (newRefresh) {
    response.cookies.set(REFRESH_TOKEN_COOKIE, newRefresh, {
      httpOnly: true,
      secure: process.env.NODE_ENV === "production",
      sameSite: "lax",
      path: "/",
      maxAge: 60 * 60 * 24 * 7,
    });
  }
  return response;
}
