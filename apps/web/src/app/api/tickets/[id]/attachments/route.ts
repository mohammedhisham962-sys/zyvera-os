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
  return proxyAuthorizedRequest(
    'GET',
    `/api/v1/organizations/${encodeURIComponent(orgId)}/tickets/${encodeURIComponent(id)}/attachments`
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
  const parsed = await parseJsonBody<{
    filename: string;
    content_type: string;
    size_bytes: number;
    storage_key?: string | null;
  }>(request);
  if (!parsed.ok) return parsed.response;
  return proxyAuthorizedRequest(
    'POST',
    `/api/v1/organizations/${encodeURIComponent(orgId)}/tickets/${encodeURIComponent(id)}/attachments`,
    parsed.data,
    201
  );
}
