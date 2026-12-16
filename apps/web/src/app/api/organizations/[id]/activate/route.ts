import { proxyAuthorizedRequest } from '@/lib/auth/bff';

export async function POST(
  _request: Request,
  context: { params: Promise<{ id: string }> }
) {
  const { id } = await context.params;
  return proxyAuthorizedRequest(
    'POST',
    `/api/v1/organizations/${encodeURIComponent(id)}/activate`
  );
}
