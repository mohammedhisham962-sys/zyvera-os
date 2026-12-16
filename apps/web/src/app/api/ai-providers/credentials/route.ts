import { parseJsonBody, proxyAuthorizedRequest } from '@/lib/auth/bff';

export async function GET(request: Request) {
  const { search } = new URL(request.url);
  return proxyAuthorizedRequest('GET', `/api/v1/ai-providers/credentials${search}`);
}

export async function POST(request: Request) {
  const parsed = await parseJsonBody<Record<string, unknown>>(request);
  if (!parsed.ok) return parsed.response;
  return proxyAuthorizedRequest('POST', '/api/v1/ai-providers/credentials', parsed.data);
}
