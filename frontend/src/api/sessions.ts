import { apiRequest, type Fetcher } from './client'


export interface ConversationSession {
  id: string
  title: string | null
  created_at: string
  updated_at: string
}

export interface RedactedMessage {
  id: string
  role: 'system' | 'user' | 'assistant' | 'tool'
  sequence: number
  redacted_content: string
  created_at: string
}

export async function listSessions(fetcher: Fetcher = fetch) {
  const response = await apiRequest<{ items: ConversationSession[] }>(
    '/api/v1/sessions',
    {},
    fetcher,
  )
  return response.items
}

export function createSession(title: string, fetcher: Fetcher = fetch) {
  return apiRequest<ConversationSession>(
    '/api/v1/sessions',
    { method: 'POST', body: JSON.stringify({ title }) },
    fetcher,
  )
}

export function renameSession(id: string, title: string, fetcher: Fetcher = fetch) {
  return apiRequest<ConversationSession>(
    `/api/v1/sessions/${id}`,
    { method: 'PATCH', body: JSON.stringify({ title }) },
    fetcher,
  )
}

export function deleteSession(id: string, fetcher: Fetcher = fetch) {
  return apiRequest<void>(
    `/api/v1/sessions/${id}`,
    { method: 'DELETE' },
    fetcher,
  )
}

export async function listMessages(id: string, fetcher: Fetcher = fetch) {
  const response = await apiRequest<{ items: RedactedMessage[] }>(
    `/api/v1/sessions/${id}/messages`,
    {},
    fetcher,
  )
  return response.items
}
