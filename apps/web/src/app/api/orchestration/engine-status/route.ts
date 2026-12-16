import { proxyAuthorizedRequest } from '@/lib/auth/bff';

export async function GET() {
  return proxyAuthorizedRequest('GET', '/api/v1/orchestration/engine-status');
}
