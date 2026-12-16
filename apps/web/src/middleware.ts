import { NextResponse } from 'next/server';
import type { NextRequest } from 'next/server';

const MUTATING_METHODS = new Set(['POST', 'PUT', 'PATCH', 'DELETE']);

function expectedHostFromRequest(request: NextRequest): string | null {
  const forwardedHost = request.headers.get('x-forwarded-host');
  const host = (forwardedHost ?? request.headers.get('host') ?? '').split(',')[0].trim().toLowerCase();
  return host || null;
}

export function middleware(request: NextRequest) {
  if (!MUTATING_METHODS.has(request.method.toUpperCase())) {
    return NextResponse.next();
  }

  const secFetchSite = (request.headers.get('sec-fetch-site') ?? '').trim().toLowerCase();
  if (secFetchSite === 'cross-site') {
    return NextResponse.json(
      { detail: 'Cross-site state-changing requests are prohibited.' },
      { status: 403 }
    );
  }

  const origin = request.headers.get('origin');
  const expectedHost = expectedHostFromRequest(request);
  if (origin && expectedHost) {
    try {
      const parsedOrigin = new URL(origin);
      if (parsedOrigin.host.toLowerCase() !== expectedHost) {
        return NextResponse.json(
          { detail: 'CSRF protection blocked mismatched Origin header.' },
          { status: 403 }
        );
      }
    } catch {
      return NextResponse.json(
        { detail: 'Malformed Origin header.' },
        { status: 403 }
      );
    }
  }

  return NextResponse.next();
}

export const config = {
  matcher: ['/api/:path*'],
};
