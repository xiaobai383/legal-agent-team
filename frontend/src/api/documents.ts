import { ApiError, apiRequest, readCookie, type Fetcher } from './client'

export type DocumentStatus =
  | 'uploaded'
  | 'parsing'
  | 'detecting'
  | 'awaiting_confirmation'
  | 'confirmed'
  | 'failed'

export interface DocumentSummary {
  id: string
  filename: string
  content_type: string
  byte_size: number
  status: DocumentStatus
  page_count: number | null
  redaction_count: number | null
  failure_reason: string | null
  created_at: string
  updated_at: string
  confirmed_at: string | null
}

export interface DocumentPage {
  page_index: number
  redacted_text: string
}

export interface DocumentPlaceholder {
  token: string
  category: string
  occurrence_count: number
}

export interface DocumentRedaction {
  page_index: number
  category: string
  token: string
  start_offset: number
  end_offset: number
}

export interface DocumentDetail extends DocumentSummary {
  pages: DocumentPage[]
  placeholders: DocumentPlaceholder[]
  redactions: DocumentRedaction[]
}

export interface OriginalPage {
  page_index: number
  text: string
}

export interface OriginalPreview {
  id: string
  pages: OriginalPage[]
}

async function extractError(response: Response): Promise<ApiError> {
  let detail = `Request failed with status ${response.status}`
  try {
    const payload = (await response.json()) as { detail?: string }
    if (payload.detail) detail = payload.detail
  } catch {
    // keep the status-based message for non-JSON errors
  }
  return new ApiError(response.status, detail)
}

/** Send a multipart upload without setting Content-Type so the browser
 *  fills in the boundary automatically. */
async function sendUpload(
  file: File,
  fetcher: Fetcher,
  cookieSource?: string,
): Promise<Response> {
  const formData = new FormData()
  formData.append('file', file)
  const headers = new Headers()
  const csrf = readCookie('legal_csrf', cookieSource)
  if (csrf) headers.set('X-CSRF-Token', csrf)
  return fetcher('/api/v1/documents', {
    method: 'POST',
    body: formData,
    headers,
    credentials: 'include',
  })
}

/** Upload a document file.  Handles one token-refresh cycle just like
 *  apiRequest, but cannot use apiRequest because FormData requires the
 *  browser to own the Content-Type (including the multipart boundary). */
export async function uploadDocument(
  file: File,
  fetcher: Fetcher = fetch,
  cookieSource?: string,
): Promise<DocumentSummary> {
  let response = await sendUpload(file, fetcher, cookieSource)
  if (response.status === 401) {
    const refresh = await fetcher('/api/v1/auth/refresh', {
      method: 'POST',
      credentials: 'include',
    })
    if (!refresh.ok) throw await extractError(refresh)
    response = await sendUpload(file, fetcher, cookieSource)
  }
  if (!response.ok) throw await extractError(response)
  return response.json() as Promise<DocumentSummary>
}

export async function listDocuments(fetcher: Fetcher = fetch) {
  const response = await apiRequest<{ items: DocumentSummary[] }>(
    '/api/v1/documents',
    {},
    fetcher,
  )
  return response.items
}

export function getDocument(id: string, fetcher: Fetcher = fetch) {
  return apiRequest<DocumentDetail>(`/api/v1/documents/${id}`, {}, fetcher)
}

export function previewOriginal(id: string, fetcher: Fetcher = fetch) {
  return apiRequest<OriginalPreview>(`/api/v1/documents/${id}/original`, {}, fetcher)
}

export function confirmDocument(id: string, fetcher: Fetcher = fetch) {
  return apiRequest<DocumentSummary>(
    `/api/v1/documents/${id}/confirm`,
    { method: 'POST' },
    fetcher,
  )
}

export function deleteDocument(id: string, fetcher: Fetcher = fetch) {
  return apiRequest<void>(`/api/v1/documents/${id}`, { method: 'DELETE' }, fetcher)
}
