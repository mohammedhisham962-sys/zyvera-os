import { proxyAuthorizedRequest } from '@/lib/auth/bff';

export async function GET(
  _request: Request,
  context: { params: Promise<{ id: string }> }
) {
  const { id } = await context.params;
  return proxyAuthorizedRequest('GET', `/api/v1/projects/${encodeURIComponent(id)}`);
}
