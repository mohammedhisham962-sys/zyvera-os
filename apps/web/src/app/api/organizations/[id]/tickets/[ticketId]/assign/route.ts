import { parseJsonBody, proxyAuthorizedRequest } from '@/lib/auth/bff';

export async function PATCH(
  request: Request,
  context: { params: Promise<{ id: string; ticketId: string }> }
) {
  const { id, ticketId } = await context.params;
  const parsed = await parseJsonBody<{ assignee_id: string | null }>(request);
  if (!parsed.ok) return parsed.response;
  return proxyAuthorizedRequest(
    'PATCH',
    `/api/v1/organizations/${encodeURIComponent(id)}/tickets/${encodeURIComponent(ticketId)}/assign`,
    parsed.data
  );
}
