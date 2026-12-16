import { parseJsonBody, proxyAuthorizedRequest } from '@/lib/auth/bff';

export async function GET(
  _request: Request,
  context: { params: Promise<{ id: string; ticketId: string }> }
) {
  const { id, ticketId } = await context.params;
  return proxyAuthorizedRequest(
    'GET',
    `/api/v1/organizations/${encodeURIComponent(id)}/tickets/${encodeURIComponent(ticketId)}`
  );
}

export async function PATCH(
  request: Request,
  context: { params: Promise<{ id: string; ticketId: string }> }
) {
  const { id, ticketId } = await context.params;
  const parsed = await parseJsonBody<Record<string, unknown>>(request);
  if (!parsed.ok) return parsed.response;
  return proxyAuthorizedRequest(
    'PATCH',
    `/api/v1/organizations/${encodeURIComponent(id)}/tickets/${encodeURIComponent(ticketId)}`,
    parsed.data
  );
}
