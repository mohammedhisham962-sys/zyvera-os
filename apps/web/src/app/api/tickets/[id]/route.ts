import {
  parseJsonBody,
  proxyAuthorizedRequest,
} from '@/lib/auth/bff';

export async function GET(
  _request: Request,
  context: { params: Promise<{ id: string }> }
) {
  const { id } = await context.params;
  // Directory router resolves the ticket's organization and enforces membership.
  return proxyAuthorizedRequest(
    'GET',
    `/api/v1/tickets/${encodeURIComponent(id)}`
  );
}

export async function PATCH(
  request: Request,
  context: { params: Promise<{ id: string }> }
) {
  const { id } = await context.params;
  const orgId = new URL(request.url).searchParams.get('org_id')?.trim();
  if (!orgId) {
    return new Response(
      JSON.stringify({ detail: 'organization_id is required.' }),
      { status: 400, headers: { 'Content-Type': 'application/json' } }
    );
  }
  const parsed = await parseJsonBody<{
    title?: string;
    description?: string;
    ticket_type?: string;
    due_date?: string | null;
  }>(request);
  if (!parsed.ok) return parsed.response;
  return proxyAuthorizedRequest(
    'PATCH',
    `/api/v1/organizations/${encodeURIComponent(orgId)}/tickets/${encodeURIComponent(id)}`,
    parsed.data
  );
}
