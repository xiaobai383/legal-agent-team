import { existsSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { createPinia, setActivePinia } from 'pinia'
import { describe, expect, it } from 'vitest'

const modulePath = fileURLToPath(new URL('./system.ts', import.meta.url))

describe('system store', () => {
  it('loads backend health for the application shell', async () => {
    expect(existsSync(modulePath), 'src/stores/system.ts must exist').toBe(true)
    const { useSystemStore } = await import('./system')
    setActivePinia(createPinia())
    const store = useSystemStore()

    await store.loadHealth(async () =>
      new Response(
        JSON.stringify({
          status: 'ok',
          service: 'legal-assistant-api',
          version: '0.1.0',
          dependencies: { api: 'ok' },
        }),
      ),
    )

    expect(store.status).toBe('ready')
    expect(store.version).toBe('0.1.0')
  })

  it('marks the shell unavailable when the backend cannot be reached', async () => {
    const { useSystemStore } = await import('./system')
    setActivePinia(createPinia())
    const store = useSystemStore()

    await expect(
      store.loadHealth(async () => {
        throw new Error('offline')
      }),
    ).resolves.toBeUndefined()

    expect(store.status).toBe('error')
  })
})
