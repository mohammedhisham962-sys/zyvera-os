import { parseJsonBody, proxyAuthorizedRequest } from '@/lib/auth/bff';

export async function POST(
  request: Request,
  context: { params: Promise<{ id: string; ticketId: string }> }
) {
  const { id, ticketId } = await context.params;
  const parsed = await parseJsonBody<Record<string, unknown>>(request);
  const body = parsed.ok ? parsed.data : { auto_approve_plan: true };
  return proxyAuthorizedRequest(
    'POST',
    `/api/v1/organizations/${encodeURIComponent(id)}/orchestration/tickets/${encodeURIComponent(ticketId)}/run`,
    body,
    201,
    240_000
  );
}
