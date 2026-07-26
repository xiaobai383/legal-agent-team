export type Fetcher = typeof fetch

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
  ) {
    super(message)
  }
}

export function readCookie(name: string, source?: string): string | null {
  const cookieSource = source ?? (typeof document === 'undefined' ? '' : document.cookie)
  const prefix = `${encodeURIComponent(name)}=`
  for (const part of cookieSource.split(';')) {
    const candidate = part.trim()
    if (candidate.startsWith(prefix)) {
      return decodeURIComponent(candidate.slice(prefix.length))
    }
  }
  return null
}

function isMutating(method: string): boolean {
  return !['GET', 'HEAD', 'OPTIONS'].includes(method.toUpperCase())
}

async function send(
  path: string,
  init: RequestInit,
  fetcher: Fetcher,
  cookieSource?: string,
): Promise<Response> {
  const method = init.method ?? 'GET'
  const headers = new Headers(init.headers)
  if (init.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }
  if (isMutating(method)) {
    const csrf = readCookie('legal_csrf', cookieSource)
    if (csrf) headers.set('X-CSRF-Token', csrf)
  }
  return fetcher(path, { ...init, method, headers, credentials: 'include' })
}

async function errorFrom(response: Response): Promise<ApiError> {
  let detail = `Request failed with status ${response.status}`
  try {
    const payload = (await response.json()) as { detail?: string }
    if (payload.detail) detail = payload.detail
  } catch {
    // Keep the status-based message for non-JSON errors.
  }
  return new ApiError(response.status, detail)
}

export async function apiRequest<T = void>(
  path: string,
  init: RequestInit = {},
  fetcher: Fetcher = fetch,
  cookieSource?: string,
  allowRefresh = true,
): Promise<T> {
  let response = await send(path, init, fetcher, cookieSource)
  const isAuthEntry = path.endsWith('/login') || path.endsWith('/refresh')
  if (response.status === 401 && allowRefresh && !isAuthEntry) {
    const refreshResponse = await send(
      '/api/v1/auth/refresh',
      { method: 'POST' },
      fetcher,
      cookieSource,
    )
    if (!refreshResponse.ok) throw await errorFrom(refreshResponse)
    response = await send(path, init, fetcher, cookieSource)
  }
  if (!response.ok) throw await errorFrom(response)
  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}
