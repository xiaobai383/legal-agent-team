import { apiRequest, type Fetcher } from './client'


export interface User {
  id: string
  email: string
  display_name: string | null
}

interface AuthResponse {
  user: User
}

export async function login(
  email: string,
  password: string,
  fetcher: Fetcher = fetch,
): Promise<User> {
  const response = await apiRequest<AuthResponse>(
    '/api/v1/auth/login',
    { method: 'POST', body: JSON.stringify({ email, password }) },
    fetcher,
    undefined,
    false,
  )
  return response.user
}

export function getCurrentUser(fetcher: Fetcher = fetch): Promise<User> {
  return apiRequest<User>('/api/v1/auth/me', {}, fetcher)
}

export function logout(fetcher: Fetcher = fetch): Promise<void> {
  return apiRequest<void>('/api/v1/auth/logout', { method: 'POST' }, fetcher)
}
