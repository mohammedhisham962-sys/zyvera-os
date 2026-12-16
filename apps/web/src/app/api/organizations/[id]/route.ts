import { parseJsonBody, proxyAuthorizedRequest } from '@/lib/auth/bff';

export async function GET(
  _request: Request,
  context: { params: Promise<{ id: string }> }
) {
  const { id } = await context.params;
  return proxyAuthorizedRequest('GET', `/api/v1/organizations/${encodeURIComponent(id)}`);
}

export async function PATCH(
  request: Request,
  context: { params: Promise<{ id: string }> }
) {
  const { id } = await context.params;
  const parsed = await parseJsonBody<{ name?: string; slug?: string }>(request);
  if (!parsed.ok) return parsed.response;
  return proxyAuthorizedRequest(
    'PATCH',
    `/api/v1/organizations/${encodeURIComponent(id)}`,
    parsed.data
  );
}
