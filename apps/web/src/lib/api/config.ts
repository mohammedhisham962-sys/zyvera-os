export class ApiConfigurationError extends Error {
  constructor(message: string) {
    super(message);
    this.name = 'ApiConfigurationError';
  }
}

export function getApiBaseUrl(): string {
  // On the server, prefer Vercel Services binding (API_URL), then API_INTERNAL_URL, then NEXT_PUBLIC_API_URL.
  const serverOverride =
    typeof window === 'undefined'
      ? process.env['API_URL']?.trim() || process.env['API_INTERNAL_URL']?.trim()
      : undefined;
  const raw = serverOverride || process.env.NEXT_PUBLIC_API_URL?.trim();
  if (!raw) {
    throw new ApiConfigurationError(
      'API_URL / NEXT_PUBLIC_API_URL is not configured. Set NEXT_PUBLIC_API_URL in apps/web/.env.local or bind the api service on Vercel.'
    );
  }
  let parsed: URL;
  try {
    parsed = new URL(raw);
  } catch {
    throw new ApiConfigurationError(
      `API base URL is not a valid URL: "${raw}"`
    );
  }
  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
    throw new ApiConfigurationError(
      `API base URL must use http or https protocol.`
    );
  }
  return raw.replace(/\/+$/, '');
}
