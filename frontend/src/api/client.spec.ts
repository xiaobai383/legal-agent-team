import { describe, expect, it } from 'vitest'

import { apiRequest, readCookie } from './client'


describe('apiRequest', () => {
  it('includes cookies and binds mutating requests to the CSRF cookie', async () => {
    const requests: Array<{ input: string; init?: RequestInit }> = []
    const fetcher: typeof fetch = async (input, init) => {
      requests.push({ input: String(input), init })
      return new Response(JSON.stringify({ id: 'session-1' }), {
        headers: { 'content-type': 'application/json' },
      })
    }

    await apiRequest(
      '/api/v1/sessions',
      { method: 'POST', body: JSON.stringify({ title: 'Matter' }) },
      fetcher,
      'legal_csrf=csrf-value; other=x',
    )

    expect(requests[0].init?.credentials).toBe('include')
    expect(new Headers(requests[0].init?.headers).has('Authorization')).toBe(false)
    expect(new Headers(requests[0].init?.headers).get('X-CSRF-Token')).toBe('csrf-value')
    expect(new Headers(requests[0].init?.headers).get('Content-Type')).toBe(
      'application/json',
    )
  })

  it('does not start a second refresh cycle when the retried request is unauthorized', async () => {
    const requested: string[] = []
    const fetcher: typeof fetch = async (input) => {
      requested.push(String(input))
      if (requested.length === 2) return new Response('{"user":{}}')
      return new Response('{"detail":"expired"}', { status: 401 })
    }

    await expect(
      apiRequest('/api/v1/sessions', {}, fetcher, 'legal_csrf=csrf-value'),
    ).rejects.toMatchObject({ status: 401 })
    expect(requested).toEqual([
      '/api/v1/sessions',
      '/api/v1/auth/refresh',
      '/api/v1/sessions',
    ])
  })

  it('refreshes once after an expired access cookie and retries the request', async () => {
    const requested: string[] = []
    const fetcher: typeof fetch = async (input) => {
      requested.push(String(input))
      if (requested.length === 1) return new Response('{}', { status: 401 })
      if (requested.length === 2) return new Response('{"user":{}}')
      return new Response('{"id":"user-1"}')
    }

    const result = await apiRequest<{ id: string }>(
      '/api/v1/auth/me',
      {},
      fetcher,
      'legal_csrf=csrf-value',
    )

    expect(result.id).toBe('user-1')
    expect(requested).toEqual([
      '/api/v1/auth/me',
      '/api/v1/auth/refresh',
      '/api/v1/auth/me',
    ])
  })

  it('reads exact cookie names without matching prefixes', () => {
    expect(readCookie('legal_csrf', 'other_legal_csrf=bad; legal_csrf=good')).toBe('good')
  })
})
