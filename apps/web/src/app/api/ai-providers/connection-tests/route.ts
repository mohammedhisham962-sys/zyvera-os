import { proxyAuthorizedRequest } from '@/lib/auth/bff';

export async function GET(request: Request) {
  const { search } = new URL(request.url);
  return proxyAuthorizedRequest('GET', `/api/v1/ai-providers/connection-tests${search}`);
}
