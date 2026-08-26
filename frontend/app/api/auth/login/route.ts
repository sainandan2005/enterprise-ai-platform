import { NextRequest, NextResponse } from "next/server";
import { SERVER_API_V1, AUTH_TOKEN_COOKIE, REFRESH_TOKEN_COOKIE } from "@/lib/config";
import type { ApiEnvelope, LoginResponse } from "@/lib/types";

/**
 * POST /api/auth/login
 *
 * Proxies the FastAPI login endpoint and persists the returned JWT as a
 * cookie (`Secure` in production, `SameSite=Lax`) so middleware can guard
 * protected routes and client code can attach it as a bearer token.
 */
export async function POST(request: NextRequest) {
  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json(
      {
        success: false,
        error: { code: "VALIDATION_ERROR", message: "Invalid request body." },
      },
      { status: 400 },
    );
  }

  const upstream = await fetch(`${SERVER_API_V1}/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify(body),
  }).catch(() => null);

  if (!upstream) {
    return NextResponse.json(
      {
        success: false,
        error: {
          code: "INTERNAL_SERVER_ERROR",
          message: "Authentication service unreachable.",
        },
      },
      { status: 502 },
    );
  }

  const payload = (await upstream
    .json()
    .catch(() => null)) as ApiEnvelope<LoginResponse> | null;

  if (!upstream.ok || !payload?.success || !payload.data?.access_token) {
    const message =
      payload?.error?.message ?? "Invalid email or password.";
    const code = payload?.error?.code ?? "AUTHENTICATION_FAILED";
    return NextResponse.json(
      { success: false, error: { code, message } },
      { status: upstream.ok ? 401 : upstream.status },
    );
  }

  const maxAge =
    typeof payload.data.expires_in === "number" ? payload.data.expires_in : 60 * 60;

  const response = NextResponse.json({
    success: true,
    data: { user: payload.data.user ?? null },
  });

  response.cookies.set(AUTH_TOKEN_COOKIE, payload.data.access_token, {
    httpOnly: false,
    secure: process.env.NODE_ENV === "production",
    sameSite: "lax",
    path: "/",
    maxAge,
  });

  // Persist the refresh token (7d) so /api/auth/refresh can mint new access
  // tokens when the 60-minute access token expires.
  if (payload.data.refresh_token) {
    response.cookies.set(REFRESH_TOKEN_COOKIE, payload.data.refresh_token, {
      httpOnly: true,
      secure: process.env.NODE_ENV === "production",
      sameSite: "lax",
      path: "/",
      maxAge: 60 * 60 * 24 * 7,
    });
  }

  return response;
}
