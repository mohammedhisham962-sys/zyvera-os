import { proxyAuthorizedRequest } from '@/lib/auth/bff';

export async function POST(
  _request: Request,
  context: { params: Promise<{ id: string; projectId: string }> }
) {
  const { id, projectId } = await context.params;
  return proxyAuthorizedRequest(
    'POST',
    `/api/v1/organizations/${encodeURIComponent(id)}/projects/${encodeURIComponent(projectId)}/repository/verify`
  );
}
