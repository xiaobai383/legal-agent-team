<script setup lang="ts">
import {
  Check,
  FileText,
  FolderOpen,
  LogOut,
  Menu,
  MessageSquareText,
  Pencil,
  Plus,
  Scale,
  Trash2,
  X,
} from '@lucide/vue'
import { computed, onMounted, ref } from 'vue'

import type { User } from '../api/auth'
import { useSessionsStore } from '../stores/sessions'

import DocumentsPanel from './DocumentsPanel.vue'


defineProps<{ user: User }>()

const emit = defineEmits<{ logout: [] }>()
const sessions = useSessionsStore()
const activeTab = ref<'conversation' | 'documents'>('conversation')
const sidebarOpen = ref(false)
const editingId = ref<string | null>(null)
const editingTitle = ref('')
const busyId = ref<string | null>(null)

const currentTitle = computed(() => sessions.selectedSession?.title || '法律智能助手')

onMounted(async () => {
  try {
    await sessions.load()
    if (sessions.items[0]) await sessions.select(sessions.items[0].id)
  } catch {
    // The store exposes a user-safe error state in the workspace.
  }
})

async function createConversation() {
  try {
    const created = await sessions.create('新对话')
    sidebarOpen.value = false
    startRename(created.id, created.title || '新对话')
  } catch {
    // The store exposes a user-safe error state in the workspace.
  }
}

async function selectConversation(id: string) {
  try {
    await sessions.select(id)
    sidebarOpen.value = false
  } catch {
    // The store exposes a user-safe error state in the workspace.
  }
}

function startRename(id: string, title: string) {
  editingId.value = id
  editingTitle.value = title
}

function cancelRename() {
  editingId.value = null
  editingTitle.value = ''
}

async function saveRename(id: string) {
  const title = editingTitle.value.trim()
  if (!title) return
  busyId.value = id
  try {
    await sessions.rename(id, title)
    cancelRename()
  } finally {
    busyId.value = null
  }
}

async function removeConversation(id: string, title: string) {
  if (!window.confirm(`确认删除“${title}”及其全部消息？`)) return
  busyId.value = id
  try {
    await sessions.remove(id)
  } finally {
    busyId.value = null
  }
}

function roleLabel(role: string) {
  if (role === 'user') return '你'
  if (role === 'assistant') return '法律助手'
  if (role === 'tool') return '工具'
  return '系统'
}
</script>

