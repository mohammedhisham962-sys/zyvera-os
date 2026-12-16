import { parseJsonBody, proxyAuthorizedRequest } from '@/lib/auth/bff';

export async function PATCH(
  request: Request,
  context: { params: Promise<{ credentialId: string }> }
) {
  const { credentialId } = await context.params;
  const parsed = await parseJsonBody<Record<string, unknown>>(request);
  if (!parsed.ok) return parsed.response;
  return proxyAuthorizedRequest(
    'PATCH',
    `/api/v1/ai-providers/credentials/${encodeURIComponent(credentialId)}`,
    parsed.data
  );
}

export async function DELETE(
  request: Request,
  context: { params: Promise<{ credentialId: string }> }
) {
  const { credentialId } = await context.params;
  const { search } = new URL(request.url);
  return proxyAuthorizedRequest(
    'DELETE',
    `/api/v1/ai-providers/credentials/${encodeURIComponent(credentialId)}${search}`
  );
}
