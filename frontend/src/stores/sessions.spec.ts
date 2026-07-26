import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it } from 'vitest'

import { useSessionsStore } from './sessions'


beforeEach(() => setActivePinia(createPinia()))

describe('sessions store', () => {
  it('loads sessions and the selected redacted message list', async () => {
    const requested: string[] = []
    const fetcher: typeof fetch = async (input) => {
      requested.push(String(input))
      if (String(input).endsWith('/messages')) {
        return new Response(
          JSON.stringify({
            items: [
              {
                id: 'message-1',
                role: 'user',
                sequence: 1,
                redacted_content: '甲方为【姓名_1】',
                created_at: '2026-07-26T00:00:00Z',
              },
            ],
          }),
        )
      }
      return new Response(
        JSON.stringify({
          items: [
            {
              id: 'session-1',
              title: '合同审查',
              created_at: '2026-07-26T00:00:00Z',
              updated_at: '2026-07-26T00:00:00Z',
            },
          ],
        }),
      )
    }
    const store = useSessionsStore()

    await store.load(fetcher)
    await store.select('session-1', fetcher)

    expect(store.items).toHaveLength(1)
    expect(store.messages[0].redacted_content).toContain('【姓名_1】')
    expect(requested).toEqual([
      '/api/v1/sessions',
      '/api/v1/sessions/session-1/messages',
    ])
  })

  it('creates, renames, and removes sessions from local state', async () => {
    const responses = [
      {
        id: 'session-1',
        title: 'New conversation',
        created_at: '2026-07-26T00:00:00Z',
        updated_at: '2026-07-26T00:00:00Z',
      },
      {
        id: 'session-1',
        title: '案件一',
        created_at: '2026-07-26T00:00:00Z',
        updated_at: '2026-07-26T00:01:00Z',
      },
    ]
    let index = 0
    const fetcher: typeof fetch = async (_input, init) => {
      if (init?.method === 'DELETE') return new Response(null, { status: 204 })
      return new Response(JSON.stringify(responses[index++]))
    }
    const store = useSessionsStore()

    const created = await store.create('New conversation', fetcher)
    await store.rename(created.id, '案件一', fetcher)
    expect(store.items[0].title).toBe('案件一')
    await store.remove(created.id, fetcher)
    expect(store.items).toEqual([])
    expect(store.selectedSessionId).toBeNull()
  })

  it('clears stale selected data before loading a new account session list', async () => {
    const store = useSessionsStore()
    store.selectedSessionId = 'old-session'
    store.messages = [
      {
        id: 'old-message',
        role: 'user',
        sequence: 1,
        redacted_content: 'old redacted content',
        created_at: '2026-07-26T00:00:00Z',
      },
    ]

    await store.load(async () => new Response('{"items":[]}'))

    expect(store.selectedSessionId).toBeNull()
    expect(store.messages).toEqual([])
  })

  it('exposes a safe error when a session mutation fails', async () => {
    const store = useSessionsStore()

    await expect(
      store.create(
        'Matter',
        async () => new Response('{"detail":"CSRF validation failed"}', { status: 403 }),
      ),
    ).rejects.toMatchObject({ status: 403 })

    expect(store.status).toBe('error')
    expect(store.error).toBe('CSRF validation failed')
  })
})
