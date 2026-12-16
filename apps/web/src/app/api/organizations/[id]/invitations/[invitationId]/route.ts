import { proxyAuthorizedRequest } from '@/lib/auth/bff';

export async function DELETE(
  _request: Request,
  context: { params: Promise<{ id: string; invitationId: string }> }
) {
  const { id, invitationId } = await context.params;
  return proxyAuthorizedRequest(
    'DELETE',
    `/api/v1/organizations/${encodeURIComponent(id)}/invitations/${encodeURIComponent(invitationId)}`
  );
}
