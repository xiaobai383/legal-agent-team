<script setup lang="ts">
import { CheckCircle2, FileText, Trash2, Upload } from '@lucide/vue'
import { onMounted, ref } from 'vue'

import { useDocumentsStore } from '../stores/documents'

const documents = useDocumentsStore()
const fileInput = ref<HTMLInputElement | null>(null)
const busyId = ref<string | null>(null)

const STATUS_LABELS: Record<string, string> = {
  uploaded: '已上传',
  parsing: '解析中',
  detecting: '检测中',
  awaiting_confirmation: '待确认',
  confirmed: '已确认',
  failed: '失败',
}

onMounted(async () => {
  try {
    await documents.load()
  } catch {
    // store exposes error state
  }
})

function triggerUpload() {
  fileInput.value?.click()
}

async function handleFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  input.value = ''
  try {
    const created = await documents.upload(file)
    await documents.select(created.id)
  } catch {
    // store exposes error state
  }
}

async function selectDoc(id: string) {
  try {
    await documents.select(id)
  } catch {
    // store exposes error state
  }
}

async function confirmDoc(id: string) {
  busyId.value = id
  try {
    await documents.confirm(id)
  } finally {
    busyId.value = null
  }
}

async function removeDoc(id: string, name: string) {
  if (!window.confirm(`确认删除"${name}"？此操作不可撤销。`)) return
  busyId.value = id
  try {
    await documents.remove(id)
  } finally {
    busyId.value = null
  }
}
</script>

<template>
  <div class="doc-panel">
    <!-- Left column: document list -->
    <nav class="doc-list" aria-label="文件列表">
      <header class="doc-list__header">
        <span class="doc-list__title">法律文件</span>
        <button
          class="icon-button icon-button--small"
          type="button"
          title="上传文件"
          aria-label="上传文件"
          :disabled="documents.uploadStatus === 'uploading'"
          @click="triggerUpload"
        >
          <Upload :size="15" />
        </button>
        <input
          ref="fileInput"
          type="file"
          class="doc-sr-only"
          accept=".pdf,.docx,.txt,.md,.png,.jpg,.jpeg"
          aria-hidden="true"
          @change="handleFile"
        />
      </header>

      <div v-if="documents.error" class="doc-error" role="alert">{{ documents.error }}</div>
      <div v-if="documents.uploadStatus === 'uploading'" class="doc-notice" role="status">
        正在解析中…
      </div>

      <p
        v-if="documents.listStatus !== 'loading' && !documents.items.length"
        class="doc-empty"
      >
        暂无文件，点击右上角上传
      </p>

      <div
        v-for="item in documents.items"
        :key="item.id"
        class="doc-row"
        :class="{ 'doc-row--active': item.id === documents.selectedDocumentId }"
      >
        <button class="doc-row__select" type="button" @click="selectDoc(item.id)">
          <FileText :size="14" aria-hidden="true" />
          <span class="doc-row__name">{{ item.filename }}</span>
          <span class="doc-badge" :class="`doc-badge--${item.status}`">
            {{ STATUS_LABELS[item.status] ?? item.status }}
          </span>
        </button>
        <button
          class="icon-button icon-button--small icon-button--danger"
          type="button"
          title="删除文件"
          aria-label="删除文件"
          :disabled="busyId === item.id"
          @click="removeDoc(item.id, item.filename)"
        >
          <Trash2 :size="13" />
        </button>
      </div>
    </nav>

    <!-- Right column: document detail -->
    <article v-if="documents.detail" class="doc-detail">
      <div class="doc-detail__meta">
        <span>{{ documents.detail.page_count ?? 0 }} 页</span>
        <span>{{ documents.detail.redaction_count ?? 0 }} 处脱敏</span>
        <span v-if="documents.detail.confirmed_at" class="doc-detail__confirmed">
          <CheckCircle2 :size="13" aria-hidden="true" />已确认
        </span>
      </div>

      <div
        v-if="documents.detail.status === 'awaiting_confirmation'"
        class="doc-detail__confirm-box"
      >
        <p class="doc-detail__notice">
          以下内容为脱敏预览。确认后文件将进入存档状态，不可撤销。
        </p>
        <button
          class="primary-button doc-detail__confirm-btn"
          type="button"
          :disabled="busyId === documents.detail.id"
          @click="confirmDoc(documents.detail.id)"
        >
          确认脱敏并存档
        </button>
      </div>

      <section v-if="documents.detail.placeholders.length" class="doc-detail__section">
        <h3 class="doc-detail__heading">脱敏占位符</h3>
        <ul class="doc-placeholder-list">
          <li
            v-for="ph in documents.detail.placeholders"
            :key="ph.token"
            class="doc-placeholder-item"
          >
            <code>{{ ph.token }}</code>
            <span class="doc-placeholder-item__meta">{{ ph.category }} · {{ ph.occurrence_count }}次</span>
          </li>
        </ul>
      </section>

      <section class="doc-detail__section">
        <h3 class="doc-detail__heading">脱敏内容</h3>
        <article
          v-for="page in documents.detail.pages"
          :key="page.page_index"
          class="doc-page"
        >
          <p class="doc-page__label">第 {{ page.page_index + 1 }} 页</p>
          <pre class="doc-page__text">{{ page.redacted_text }}</pre>
        </article>
      </section>
    </article>

    <div
      v-else-if="documents.selectedDocumentId && !documents.detail"
      class="doc-detail doc-detail--loading"
    >
      加载中…
    </div>
  </div>
</template>
