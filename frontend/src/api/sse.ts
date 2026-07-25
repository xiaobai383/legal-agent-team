export type SSEEvent = Record<string, unknown>
export type FetchLike = (
  input: RequestInfo | URL,
  init?: RequestInit,
) => Promise<Response>

export function parseSSEFrames(payload: string): SSEEvent[] {
  return payload
    .replace(/\r\n/g, '\n')
    .split('\n\n')
    .map((frame) =>
      frame
        .split('\n')
        .filter((line) => line.startsWith('data:'))
        .map((line) => line.slice(5).trimStart())
        .join('\n'),
    )
    .filter(Boolean)
    .map((data) => JSON.parse(data) as SSEEvent)
}

export async function streamSSE(
  input: RequestInfo | URL,
  init: RequestInit,
  onEvent: (event: SSEEvent) => void,
  fetcher: FetchLike = fetch,
): Promise<void> {
  const response = await fetcher(input, init)
  if (!response.ok) {
    throw new Error(`SSE request failed with HTTP ${response.status}`)
  }
  if (!response.body) return

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  while (true) {
    const { done, value } = await reader.read()
    buffer += decoder.decode(value, { stream: !done })

    const frames = buffer.replace(/\r\n/g, '\n').split('\n\n')
    buffer = frames.pop() ?? ''
    frames.flatMap(parseSSEFrames).forEach(onEvent)

    if (done) break
  }

  if (buffer.trim()) {
    parseSSEFrames(`${buffer}\n\n`).forEach(onEvent)
  }
}
