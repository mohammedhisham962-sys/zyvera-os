import { parseJsonBody, proxyAuthorizedRequest } from '@/lib/auth/bff';

export async function GET(
  request: Request,
  context: { params: Promise<{ id: string }> }
) {
  const { id } = await context.params;
  const { searchParams } = new URL(request.url);
  const query = new URLSearchParams();
  for (const key of ['search', 'status', 'technology']) {
    const val = searchParams.get(key)?.trim();
    if (val) query.set(key, val);
  }
  const qs = query.toString();
  const basePath = `/api/v1/organizations/${encodeURIComponent(id)}/projects`;
  return proxyAuthorizedRequest('GET', qs ? `${basePath}?${qs}` : basePath);
}

export async function POST(
  request: Request,
  context: { params: Promise<{ id: string }> }
) {
  const { id } = await context.params;
  const parsed = await parseJsonBody<Record<string, unknown>>(request);
  if (!parsed.ok) return parsed.response;
  return proxyAuthorizedRequest(
    'POST',
    `/api/v1/organizations/${encodeURIComponent(id)}/projects`,
    parsed.data,
    201
  );
}
