import { proxyAuthorizedRequest } from '@/lib/auth/bff';

export async function GET(
  request: Request,
  context: { params: Promise<{ agentType: string }> }
) {
  const { agentType } = await context.params;
  const qs = new URL(request.url).searchParams.toString();
  return proxyAuthorizedRequest(
    'GET',
    qs
      ? `/api/v1/agents/${encodeURIComponent(agentType)}/events?${qs}`
      : `/api/v1/agents/${encodeURIComponent(agentType)}/events`
  );
}
