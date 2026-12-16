import { parseJsonBody, proxyAuthorizedRequest } from '@/lib/auth/bff';

export async function POST(
  request: Request,
  context: { params: Promise<{ id: string; approvalId: string }> }
) {
  const { id, approvalId } = await context.params;
  const parsed = await parseJsonBody<Record<string, unknown>>(request);
  if (!parsed.ok) return parsed.response;
  return proxyAuthorizedRequest(
    'POST',
    `/api/v1/organizations/${encodeURIComponent(id)}/approvals/${encodeURIComponent(approvalId)}/decide`,
    parsed.data
  );
}
