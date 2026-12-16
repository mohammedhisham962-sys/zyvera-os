import { parseJsonBody, proxyAuthorizedRequest } from '@/lib/auth/bff';

export async function PATCH(
  request: Request,
  context: { params: Promise<{ id: string; membershipId: string }> }
) {
  const { id, membershipId } = await context.params;
  const parsed = await parseJsonBody<{ role: string }>(request);
  if (!parsed.ok) return parsed.response;
  return proxyAuthorizedRequest(
    'PATCH',
    `/api/v1/organizations/${encodeURIComponent(id)}/memberships/${encodeURIComponent(membershipId)}`,
    parsed.data
  );
}

export async function DELETE(
  _request: Request,
  context: { params: Promise<{ id: string; membershipId: string }> }
) {
  const { id, membershipId } = await context.params;
  return proxyAuthorizedRequest(
    'DELETE',
    `/api/v1/organizations/${encodeURIComponent(id)}/memberships/${encodeURIComponent(membershipId)}`
  );
}
