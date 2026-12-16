import { proxyAuthorizedRequest } from '@/lib/auth/bff';

export async function POST() {
  return proxyAuthorizedRequest('POST', '/api/v1/notifications/read-all');
}
