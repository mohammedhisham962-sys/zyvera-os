import { parseJsonBody, proxyAuthorizedRequest } from '@/lib/auth/bff';

export async function GET(request: Request) {
  const { searchParams } = new URL(request.url);
  const query = new URLSearchParams();
  const search = searchParams.get('search')?.trim();
  const statusFilter = searchParams.get('status')?.trim();
  if (search) query.set('search', search);
  if (statusFilter) query.set('status', statusFilter);

  const qs = query.toString();
  const path = qs ? `/api/v1/organizations?${qs}` : '/api/v1/organizations';
  return proxyAuthorizedRequest('GET', path);
}

export async function POST(request: Request) {
  const parsed = await parseJsonBody<{ name: string; slug?: string }>(request);
  if (!parsed.ok) return parsed.response;
  return proxyAuthorizedRequest('POST', '/api/v1/organizations', parsed.data, 201);
}
