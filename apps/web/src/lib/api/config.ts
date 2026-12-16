export class ApiConfigurationError extends Error {
  constructor(message: string) {
    super(message);
    this.name = 'ApiConfigurationError';
  }
}

export function getApiBaseUrl(): string {
  // On the server, allow runtime API_INTERNAL_URL override before build-inlined NEXT_PUBLIC_API_URL.
  const serverOverride =
    typeof window === 'undefined' ? process.env['API_INTERNAL_URL']?.trim() : undefined;
  const raw = serverOverride || process.env.NEXT_PUBLIC_API_URL?.trim();
  if (!raw) {
    throw new ApiConfigurationError(
      'NEXT_PUBLIC_API_URL is not configured. Set it in apps/web/.env.local.'
    );
  }
  let parsed: URL;
  try {
    parsed = new URL(raw);
  } catch {
    throw new ApiConfigurationError(
      `NEXT_PUBLIC_API_URL is not a valid URL: "${raw}"`
    );
  }
  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
    throw new ApiConfigurationError(
      `NEXT_PUBLIC_API_URL must use http or https protocol.`
    );
  }
  return raw.replace(/\/+$/, '');
}
