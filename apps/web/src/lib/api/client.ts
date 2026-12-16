import { getApiBaseUrl } from './config';
import type { ApiErrorBody } from './types';

export const DEFAULT_API_TIMEOUT_MS = 10_000;

export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;
  readonly data: unknown;

  constructor(status: number, detail: string, data?: unknown) {
    super(detail);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
    this.data = data;
  }
}

export class ApiTimeoutError extends Error {
  readonly timeoutMs: number;

  constructor(timeoutMs: number) {
    super(`API request timed out after ${timeoutMs}ms.`);
    this.name = 'ApiTimeoutError';
    this.timeoutMs = timeoutMs;
  }
}

export class ApiUnavailableError extends Error {
  constructor(message = 'Backend API service is currently unavailable.') {
    super(message);
    this.name = 'ApiUnavailableError';
  }
}

export interface ApiRequestOptions {
  token?: string;
  headers?: Record<string, string>;
  timeoutMs?: number;
  signal?: AbortSignal;
  baseUrl?: string;
  cache?: RequestCache;
}

function extractErrorDetail(body: unknown, fallbackStatusText: string): string {
  if (!body || typeof body !== 'object') {
    return fallbackStatusText || 'Request failed.';
  }
  const typed = body as ApiErrorBody;
  if (typeof typed.detail === 'string' && typed.detail.trim()) {
    return typed.detail;
  }
  if (Array.isArray(typed.detail) && typed.detail.length > 0) {
    const first = typed.detail[0];
    if (first && typeof first.msg === 'string') {
      return first.msg;
    }
  }
  return fallbackStatusText || 'Request failed.';
}

export class ApiClient {
  private readonly defaultTimeoutMs: number;
  private readonly overrideBaseUrl?: string;

  constructor(options?: { timeoutMs?: number; baseUrl?: string }) {
    this.defaultTimeoutMs = options?.timeoutMs ?? DEFAULT_API_TIMEOUT_MS;
    this.overrideBaseUrl = options?.baseUrl;
  }

  private resolveUrl(path: string, override?: string): string {
    const base = (override ?? this.overrideBaseUrl ?? getApiBaseUrl()).replace(/\/+$/, '');
    const normalizedPath = path.startsWith('/') ? path : `/${path}`;
    return `${base}${normalizedPath}`;
  }

  async request<T>(
    method: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE',
    path: string,
    body?: unknown,
    options?: ApiRequestOptions
  ): Promise<T> {
    const url = this.resolveUrl(path, options?.baseUrl);
    const timeoutMs = options?.timeoutMs ?? this.defaultTimeoutMs;
    const controller = new AbortController();
    let timedOut = false;

    const timer = setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, timeoutMs);

    const externalSignal = options?.signal;
    const onExternalAbort = () => controller.abort();
    if (externalSignal) {
      if (externalSignal.aborted) {
        clearTimeout(timer);
        controller.abort();
      } else {
        externalSignal.addEventListener('abort', onExternalAbort, { once: true });
      }
    }

    const headers: Record<string, string> = {
      Accept: 'application/json',
      ...options?.headers,
    };

    if (body !== undefined) {
      headers['Content-Type'] = 'application/json';
    }
    if (options?.token) {
      headers.Authorization = `Bearer ${options.token}`;
    }

    let response: Response;
    try {
      response = await fetch(url, {
        method,
        headers,
        body: body !== undefined ? JSON.stringify(body) : undefined,
        signal: controller.signal,
        cache: options?.cache ?? 'no-store',
      });
    } catch (err) {
      if (timedOut) {
        throw new ApiTimeoutError(timeoutMs);
      }
      if (err instanceof Error && err.name === 'AbortError') {
        throw err;
      }
      throw new ApiUnavailableError(
        'Unable to connect to the Zyvera OS API service. Verify the backend server is running.'
      );
    } finally {
      clearTimeout(timer);
      if (externalSignal) {
        externalSignal.removeEventListener('abort', onExternalAbort);
      }
    }

    if (response.status === 204) {
      return undefined as T;
    }

    const contentType = response.headers.get('content-type') ?? '';
    const parsedBody = contentType.includes('application/json')
      ? await response.json().catch(() => null)
      : await response.text().catch(() => null);

    if (!response.ok) {
      throw new ApiError(
        response.status,
        extractErrorDetail(parsedBody, response.statusText),
        parsedBody
      );
    }

    return parsedBody as T;
  }

  get<T>(path: string, options?: ApiRequestOptions): Promise<T> {
    return this.request<T>('GET', path, undefined, options);
  }

  post<T, B = unknown>(
    path: string,
    body?: B,
    options?: ApiRequestOptions
  ): Promise<T> {
    return this.request<T>('POST', path, body, options);
  }

  patch<T, B = unknown>(
    path: string,
    body?: B,
    options?: ApiRequestOptions
  ): Promise<T> {
    return this.request<T>('PATCH', path, body, options);
  }

  delete<T = void>(path: string, options?: ApiRequestOptions): Promise<T> {
    return this.request<T>('DELETE', path, undefined, options);
  }
}

export const apiClient = new ApiClient();
