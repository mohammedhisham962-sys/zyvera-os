import { parseJsonBody, proxyAuthorizedRequest } from '@/lib/auth/bff';

export async function PATCH(
  request: Request,
  context: { params: Promise<{ agentType: string }> }
) {
  const { agentType } = await context.params;
  const parsed = await parseJsonBody<Record<string, unknown>>(request);
  if (!parsed.ok) return parsed.response;
  return proxyAuthorizedRequest(
    'PATCH',
    `/api/v1/agents/${encodeURIComponent(agentType)}`,
    parsed.data
  );
}
