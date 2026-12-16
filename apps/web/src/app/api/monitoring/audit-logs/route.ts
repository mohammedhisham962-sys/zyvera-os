import { proxyAuthorizedRequest } from '@/lib/auth/bff';

export async function GET(request: Request) {
  const qs = new URL(request.url).searchParams.toString();
  return proxyAuthorizedRequest(
    'GET',
    qs ? `/api/v1/monitoring/audit-logs?${qs}` : '/api/v1/monitoring/audit-logs'
  );
}
