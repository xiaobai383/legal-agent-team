export interface HealthResponse {
  status: string
  service: string
  version: string
  dependencies: Record<string, string>
}

export type FetchLike = (
  input: RequestInfo | URL,
  init?: RequestInit,
) => Promise<Response>

export async function fetchHealth(fetcher: FetchLike = fetch): Promise<HealthResponse> {
  const response = await fetcher('/api/v1/health')
  if (!response.ok) {
    throw new Error(`Health request failed with HTTP ${response.status}`)
  }
  return (await response.json()) as HealthResponse
}
