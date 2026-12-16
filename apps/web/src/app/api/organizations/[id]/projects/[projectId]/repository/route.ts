import { parseJsonBody, proxyAuthorizedRequest } from '@/lib/auth/bff';

export async function GET(
  _request: Request,
  context: { params: Promise<{ id: string; projectId: string }> }
) {
  const { id, projectId } = await context.params;
  return proxyAuthorizedRequest(
    'GET',
    `/api/v1/organizations/${encodeURIComponent(id)}/projects/${encodeURIComponent(projectId)}/repository`
  );
}

export async function PUT(
  request: Request,
  context: { params: Promise<{ id: string; projectId: string }> }
) {
  const { id, projectId } = await context.params;
  const parsed = await parseJsonBody<Record<string, unknown>>(request);
  if (!parsed.ok) return parsed.response;
  return proxyAuthorizedRequest(
    'PUT',
    `/api/v1/organizations/${encodeURIComponent(id)}/projects/${encodeURIComponent(projectId)}/repository`,
    parsed.data
  );
}
