import { cookies } from 'next/headers';
import { NextResponse } from 'next/server';
import {
  ApiConfigurationError,
  ApiError,
  ApiTimeoutError,
  ApiUnavailableError,
  apiClient,
} from '@/lib/api';
import { AUTH_COOKIE_NAME } from '@/lib/auth/session';

export async function parseJsonBody<T>(
  request: Request
): Promise<{ ok: true; data: T } | { ok: false; response: NextResponse }> {
  try {
    const data = (await request.json()) as T;
    return { ok: true, data };
  } catch {
    return {
      ok: false,
      response: NextResponse.json(
        { detail: 'Invalid JSON request body.' },
        { status: 400 }
      ),
    };
  }
}

export async function proxyAuthorizedRequest(
  method: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE',
  backendPath: string,
  body?: unknown,
  successStatus = 200,
  timeoutMs?: number
): Promise<NextResponse> {
  const cookieStore = await cookies();
  const token = cookieStore.get(AUTH_COOKIE_NAME)?.value;

  if (!token) {
    return NextResponse.json({ detail: 'Not authenticated.' }, { status: 401 });
  }

  try {
    const data = await apiClient.request<unknown>(method, backendPath, body, {
      token,
      timeoutMs,
    });
    if (method === 'DELETE' && data === undefined) {
      return new NextResponse(null, { status: 204 });
    }
    return NextResponse.json(data, { status: successStatus });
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
      { detail: 'Unexpected backend integration error.' },
      { status: 500 }
    );
  }
}
