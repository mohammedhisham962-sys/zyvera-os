import { proxyAuthorizedRequest } from '@/lib/auth/bff';

export async function GET(
  _request: Request,
  context: { params: Promise<{ id: string; runId: string }> }
) {
  const { id, runId } = await context.params;
  return proxyAuthorizedRequest(
    'GET',
    `/api/v1/organizations/${encodeURIComponent(id)}/orchestration/runs/${encodeURIComponent(runId)}`
  );
}
