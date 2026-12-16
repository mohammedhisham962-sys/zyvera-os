import { cookies } from 'next/headers';
import { NextResponse } from 'next/server';
import {
  ApiConfigurationError,
  ApiError,
  ApiTimeoutError,
  ApiUnavailableError,
  apiClient,
  type MeResponse,
} from '@/lib/api';
import {
  AUTH_COOKIE_NAME,
  buildClearCookieOptions,
  shouldUseSecureCookie,
} from '@/lib/auth/session';

export async function GET(request: Request) {
  const cookieStore = await cookies();
  const token = cookieStore.get(AUTH_COOKIE_NAME)?.value;
  const clearOptions = buildClearCookieOptions(shouldUseSecureCookie(request));

  if (!token) {
    return NextResponse.json(
      { detail: 'Not authenticated.' },
      { status: 401 }
    );
  }

  try {
    const me = await apiClient.get<MeResponse>('/api/v1/auth/me', { token });
    return NextResponse.json(me, { status: 200 });
  } catch (err) {
    if (err instanceof ApiError) {
      const response = NextResponse.json(
        { detail: err.detail },
        { status: err.status }
      );
      if (err.status === 401 || err.status === 403) {
        response.cookies.set(AUTH_COOKIE_NAME, '', clearOptions);
      }
      return response;
    }
    if (err instanceof ApiTimeoutError) {
      return NextResponse.json({ detail: err.message }, { status: 504 });
    }
    if (err instanceof ApiUnavailableError || err instanceof ApiConfigurationError) {
      return NextResponse.json({ detail: err.message }, { status: 503 });
    }
    return NextResponse.json(
      { detail: 'Unable to verify session.' },
      { status: 500 }
    );
  }
}
