import { defineStore } from 'pinia'

import type { Fetcher } from '../api/client'
import {
  createSession,
  deleteSession,
  listMessages,
  listSessions,
  renameSession,
  type ConversationSession,
  type RedactedMessage,
} from '../api/sessions'


type LoadStatus = 'idle' | 'loading' | 'ready' | 'error'

function errorMessage(error: unknown, fallback: string): string {
  return error instanceof Error ? error.message : fallback
}

export const useSessionsStore = defineStore('sessions', {
  state: () => ({
    items: [] as ConversationSession[],
    selectedSessionId: null as string | null,
    messages: [] as RedactedMessage[],
    status: 'idle' as LoadStatus,
    error: null as string | null,
  }),
  getters: {
    selectedSession(state): ConversationSession | null {
      return state.items.find((item) => item.id === state.selectedSessionId) ?? null
    },
  },
  actions: {
    async load(fetcher: Fetcher = fetch) {
      this.status = 'loading'
      this.error = null
      this.items = []
      this.selectedSessionId = null
      this.messages = []
      try {
        this.items = await listSessions(fetcher)
        this.status = 'ready'
      } catch (error) {
        this.status = 'error'
        this.error = errorMessage(error, '会话加载失败')
        throw error
      }
    },
    async select(id: string, fetcher: Fetcher = fetch) {
      this.selectedSessionId = id
      this.status = 'loading'
      this.error = null
      this.messages = []
      try {
        this.messages = await listMessages(id, fetcher)
        this.status = 'ready'
      } catch (error) {
        this.status = 'error'
        this.error = errorMessage(error, '消息加载失败')
        throw error
      }
    },
    async create(title: string, fetcher: Fetcher = fetch) {
      this.error = null
      try {
        const created = await createSession(title, fetcher)
        this.items.unshift(created)
        this.selectedSessionId = created.id
        this.messages = []
        this.status = 'ready'
        return created
      } catch (error) {
        this.status = 'error'
        this.error = errorMessage(error, '会话创建失败')
        throw error
      }
    },
    async rename(id: string, title: string, fetcher: Fetcher = fetch) {
      this.error = null
      try {
        const updated = await renameSession(id, title, fetcher)
        const index = this.items.findIndex((item) => item.id === id)
        if (index >= 0) this.items[index] = updated
        this.status = 'ready'
        return updated
      } catch (error) {
        this.status = 'error'
        this.error = errorMessage(error, '会话重命名失败')
        throw error
      }
    },
    async remove(id: string, fetcher: Fetcher = fetch) {
      this.error = null
      try {
        await deleteSession(id, fetcher)
        this.items = this.items.filter((item) => item.id !== id)
        if (this.selectedSessionId === id) {
          this.selectedSessionId = null
          this.messages = []
        }
        this.status = 'ready'
      } catch (error) {
        this.status = 'error'
        this.error = errorMessage(error, '会话删除失败')
        throw error
      }
    },
    reset() {
      this.items = []
      this.selectedSessionId = null
      this.messages = []
      this.status = 'idle'
      this.error = null
    },
  },
})
