import { proxyAuthorizedRequest } from '@/lib/auth/bff';

export async function DELETE(
  _request: Request,
  context: { params: Promise<{ id: string; projectId: string; memberId: string }> }
) {
  const { id, projectId, memberId } = await context.params;
  return proxyAuthorizedRequest(
    'DELETE',
    `/api/v1/organizations/${encodeURIComponent(id)}/projects/${encodeURIComponent(projectId)}/members/${encodeURIComponent(memberId)}`
  );
}
