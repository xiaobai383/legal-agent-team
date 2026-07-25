import { existsSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

const modulePath = fileURLToPath(new URL('./system.ts', import.meta.url))

describe('fetchHealth', () => {
  it('loads the versioned API health endpoint', async () => {
    expect(existsSync(modulePath), 'src/api/system.ts must exist').toBe(true)
    const module = await import('./system')
    expect(typeof module.fetchHealth, 'fetchHealth must be exported').toBe('function')

    const requested: string[] = []
    const health = await module.fetchHealth(async (input) => {
      requested.push(String(input))
      return new Response(
        JSON.stringify({
          status: 'ok',
          service: 'legal-assistant-api',
          version: '0.1.0',
          dependencies: { api: 'ok' },
        }),
        { headers: { 'content-type': 'application/json' } },
      )
    })

    expect(requested).toEqual(['/api/v1/health'])
    expect(health.status).toBe('ok')
    expect(health.version).toBe('0.1.0')
  })

  it('rejects an unsuccessful health response', async () => {
    const { fetchHealth } = await import('./system')

    await expect(
      fetchHealth(async () => new Response('{"detail":"unavailable"}', { status: 503 })),
    ).rejects.toThrow('503')
  })
})
