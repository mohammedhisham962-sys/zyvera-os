import { cookies } from 'next/headers';
import {
  ApiConfigurationError,
  ApiError,
  ApiTimeoutError,
  ApiUnavailableError,
  apiClient,
  type BackendTokenResponse,
  type ClientAuthSessionResponse,
  type MeResponse,
} from '@/lib/api';

export const AUTH_COOKIE_NAME = 'zyvera_access_token';

export interface SessionCookieOptions {
  httpOnly: true;
  sameSite: 'lax';
  secure: boolean;
  path: string;
  maxAge: number;
}

export function shouldUseSecureCookie(request?: Request): boolean {
  if (process.env.COOKIE_SECURE === 'true') {
    return true;
  }
  if (process.env.COOKIE_SECURE === 'false') {
    return false;
  }
  if (request) {
    const forwardedProto = request.headers.get('x-forwarded-proto');
    if (forwardedProto) {
      return forwardedProto.split(',')[0].trim().toLowerCase() === 'https';
    }
    try {
      return new URL(request.url).protocol === 'https:';
    } catch {
      return false;
    }
  }
  return process.env.NODE_ENV === 'production';
}

export function buildSessionCookieOptions(
  maxAgeSeconds: number,
  secure: boolean = process.env.NODE_ENV === 'production'
): SessionCookieOptions {
  return {
    httpOnly: true,
    sameSite: 'lax',
    secure,
    path: '/',
    maxAge: Math.max(60, maxAgeSeconds),
  };
}

export function buildClearCookieOptions(
  secure: boolean = process.env.NODE_ENV === 'production'
): SessionCookieOptions {
  return {
    httpOnly: true,
    sameSite: 'lax',
    secure,
    path: '/',
    maxAge: 0,
  };
}

export function stripTokenForClient(
  payload: BackendTokenResponse
): ClientAuthSessionResponse {
  return {
    user: payload.user,
    organization: payload.organization,
    memberships: payload.memberships,
  };
}

export type ServerSessionResult =
  | { status: 'authenticated'; data: MeResponse }
  | { status: 'unauthenticated' }
  | { status: 'invalid' }
  | { status: 'unavailable'; message: string };

export async function validateServerSession(): Promise<ServerSessionResult> {
  const cookieStore = await cookies();
  const token = cookieStore.get(AUTH_COOKIE_NAME)?.value;

  if (!token) {
    return { status: 'unauthenticated' };
  }

  try {
    const me = await apiClient.get<MeResponse>('/api/v1/auth/me', { token });
    return { status: 'authenticated', data: me };
  } catch (err) {
    if (err instanceof ApiError) {
      if (err.status === 401 || err.status === 403) {
        return { status: 'invalid' };
      }
      return { status: 'unavailable', message: err.detail };
    }
    if (
      err instanceof ApiUnavailableError ||
      err instanceof ApiTimeoutError ||
      err instanceof ApiConfigurationError
    ) {
      return { status: 'unavailable', message: err.message };
    }
    return {
      status: 'unavailable',
      message: 'Unable to validate authentication session.',
    };
  }
}
