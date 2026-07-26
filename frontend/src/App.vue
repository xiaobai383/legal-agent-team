<script setup lang="ts">
import { Scale } from '@lucide/vue'
import { onMounted, ref } from 'vue'

import LoginView from './components/LoginView.vue'
import WorkspaceView from './components/WorkspaceView.vue'
import { useAuthStore } from './stores/auth'
import { useSessionsStore } from './stores/sessions'


const auth = useAuthStore()
const sessions = useSessionsStore()
const loggingIn = ref(false)

onMounted(() => auth.initialize())

async function login(email: string, password: string) {
  loggingIn.value = true
  try {
    await auth.login(email, password)
  } catch {
    // The login view renders the store's safe error message.
  } finally {
    loggingIn.value = false
  }
}

async function logout() {
  await auth.logout()
  sessions.reset()
}
</script>

<template>
  <div v-if="auth.status === 'initializing'" class="boot-screen" role="status">
    <Scale :size="26" :stroke-width="1.6" aria-hidden="true" />
    <span>正在验证会话...</span>
  </div>

  <LoginView
    v-else-if="auth.status !== 'authenticated' || !auth.user"
    :busy="loggingIn"
    :error="auth.error"
    @submit="login"
  />

  <WorkspaceView v-else :user="auth.user" @logout="logout" />
</template>
