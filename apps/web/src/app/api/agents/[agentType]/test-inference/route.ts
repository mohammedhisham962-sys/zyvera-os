import { proxyAuthorizedRequest } from '@/lib/auth/bff';

export async function POST(
  request: Request,
  context: { params: Promise<{ agentType: string }> }
) {
  const { agentType } = await context.params;
  let body: Record<string, unknown> | undefined;
  try {
    const raw = await request.text();
    if (raw.trim()) body = JSON.parse(raw) as Record<string, unknown>;
  } catch {
    body = undefined;
  }
  return proxyAuthorizedRequest(
    'POST',
    `/api/v1/agents/${encodeURIComponent(agentType)}/test-inference`,
    body,
    200,
    60_000
  );
}
