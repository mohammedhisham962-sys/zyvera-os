import { proxyAuthorizedRequest } from '@/lib/auth/bff';

export async function GET(
  request: Request,
  context: { params: Promise<{ name: string }> }
) {
  const { name } = await context.params;
  const { search } = new URL(request.url);
  return proxyAuthorizedRequest(
    'GET',
    `/api/v1/ai-providers/${encodeURIComponent(name)}/models${search}`
  );
}
