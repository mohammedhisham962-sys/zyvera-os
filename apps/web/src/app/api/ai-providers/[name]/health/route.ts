import { proxyAuthorizedRequest } from '@/lib/auth/bff';

export async function POST(
  _request: Request,
  context: { params: Promise<{ name: string }> }
) {
  const { name } = await context.params;
  return proxyAuthorizedRequest('POST', `/api/v1/ai-providers/${encodeURIComponent(name)}/health`);
}
