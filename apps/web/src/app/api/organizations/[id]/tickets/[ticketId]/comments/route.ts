import { parseJsonBody, proxyAuthorizedRequest } from '@/lib/auth/bff';

export async function GET(
  _request: Request,
  context: { params: Promise<{ id: string; ticketId: string }> }
) {
  const { id, ticketId } = await context.params;
  return proxyAuthorizedRequest(
    'GET',
    `/api/v1/organizations/${encodeURIComponent(id)}/tickets/${encodeURIComponent(ticketId)}/comments`
  );
}

export async function POST(
  request: Request,
  context: { params: Promise<{ id: string; ticketId: string }> }
) {
  const { id, ticketId } = await context.params;
  const parsed = await parseJsonBody<{ body: string }>(request);
  if (!parsed.ok) return parsed.response;
  return proxyAuthorizedRequest(
    'POST',
    `/api/v1/organizations/${encodeURIComponent(id)}/tickets/${encodeURIComponent(ticketId)}/comments`,
    parsed.data,
    201
  );
}
