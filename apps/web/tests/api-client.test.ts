import assert from 'node:assert/strict';
import { afterEach, describe, it } from 'node:test';
import {
  ApiClient,
  ApiError,
  ApiTimeoutError,
  ApiUnavailableError,
} from '../src/lib/api/client';
import { ApiConfigurationError, getApiBaseUrl } from '../src/lib/api/config';

const originalFetch = globalThis.fetch;
const originalApiUrl = process.env.NEXT_PUBLIC_API_URL;
const originalServiceApiUrl = process.env.API_URL;
const originalInternalApiUrl = process.env.API_INTERNAL_URL;

afterEach(() => {
  globalThis.fetch = originalFetch;
  if (originalApiUrl === undefined) {
    delete process.env.NEXT_PUBLIC_API_URL;
  } else {
    process.env.NEXT_PUBLIC_API_URL = originalApiUrl;
  }
  if (originalServiceApiUrl === undefined) {
    delete process.env.API_URL;
  } else {
    process.env.API_URL = originalServiceApiUrl;
  }
  if (originalInternalApiUrl === undefined) {
    delete process.env.API_INTERNAL_URL;
  } else {
    process.env.API_INTERNAL_URL = originalInternalApiUrl;
  }
});

describe('getApiBaseUrl', () => {
  it('prefers Vercel Service binding API_URL over NEXT_PUBLIC_API_URL on the server', () => {
    process.env.API_URL = 'https://api.internal.vercel.app/';
    process.env.NEXT_PUBLIC_API_URL = 'http://127.0.0.1:8000';
    assert.equal(getApiBaseUrl(), 'https://api.internal.vercel.app');
  });

  it('reads NEXT_PUBLIC_API_URL and strips trailing slashes', () => {
    delete process.env.API_URL;
    delete process.env.API_INTERNAL_URL;
    process.env.NEXT_PUBLIC_API_URL = 'http://127.0.0.1:8000/';
    assert.equal(getApiBaseUrl(), 'http://127.0.0.1:8000');
  });

  it('throws ApiConfigurationError when all API URL variables are missing', () => {
    delete process.env.API_URL;
    delete process.env.API_INTERNAL_URL;
    delete process.env.NEXT_PUBLIC_API_URL;
    assert.throws(() => getApiBaseUrl(), ApiConfigurationError);
  });
});

describe('ApiClient', () => {
  it('supports GET, POST, PATCH, and DELETE with Bearer token', async () => {
    process.env.NEXT_PUBLIC_API_URL = 'http://127.0.0.1:8000';
    const recorded: Array<{ method: string; url: string; auth: string | null }> = [];

    globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      const headers = new Headers(init?.headers);
      recorded.push({
        method: init?.method ?? 'GET',
        url: String(input),
        auth: headers.get('Authorization'),
      });
      if (init?.method === 'DELETE') {
        return new Response(null, { status: 204 });
      }
      return new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      });
    }) as typeof fetch;

    const client = new ApiClient();
    await client.get('/api/v1/auth/me', { token: 'tok_1' });
    await client.post('/api/v1/auth/login', { email: 'a@b.com', password: 'x' });
    await client.patch('/api/v1/test/1', { status: 'open' }, { token: 'tok_2' });
    await client.delete('/api/v1/test/1', { token: 'tok_3' });

    assert.deepEqual(recorded, [
      { method: 'GET', url: 'http://127.0.0.1:8000/api/v1/auth/me', auth: 'Bearer tok_1' },
      { method: 'POST', url: 'http://127.0.0.1:8000/api/v1/auth/login', auth: null },
      { method: 'PATCH', url: 'http://127.0.0.1:8000/api/v1/test/1', auth: 'Bearer tok_2' },
      { method: 'DELETE', url: 'http://127.0.0.1:8000/api/v1/test/1', auth: 'Bearer tok_3' },
    ]);
  });

  it('normalizes backend JSON error responses into ApiError', async () => {
    process.env.NEXT_PUBLIC_API_URL = 'http://127.0.0.1:8000';
    globalThis.fetch = (async () =>
      new Response(JSON.stringify({ detail: 'Invalid email or password.' }), {
        status: 401,
        headers: { 'content-type': 'application/json' },
      })) as typeof fetch;

    const client = new ApiClient();
    await assert.rejects(
      () => client.post('/api/v1/auth/login', { email: 'a@b.com', password: 'bad' }),
      (err: unknown) =>
        err instanceof ApiError &&
        err.status === 401 &&
        err.detail === 'Invalid email or password.'
    );
  });

  it('throws ApiUnavailableError on network connection failure', async () => {
    process.env.NEXT_PUBLIC_API_URL = 'http://127.0.0.1:8000';
    globalThis.fetch = (async () => {
      throw new TypeError('fetch failed');
    }) as typeof fetch;

    const client = new ApiClient();
    await assert.rejects(
      () => client.get('/api/v1/auth/me'),
      (err: unknown) => err instanceof ApiUnavailableError
    );
  });

  it('throws ApiTimeoutError when request exceeds timeoutMs', async () => {
    process.env.NEXT_PUBLIC_API_URL = 'http://127.0.0.1:8000';
    globalThis.fetch = ((_input: RequestInfo | URL, init?: RequestInit) =>
      new Promise<Response>((_resolve, reject) => {
        init?.signal?.addEventListener('abort', () => {
          const abortErr = new Error('Aborted');
          abortErr.name = 'AbortError';
          reject(abortErr);
        });
      })) as typeof fetch;

    const client = new ApiClient({ timeoutMs: 25 });
    await assert.rejects(
      () => client.get('/api/v1/auth/me'),
      (err: unknown) => err instanceof ApiTimeoutError && err.timeoutMs === 25
    );
  });
});
