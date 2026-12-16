import { NextRequest, NextResponse } from "next/server";
import { AUTH_TOKEN_COOKIE, REFRESH_TOKEN_COOKIE } from "@/lib/config";

/**
 * Route guard: protected app routes require a session cookie.
 *
 * A session is either a live access-token cookie or a refresh-token cookie.
 * Keeping the route open when only the refresh cookie remains lets the client
 * exchange it for a fresh access token instead of bouncing the user to /login
 * on every navigation after the 60-minute access token expires. If the refresh
 * token is later rejected, /api/auth/refresh clears the cookies and the client
 * redirects back to /login with a safe `next` target.
 *
 * Public routes: /login, static assets, and the /api/auth session handlers.
 */
export function middleware(request: NextRequest) {
  const { pathname, search } = request.nextUrl;
  const accessToken = request.cookies.get(AUTH_TOKEN_COOKIE)?.value;
  const refreshToken = request.cookies.get(REFRESH_TOKEN_COOKIE)?.value;
  const hasSession = Boolean(accessToken?.trim() || refreshToken?.trim());

  const isLoginPage = pathname === "/login";

  if (!hasSession && !isLoginPage) {
    const loginUrl = new URL("/login", request.url);
    if (pathname !== "/") {
      // Preserve the query string so post-login navigation lands on the same
      // view. The login page validates this value before navigating.
      loginUrl.searchParams.set("next", `${pathname}${search}`);
    }
    return NextResponse.redirect(loginUrl);
  }

  if (hasSession && isLoginPage) {
    return NextResponse.redirect(new URL("/chat", request.url));
  }

  return NextResponse.next();
}

export const config = {
  matcher: [
    /*
     * Match all routes except:
     * - _next/static, _next/image (build assets)
     * - favicon and other files with extensions
     * - /api/auth (session handlers)
     */
    "/((?!_next/static|_next/image|favicon.ico|api/auth|.*\\..*).*)",
  ],
};
