import { proxyAuthorizedRequest } from '@/lib/auth/bff';

export async function GET(request: Request) {
  const { searchParams } = new URL(request.url);
  const query = new URLSearchParams();
  for (const key of [
    'organization_id',
    'project_id',
    'search',
    'status',
    'priority',
    'ticket_type',
  ]) {
    const val = searchParams.get(key)?.trim();
    if (val) query.set(key, val);
  }
  const qs = query.toString();
  return proxyAuthorizedRequest('GET', qs ? `/api/v1/tickets?${qs}` : '/api/v1/tickets');
}
