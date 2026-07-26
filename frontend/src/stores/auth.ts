import { defineStore } from 'pinia'

import { ApiError, type Fetcher } from '../api/client'
import { getCurrentUser, login as loginRequest, logout as logoutRequest, type User } from '../api/auth'


type AuthStatus = 'initializing' | 'authenticated' | 'anonymous' | 'error'

export const useAuthStore = defineStore('auth', {
  state: () => ({
    status: 'initializing' as AuthStatus,
    user: null as User | null,
    error: null as string | null,
  }),
  actions: {
    async initialize(fetcher: Fetcher = fetch) {
      this.status = 'initializing'
      this.error = null
      try {
        this.user = await getCurrentUser(fetcher)
        this.status = 'authenticated'
      } catch (error) {
        this.user = null
        if (error instanceof ApiError && [401, 403].includes(error.status)) {
          this.status = 'anonymous'
        } else {
          this.status = 'error'
          this.error = error instanceof Error ? error.message : '服务暂不可用'
        }
      }
    },
    async login(email: string, password: string, fetcher: Fetcher = fetch) {
      this.error = null
      try {
        this.user = await loginRequest(email, password, fetcher)
        this.status = 'authenticated'
      } catch (error) {
        this.status = 'anonymous'
        this.error = error instanceof Error ? error.message : '登录失败'
        throw error
      }
    },
    async logout(fetcher: Fetcher = fetch) {
      try {
        await logoutRequest(fetcher)
      } finally {
        this.user = null
        this.status = 'anonymous'
        this.error = null
      }
    },
  },
})
