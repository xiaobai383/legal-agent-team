import { readFileSync } from 'node:fs'

import { createPinia, setActivePinia } from 'pinia'
import { createSSRApp } from 'vue'
import { renderToString } from '@vue/server-renderer'
import { describe, expect, it } from 'vitest'

import { useSessionsStore } from '../stores/sessions'
import WorkspaceView from './WorkspaceView.vue'


const styles = readFileSync(new URL('../style.css', import.meta.url), 'utf8')


describe('WorkspaceView', () => {
  it('renders an accessible read-only session workspace', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const sessions = useSessionsStore(pinia)
    sessions.items = [
      {
        id: 'session-1',
        title: '合同审查',
        created_at: '2026-07-26T00:00:00Z',
        updated_at: '2026-07-26T00:00:00Z',
      },
    ]
    sessions.selectedSessionId = 'session-1'
    sessions.status = 'ready'
    const app = createSSRApp(WorkspaceView, {
      user: {
        id: 'user-1',
        email: 'admin@example.com',
        display_name: 'Administrator',
      },
    })
    app.use(pinia)

    const html = await renderToString(app)

    expect(html).toContain('aria-label="关闭会话栏"')
    expect(html).toContain('aria-label="退出登录"')
    expect(html).toContain('aria-current="page"')
    expect(html).not.toContain('<textarea')
    expect(html).not.toContain('发送消息')
  })

  it('keeps the message viewport in the flexible row when no error is rendered', () => {
    expect(styles).toMatch(/\.message-scroll\s*{[^}]*grid-row:\s*3;/s)
  })
})
