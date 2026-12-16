import {
  parseJsonBody,
  proxyAuthorizedRequest,
} from '@/lib/auth/bff';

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
    response: string;
    clarification_id?: string | null;
    expected_version?: number;
  }>(request);
  if (!parsed.ok) return parsed.response;
  return proxyAuthorizedRequest(
    'POST',
    `/api/v1/organizations/${encodeURIComponent(orgId)}/tickets/${encodeURIComponent(id)}/clarifications/respond`,
    parsed.data,
    201
  );
}
