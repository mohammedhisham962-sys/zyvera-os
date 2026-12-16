import { NextResponse } from 'next/server';
import {
  ApiConfigurationError,
  ApiError,
  ApiTimeoutError,
  ApiUnavailableError,
  apiClient,
  type BackendTokenResponse,
  type RegisterPayload,
} from '@/lib/api';
import {
  AUTH_COOKIE_NAME,
  buildSessionCookieOptions,
  shouldUseSecureCookie,
  stripTokenForClient,
} from '@/lib/auth/session';

export async function POST(request: Request) {
  let payload: RegisterPayload;
  try {
    payload = (await request.json()) as RegisterPayload;
  } catch {
    return NextResponse.json(
      { detail: 'Invalid JSON request body.' },
      { status: 400 }
    );
  }

  try {
    const data = await apiClient.post<BackendTokenResponse, RegisterPayload>(
      '/api/v1/auth/register',
      payload
    );
    const response = NextResponse.json(stripTokenForClient(data), { status: 201 });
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
      { detail: 'Unexpected registration error.' },
      { status: 500 }
    );
  }
}
