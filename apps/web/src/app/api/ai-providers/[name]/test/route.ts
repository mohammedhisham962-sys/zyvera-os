import { proxyAuthorizedRequest } from '@/lib/auth/bff';

export async function POST(
  request: Request,
  context: { params: Promise<{ name: string }> }
) {
  const { name } = await context.params;
  let body: Record<string, unknown> | undefined;
  try {
    const raw = await request.text();
    if (raw.trim()) body = JSON.parse(raw) as Record<string, unknown>;
  } catch {
    body = undefined;
  }
  return proxyAuthorizedRequest(
    'POST',
    `/api/v1/ai-providers/${encodeURIComponent(name)}/test`,
    body,
    200,
    60_000
  );
}
