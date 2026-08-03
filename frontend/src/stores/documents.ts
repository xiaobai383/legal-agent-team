import { defineStore } from 'pinia'

import type { Fetcher } from '../api/client'
import {
  confirmDocument,
  deleteDocument,
  getDocument,
  listDocuments,
  uploadDocument,
  type DocumentDetail,
  type DocumentSummary,
} from '../api/documents'


type LoadStatus = 'idle' | 'loading' | 'ready' | 'error'
type UploadStatus = 'idle' | 'uploading' | 'error'

function errorMessage(error: unknown, fallback: string): string {
  return error instanceof Error ? error.message : fallback
}

export const useDocumentsStore = defineStore('documents', {
  state: () => ({
    items: [] as DocumentSummary[],
    selectedDocumentId: null as string | null,
    detail: null as DocumentDetail | null,
    listStatus: 'idle' as LoadStatus,
    uploadStatus: 'idle' as UploadStatus,
    error: null as string | null,
  }),
  getters: {
    selectedDocument(state): DocumentSummary | null {
      return state.items.find((item) => item.id === state.selectedDocumentId) ?? null
    },
  },
  actions: {
    async load(fetcher: Fetcher = fetch) {
      this.listStatus = 'loading'
      this.error = null
      try {
        this.items = await listDocuments(fetcher)
        this.listStatus = 'ready'
      } catch (error) {
        this.listStatus = 'error'
        this.error = errorMessage(error, '文件列表加载失败')
        throw error
      }
    },

    async upload(file: File, fetcher: Fetcher = fetch) {
      this.uploadStatus = 'uploading'
      this.error = null
      try {
        const created = await uploadDocument(file, fetcher)
        this.items.unshift(created)
        this.uploadStatus = 'idle'
        return created
      } catch (error) {
        this.uploadStatus = 'error'
        this.error = errorMessage(error, '文件上传失败')
        throw error
      }
    },

    async select(id: string, fetcher: Fetcher = fetch) {
      this.selectedDocumentId = id
      this.detail = null
      this.error = null
      try {
        this.detail = await getDocument(id, fetcher)
      } catch (error) {
        this.error = errorMessage(error, '文件详情加载失败')
        throw error
      }
    },

    async confirm(id: string, fetcher: Fetcher = fetch) {
      this.error = null
      try {
        const updated = await confirmDocument(id, fetcher)
        this._patchItem(updated)
        if (this.detail?.id === id) {
          this.detail = { ...this.detail, ...updated }
        }
        return updated
      } catch (error) {
        this.error = errorMessage(error, '文件确认失败')
        throw error
      }
    },

    async remove(id: string, fetcher: Fetcher = fetch) {
      this.error = null
      try {
        await deleteDocument(id, fetcher)
        this.items = this.items.filter((item) => item.id !== id)
        if (this.selectedDocumentId === id) {
          this.selectedDocumentId = null
          this.detail = null
        }
      } catch (error) {
        this.error = errorMessage(error, '文件删除失败')
        throw error
      }
    },

    _patchItem(updated: DocumentSummary) {
      const index = this.items.findIndex((item) => item.id === updated.id)
      if (index >= 0) this.items[index] = updated
    },

    reset() {
      this.items = []
      this.selectedDocumentId = null
      this.detail = null
      this.listStatus = 'idle'
      this.uploadStatus = 'idle'
      this.error = null
    },
  },
})