<template>
  <main class="workspace">
    <button
      v-if="sidebarOpen"
      class="sidebar-scrim"
      type="button"
      aria-label="关闭会话栏"
      @click="sidebarOpen = false"
    ></button>

    <aside class="sidebar" :class="{ 'sidebar--open': sidebarOpen }">
      <header class="sidebar-header">
        <div class="brand-lockup">
          <Scale :size="20" :stroke-width="1.8" aria-hidden="true" />
          <strong>法律智能助手</strong>
        </div>
        <div class="sidebar-tools">
          <button
            class="icon-button"
            type="button"
            title="新建会话"
            aria-label="新建会话"
            @click="createConversation"
          >
            <Plus :size="18" />
          </button>
          <button
            class="icon-button sidebar-close"
            type="button"
            title="关闭会话栏"
            aria-label="关闭会话栏"
            @click="sidebarOpen = false"
          >
            <X :size="18" />
          </button>
        </div>
      </header>

      <nav class="session-list" aria-label="会话列表">
        <p v-if="sessions.status === 'loading' && !sessions.items.length" class="sidebar-state">
          正在加载...
        </p>
        <p v-else-if="!sessions.items.length" class="sidebar-state">暂无会话</p>

        <div
          v-for="item in sessions.items"
          :key="item.id"
          class="session-row"
          :class="{ 'session-row--active': item.id === sessions.selectedSessionId }"
        >
          <template v-if="editingId === item.id">
            <input
              v-model="editingTitle"
              class="rename-input"
              maxlength="500"
              aria-label="会话名称"
              @keyup.enter="saveRename(item.id)"
              @keyup.escape="cancelRename"
            />
            <button
              class="icon-button icon-button--small"
              type="button"
              title="保存名称"
              aria-label="保存名称"
              :disabled="busyId === item.id"
              @click="saveRename(item.id)"
            >
              <Check :size="15" />
            </button>
            <button
              class="icon-button icon-button--small"
              type="button"
              title="取消重命名"
              aria-label="取消重命名"
              @click="cancelRename"
            >
              <X :size="15" />
            </button>
          </template>
          <template v-else>
            <button
              class="session-select"
              type="button"
              :aria-current="item.id === sessions.selectedSessionId ? 'page' : undefined"
              @click="selectConversation(item.id)"
            >
              <FileText :size="16" aria-hidden="true" />
              <span>{{ item.title || '未命名会话' }}</span>
            </button>
            <div class="session-actions">
              <button
                class="icon-button icon-button--small"
                type="button"
                title="重命名"
                aria-label="重命名"
                @click="startRename(item.id, item.title || '未命名会话')"
              >
                <Pencil :size="14" />
              </button>
              <button
                class="icon-button icon-button--small icon-button--danger"
                type="button"
                title="删除会话"
                aria-label="删除会话"
                :disabled="busyId === item.id"
                @click="removeConversation(item.id, item.title || '未命名会话')"
              >
                <Trash2 :size="14" />
              </button>
            </div>
          </template>
        </div>
      </nav>

      <footer class="account-bar">
        <div class="account-copy">
          <strong>{{ user.display_name || user.email }}</strong>
          <span>{{ user.email }}</span>
        </div>
        <button
          class="icon-button"
          type="button"
          title="退出登录"
          aria-label="退出登录"
          @click="emit('logout')"
        >
          <LogOut :size="17" />
        </button>
      </footer>
    </aside>

    <section class="conversation" aria-labelledby="conversation-title">
      <header class="conversation-header">
        <button
          class="icon-button mobile-menu"
          type="button"
          title="打开会话栏"
          aria-label="打开会话栏"
          @click="sidebarOpen = true"
        >
          <Menu :size="20" />
        </button>
        <div>
          <p class="section-label">当前会话</p>
          <h1 id="conversation-title">{{ currentTitle }}</h1>
        </div>
      </header>

      <div class="tab-bar" role="tablist">
        <button
          class="tab-button"
          :class="{ 'tab-button--active': activeTab === 'conversation' }"
          type="button"
          role="tab"
          :aria-selected="activeTab === 'conversation'"
          @click="activeTab = 'conversation'"
        >
          <MessageSquareText :size="14" aria-hidden="true" />
          对话
        </button>
        <button
          class="tab-button"
          :class="{ 'tab-button--active': activeTab === 'documents' }"
          type="button"
          role="tab"
          :aria-selected="activeTab === 'documents'"
          @click="activeTab = 'documents'"
        >
          <FolderOpen :size="14" aria-hidden="true" />
          文件
        </button>
      </div>

      <div v-if="sessions.error && activeTab === 'conversation'" class="workspace-error" role="alert">
        {{ sessions.error }}
      </div>

      <DocumentsPanel v-if="activeTab === 'documents'" class="tab-content" />
      <div v-else class="message-scroll" aria-live="polite">
        <div v-if="!sessions.selectedSessionId" class="empty-state">
          <MessageSquareText :size="28" :stroke-width="1.5" aria-hidden="true" />
          <p>选择或新建会话</p>
        </div>
        <div
          v-else-if="sessions.status === 'ready' && !sessions.messages.length"
          class="empty-state"
        >
          <MessageSquareText :size="28" :stroke-width="1.5" aria-hidden="true" />
          <p>暂无消息</p>
        </div>
        <article
          v-for="message in sessions.messages"
          :key="message.id"
          class="message"
          :class="`message--${message.role}`"
        >
          <header>{{ roleLabel(message.role) }}</header>
          <p>{{ message.redacted_content }}</p>
        </article>
      </div>
    </section>
  </main>
</template>
