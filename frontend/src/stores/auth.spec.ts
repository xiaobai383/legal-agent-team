import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it } from 'vitest'

import { useAuthStore } from './auth'


beforeEach(() => setActivePinia(createPinia()))

describe('auth store', () => {
  it('logs in without exposing tokens to application state', async () => {
    const store = useAuthStore()
    const fetcher: typeof fetch = async () =>
      new Response(
        JSON.stringify({
          user: {
            id: '00000000-0000-0000-0000-000000000002',
            email: 'admin@example.com',
            display_name: 'Administrator',
          },
        }),
        { headers: { 'content-type': 'application/json' } },
      )

    await store.login('admin@example.com', 'secret-password', fetcher)

    expect(store.status).toBe('authenticated')
    expect(store.user?.email).toBe('admin@example.com')
    expect(Object.keys(store.$state)).not.toContain('accessToken')
    expect(Object.keys(store.$state)).not.toContain('refreshToken')
  })

  it('treats an unavailable current user as an anonymous session', async () => {
    const store = useAuthStore()

    await store.initialize(async () => new Response('{}', { status: 401 }))

    expect(store.status).toBe('anonymous')
    expect(store.user).toBeNull()
  })
})
