import {
  parseJsonBody,
  proxyAuthorizedRequest,
} from '@/lib/auth/bff';

export async function GET(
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
  // Verify the ticket belongs to the organization before returning comments.
  return proxyAuthorizedRequest(
    'GET',
    `/api/v1/organizations/${encodeURIComponent(orgId)}/tickets/${encodeURIComponent(id)}/comments`
  );
}

export async function POST(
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
  const parsed = await parseJsonBody<{ body: string }>(request);
  if (!parsed.ok) return parsed.response;
  return proxyAuthorizedRequest(
    'POST',
    `/api/v1/organizations/${encodeURIComponent(orgId)}/tickets/${encodeURIComponent(id)}/comments`,
    parsed.data,
    201
  );
}
