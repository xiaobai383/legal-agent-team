import { existsSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

const modulePath = fileURLToPath(new URL('./sse.ts', import.meta.url))

describe('parseSSEFrames', () => {
  it('parses JSON data frames and ignores comments', async () => {
    expect(existsSync(modulePath), 'src/api/sse.ts must exist').toBe(true)
    const { parseSSEFrames } = await import('./sse')

    const events = parseSSEFrames(
      ': keep-alive\n\ndata: {"type":"token","text":"法"}\n\ndata: {"type":"done"}\n\n',
    )

    expect(events).toEqual([
      { type: 'token', text: '法' },
      { type: 'done' },
    ])
  })
})

describe('streamSSE', () => {
  it('buffers split response chunks before emitting an event', async () => {
    const module = await import('./sse')
    expect(typeof module.streamSSE, 'streamSSE must be exported').toBe('function')

    const encoder = new TextEncoder()
    const response = new Response(
      new ReadableStream({
        start(controller) {
          controller.enqueue(encoder.encode('data: {"type":"token",'))
          controller.enqueue(encoder.encode('"text":"法"}\n\n'))
          controller.close()
        },
      }),
    )
    const events: Record<string, unknown>[] = []

    await module.streamSSE(
      '/api/v1/runs/demo/events',
      {},
      (event) => events.push(event),
      async () => response,
    )

    expect(events).toEqual([{ type: 'token', text: '法' }])
  })

  it('rejects an unsuccessful stream response', async () => {
    const { streamSSE } = await import('./sse')

    await expect(
      streamSSE(
        '/api/v1/runs/demo/events',
        {},
        () => undefined,
        async () => new Response('{"detail":"unavailable"}', { status: 503 }),
      ),
    ).rejects.toThrow('503')
  })
})
