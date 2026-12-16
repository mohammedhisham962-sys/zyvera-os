import { proxyAuthorizedRequest } from '@/lib/auth/bff';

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
    `/api/v1/organizations/${encodeURIComponent(orgId)}/tickets/${encodeURIComponent(id)}/activity`
  );
}
