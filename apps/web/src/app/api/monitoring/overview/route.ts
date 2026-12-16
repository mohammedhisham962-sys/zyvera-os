import { proxyAuthorizedRequest } from '@/lib/auth/bff';

export async function GET() {
  return proxyAuthorizedRequest('GET', '/api/v1/monitoring/overview');
}
