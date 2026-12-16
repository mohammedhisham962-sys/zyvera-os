import { parseJsonBody, proxyAuthorizedRequest } from '@/lib/auth/bff';

export async function GET() {
  return proxyAuthorizedRequest('GET', '/api/v1/notifications/preferences');
}

export async function PUT(request: Request) {
  const parsed = await parseJsonBody<Record<string, unknown>>(request);
  if (!parsed.ok) return parsed.response;
  return proxyAuthorizedRequest('PUT', '/api/v1/notifications/preferences', parsed.data);
}
