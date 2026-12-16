import { cookies } from 'next/headers';
import { NextResponse } from 'next/server';
import {
  ApiError,
  ApiTimeoutError,
  ApiUnavailableError,
  apiClient,
  type LogoutResponse,
} from '@/lib/api';
import {
  AUTH_COOKIE_NAME,
  buildClearCookieOptions,
  shouldUseSecureCookie,
} from '@/lib/auth/session';

export async function POST(request: Request) {
  const cookieStore = await cookies();
  const token = cookieStore.get(AUTH_COOKIE_NAME)?.value;
  const clearOptions = buildClearCookieOptions(shouldUseSecureCookie(request));

  if (!token) {
    const response = NextResponse.json(
      { message: 'Logged out successfully.' },
      { status: 200 }
    );
    response.cookies.set(AUTH_COOKIE_NAME, '', clearOptions);
    return response;
  }

  try {
    const backendRes = await apiClient.post<LogoutResponse>(
      '/api/v1/auth/logout',
      undefined,
      { token }
    );
    const response = NextResponse.json(backendRes, { status: 200 });
    response.cookies.set(AUTH_COOKIE_NAME, '', clearOptions);
    return response;
  } catch (err) {
    if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
      const response = NextResponse.json(
        { message: 'Session cleared.' },
        { status: 200 }
      );
      response.cookies.set(AUTH_COOKIE_NAME, '', clearOptions);
      return response;
    }
    if (err instanceof ApiUnavailableError || err instanceof ApiTimeoutError) {
      const response = NextResponse.json(
        { detail: err.message },
        { status: 503 }
      );
      response.cookies.set(AUTH_COOKIE_NAME, '', clearOptions);
      return response;
    }
    const response = NextResponse.json(
      { detail: 'Failed to revoke backend session.' },
      { status: 500 }
    );
    response.cookies.set(AUTH_COOKIE_NAME, '', clearOptions);
    return response;
  }
}
