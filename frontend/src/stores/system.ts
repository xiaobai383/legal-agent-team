import { defineStore } from 'pinia'
import { ref } from 'vue'

import { fetchHealth, type FetchLike } from '../api/system'


export const useSystemStore = defineStore('system', () => {
  const status = ref<'idle' | 'loading' | 'ready' | 'error'>('idle')
  const version = ref('')

  async function loadHealth(fetcher?: FetchLike) {
    status.value = 'loading'
    try {
      const health = await fetchHealth(fetcher)
      version.value = health.version
      status.value = 'ready'
    } catch {
      status.value = 'error'
    }
  }

  return { status, version, loadHealth }
})
