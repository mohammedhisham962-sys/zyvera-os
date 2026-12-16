import { NextResponse } from 'next/server';
import {
  ApiConfigurationError,
  ApiError,
  ApiTimeoutError,
  ApiUnavailableError,
  apiClient,
  type BackendTokenResponse,
  type LoginPayload,
} from '@/lib/api';
import {
  AUTH_COOKIE_NAME,
  buildSessionCookieOptions,
  shouldUseSecureCookie,
  stripTokenForClient,
} from '@/lib/auth/session';

export async function POST(request: Request) {
  let payload: LoginPayload;
  try {
    payload = (await request.json()) as LoginPayload;
  } catch {
    return NextResponse.json(
      { detail: 'Invalid JSON request body.' },
      { status: 400 }
    );
  }

  try {
    const data = await apiClient.post<BackendTokenResponse, LoginPayload>(
      '/api/v1/auth/login',
      payload
    );
    const response = NextResponse.json(stripTokenForClient(data), { status: 200 });
    response.cookies.set(
      AUTH_COOKIE_NAME,
      data.access_token,
      buildSessionCookieOptions(data.expires_in, shouldUseSecureCookie(request))
    );
    return response;
  } catch (err) {
    if (err instanceof ApiError) {
      return NextResponse.json({ detail: err.detail }, { status: err.status });
    }
    if (err instanceof ApiTimeoutError) {
      return NextResponse.json({ detail: err.message }, { status: 504 });
    }
    if (err instanceof ApiUnavailableError || err instanceof ApiConfigurationError) {
      return NextResponse.json({ detail: err.message }, { status: 503 });
    }
    return NextResponse.json(
      { detail: 'Unexpected authentication error.' },
      { status: 500 }
    );
  }
}
