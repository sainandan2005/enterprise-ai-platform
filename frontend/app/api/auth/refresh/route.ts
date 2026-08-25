import { NextRequest, NextResponse } from "next/server";
import { SERVER_API_V1, AUTH_TOKEN_COOKIE } from "@/lib/config";
import type { ApiEnvelope, LoginResponse } from "@/lib/types";

/** POST /api/auth/refresh — exchange the current session for a fresh token. */
export async function POST(request: NextRequest) {
  const token = request.cookies.get(AUTH_TOKEN_COOKIE)?.value;
  if (!token) {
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

  const upstream = await fetch(`${SERVER_API_V1}/auth/refresh`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}`, Accept: "application/json" },
  }).catch(() => null);

  const payload = upstream
    ? ((await upstream.json().catch(() => null)) as ApiEnvelope<LoginResponse> | null)
    : null;

  if (!upstream || !upstream.ok || !payload?.success || !payload.data?.access_token) {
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
    return response;
  }

  const maxAge =
    typeof payload.data.expires_in === "number" ? payload.data.expires_in : 60 * 60;

  const response = NextResponse.json({ success: true, data: null });
  response.cookies.set(AUTH_TOKEN_COOKIE, payload.data.access_token, {
    httpOnly: false,
    secure: process.env.NODE_ENV === "production",
    sameSite: "lax",
    path: "/",
    maxAge,
  });
  return response;
}
