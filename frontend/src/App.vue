<script setup lang="ts">
import { computed, onMounted } from 'vue'

import { useSystemStore } from './stores/system'

const system = useSystemStore()

const statusLabel = computed(() => {
  if (system.status === 'ready') return `API v${system.version} 已连接`
  if (system.status === 'error') return 'API 暂不可用'
  return '正在检查 API…'
})

onMounted(() => system.loadHealth())
</script>

<template>
  <main class="shell">
    <section class="hero" aria-labelledby="page-title">
      <p class="eyebrow">LEGAL ASSISTANT · MILESTONE 1</p>
      <h1 id="page-title">法律智能助手</h1>
      <p class="summary">
        FastAPI 与 Vue 基线已经隔离于旧版 Streamlit/Agno 应用，后续能力将按里程碑逐块启用。
      </p>

      <div class="status" :class="`status--${system.status}`" role="status">
        <span class="status__dot" aria-hidden="true"></span>
        {{ statusLabel }}
      </div>
    </section>

    <section class="boundaries" aria-label="当前里程碑边界">
      <article>
        <span>01</span>
        <h2>独立后端</h2>
        <p>版本化 API、统一配置和自动 OpenAPI 文档。</p>
      </article>
      <article>
        <span>02</span>
        <h2>Vue 应用壳</h2>
        <p>Pinia 状态管理和可复用 SSE 客户端。</p>
      </article>
      <article>
        <span>03</span>
        <h2>渐进式迁移</h2>
        <p>旧法律 Agent 保持只读，不接入新的生产入口。</p>
      </article>
    </section>
  </main>
</template>
