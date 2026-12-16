import { NextRequest, NextResponse } from "next/server";
import { SERVER_API_V1, AUTH_TOKEN_COOKIE, REFRESH_TOKEN_COOKIE } from "@/lib/config";

/** POST /api/auth/logout — invalidate the server session and clear the cookies. */
export async function POST(request: NextRequest) {
  const token = request.cookies.get(AUTH_TOKEN_COOKIE)?.value;
  const refreshToken = request.cookies.get(REFRESH_TOKEN_COOKIE)?.value;

  // Send both tokens so the backend can revoke the access jti and the refresh
  // jti (the refresh cookie is httpOnly and never readable by client JS).
  if (token || refreshToken) {
    await fetch(`${SERVER_API_V1}/auth/logout`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({ refresh_token: refreshToken ?? null }),
    }).catch(() => undefined);
  }

  const response = NextResponse.json({ success: true, data: null });
  response.cookies.set(AUTH_TOKEN_COOKIE, "", {
    httpOnly: false,
    secure: process.env.NODE_ENV === "production",
    sameSite: "lax",
    path: "/",
    maxAge: 0,
  });
  // Also clear the refresh cookie — a full logout invalidates both tokens.
  response.cookies.set(REFRESH_TOKEN_COOKIE, "", {
    httpOnly: true,
    secure: process.env.NODE_ENV === "production",
    sameSite: "lax",
    path: "/",
    maxAge: 0,
  });
  return response;
}
