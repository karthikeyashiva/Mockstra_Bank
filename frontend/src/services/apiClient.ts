import type { ApiErrorPayload, ApiResponse } from '@/types';

export class ApiRequestError extends Error {
  readonly code: string;
  readonly status: number;
  readonly fieldErrors?: Record<string, string>;
  readonly details?: Record<string, unknown>;

  constructor(payload: ApiErrorPayload, status: number) {
    super(payload.message);
    this.name = 'ApiRequestError';
    this.code = payload.code;
    this.status = status;
    this.fieldErrors = payload.fieldErrors;
    this.details = payload.details;
  }
}

let inMemoryCsrfToken: string | null = null;
let onUnauthorizedHandler: (() => void) | null = null;

export function setCsrfToken(token: string | null): void {
  inMemoryCsrfToken = token;
}

export function getCsrfToken(): string | null {
  return inMemoryCsrfToken;
}

export function setUnauthorizedHandler(handler: (() => void) | null): void {
  onUnauthorizedHandler = handler;
}

const API_BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/+$/, '') ?? '';

export function resolveApiUrl(path: string): string {
  if (/^https?:\/\//i.test(path)) return path;
  return `${API_BASE}${path.startsWith('/') ? path : `/${path}`}`;
}

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  body?: unknown;
  formData?: FormData;
  headers?: Record<string, string>;
  idempotencyKey?: string;
  skipUnauthorizedRedirect?: boolean;
  signal?: AbortSignal;
  timeoutMs?: number;
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<{
  data: T;
  message?: string;
}> {
  const method = options.method ?? 'GET';
  const headers: Record<string, string> = { ...(options.headers ?? {}) };

  if (options.formData) {
    // Let the browser set multipart Content-Type + boundary automatically.
  } else if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json';
  }

  if (method !== 'GET' && inMemoryCsrfToken && !headers['X-CSRF-Token']) {
    headers['X-CSRF-Token'] = inMemoryCsrfToken;
  }
  if (options.idempotencyKey) {
    headers['Idempotency-Key'] = options.idempotencyKey;
  }

  const controller = new AbortController();
  const externalSignal = options.signal;
  const onExternalAbort = () => controller.abort();
  if (externalSignal) {
    if (externalSignal.aborted) controller.abort();
    else externalSignal.addEventListener('abort', onExternalAbort, { once: true });
  }
  const timeoutMs = options.timeoutMs ?? 35_000;
  let timedOut = false;
  const timerId = window.setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);

  let response: Response;
  try {
    response = await fetch(resolveApiUrl(path), {
      method,
      credentials: 'include',
      headers,
      body: options.formData
        ? options.formData
        : options.body !== undefined
          ? JSON.stringify(options.body)
          : undefined,
      signal: controller.signal,
    });
  } catch (err) {
    window.clearTimeout(timerId);
    externalSignal?.removeEventListener('abort', onExternalAbort);
    if (timedOut) {
      throw new ApiRequestError(
        {
          code: 'REQUEST_TIMEOUT',
          message: 'The Mockstra Bank server took too long to respond. Please retry.',
        },
        504
      );
    }
    throw new ApiRequestError(
      {
        code: 'NETWORK_ERROR',
        message: 'Unable to reach the Mockstra Bank server. Ensure the Flask API is running.',
      },
      0
    );
  }
  window.clearTimeout(timerId);
  externalSignal?.removeEventListener('abort', onExternalAbort);

  let parsed: ApiResponse<T> | null = null;
  try {
    parsed = (await response.json()) as ApiResponse<T>;
  } catch {
    parsed = null;
  }

  if (!response.ok || !parsed || !parsed.success) {
    if (response.status === 401 && !options.skipUnauthorizedRedirect) {
      onUnauthorizedHandler?.();
    }
    const errPayload: ApiErrorPayload =
      parsed && !parsed.success && parsed.error
        ? parsed.error
        : {
            code: `HTTP_${response.status}`,
            message: response.statusText || 'Unexpected server error.',
          };
    throw new ApiRequestError(errPayload, response.status);
  }

  return { data: parsed.data, message: parsed.message };
}

export async function apiDownloadBlob(path: string, fallbackFilename: string): Promise<void> {
  const response = await fetch(resolveApiUrl(path), {
    method: 'GET',
    credentials: 'include',
  });
  if (!response.ok) {
    let err: ApiErrorPayload = {
      code: `HTTP_${response.status}`,
      message: 'Failed to download document.',
    };
    try {
      const json = (await response.json()) as ApiResponse<unknown>;
      if (!json.success && json.error) err = json.error;
    } catch {
      // Binary error fallback
    }
    throw new ApiRequestError(err, response.status);
  }

  const blob = await response.blob();
  const disp = response.headers.get('Content-Disposition') ?? '';
  const match = /filename="([^"]+)"/i.exec(disp);
  const filename = match?.[1] ?? fallbackFilename;
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => {
    if (typeof URL.revokeObjectURL === 'function') {
      URL.revokeObjectURL(url);
    }
  }, 1000);
}
