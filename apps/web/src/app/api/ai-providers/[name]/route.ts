import { parseJsonBody, proxyAuthorizedRequest } from '@/lib/auth/bff';

export async function PATCH(
  request: Request,
  context: { params: Promise<{ name: string }> }
) {
  const { name } = await context.params;
  const parsed = await parseJsonBody<Record<string, unknown>>(request);
  if (!parsed.ok) return parsed.response;
  return proxyAuthorizedRequest(
    'PATCH',
    `/api/v1/ai-providers/${encodeURIComponent(name)}`,
    parsed.data
  );
}
