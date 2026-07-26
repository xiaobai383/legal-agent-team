<script setup lang="ts">
import { Scale, ShieldCheck } from '@lucide/vue'
import { ref } from 'vue'


defineProps<{
  busy: boolean
  error: string | null
}>()

const emit = defineEmits<{
  submit: [email: string, password: string]
}>()

const email = ref('')
const password = ref('')

function submit() {
  emit('submit', email.value, password.value)
}
</script>

<template>
  <main class="login-shell">
    <section class="login-panel" aria-labelledby="login-title">
      <div class="brand-mark" aria-hidden="true">
        <Scale :size="24" :stroke-width="1.8" />
      </div>
      <p class="product-name">法律智能助手</p>
      <h1 id="login-title">登录安全工作台</h1>

      <form class="login-form" @submit.prevent="submit">
        <label for="email">邮箱</label>
        <input
          id="email"
          v-model="email"
          name="email"
          type="email"
          autocomplete="username"
          required
          maxlength="320"
        />

        <label for="password">密码</label>
        <input
          id="password"
          v-model="password"
          name="password"
          type="password"
          autocomplete="current-password"
          required
          maxlength="1024"
        />

        <p v-if="error" class="form-error" role="alert">{{ error }}</p>

        <button class="primary-button" type="submit" :disabled="busy">
          {{ busy ? '正在登录...' : '登录' }}
        </button>
      </form>

      <div class="security-note">
        <ShieldCheck :size="16" aria-hidden="true" />
        <span>受保护的会话</span>
      </div>
    </section>
  </main>
</template>
