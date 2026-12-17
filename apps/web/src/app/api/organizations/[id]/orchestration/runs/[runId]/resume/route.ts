import { parseJsonBody, proxyAuthorizedRequest } from '@/lib/auth/bff';

export async function POST(
  request: Request,
  context: { params: Promise<{ id: string; runId: string }> }
) {
  const { id, runId } = await context.params;
  const parsed = await parseJsonBody<Record<string, unknown>>(request);
  if (!parsed.ok) return parsed.response;
  return proxyAuthorizedRequest(
    'POST',
    `/api/v1/organizations/${encodeURIComponent(id)}/orchestration/runs/${encodeURIComponent(runId)}/resume`,
    parsed.data,
    200,
    240_000
  );
}
