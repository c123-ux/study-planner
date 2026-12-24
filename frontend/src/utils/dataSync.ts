/**
 * 管理员后台 → 普通用户页面的自动同步。
 *
 * 原理：后端 /api/sync/version 汇总了管理员可修改的数据（用户启用状态、学习方向、
 * 资料分类、Prompt 模板、系统内置资料及其关联）并返回指纹。这里每 2 秒静默轮询一次：
 *  - 指纹变了 → 通知当前页面重新拉取数据（无需手动刷新页面）；
 *  - 收到 401（账号被停用 / 登录失效）→ 立即清理登录态并退回登录页。
 * 使用原生 fetch，不走全局 axios 拦截器，避免网络抖动时反复弹错误提示。
 */
import { onBeforeUnmount } from 'vue'
import { ElMessage } from 'element-plus'
import { TOKEN_KEY, USER_KEY } from '../api/client'

type Listener = () => void | Promise<void>

const POLL_MS = 1000
const listeners = new Set<Listener>()
let timer: number | null = null
let channel: BroadcastChannel | null = null
let started = false
let lastVersion: string | null = null
let polling = false
let firing = false
let kicked = false

function storageSetOrRemove(key: string, value: string | null) {
  if (value === null) sessionStorage.removeItem(key)
  else sessionStorage.setItem(key, value)
}

function kickToLogin() {
  if (kicked) return
  kicked = true
  stopDataSync()
  storageSetOrRemove(TOKEN_KEY, null)
  storageSetOrRemove(USER_KEY, null)
  ElMessage.closeAll()
  ElMessage.error('账号已被停用或登录已失效，请重新登录')
  if (!window.location.hash.includes('/login')) {
    window.location.replace('#/login')
  }
}

async function emitChanged(version: string) {
  if (firing) return
  firing = true
  try {
    await Promise.all(
      Array.from(listeners).map(async (fn) => {
        try {
          await fn()
        } catch {
          /* 单个页面刷新失败不影响其它页面，也绝不打断用户操作 */
        }
      }),
    )
  } finally {
    firing = false
  }
  // 跨标签页同步：通知同一浏览器的其它已打开标签页立即更新
  try {
    channel?.postMessage({ type: 'version', version })
  } catch {
    /* ignore */
  }
}

async function pollOnce() {
  if (!started || polling || kicked) return
  const token = sessionStorage.getItem(TOKEN_KEY)
  if (!token) return
  polling = true
  const ctrl = new AbortController()
  const timeout = window.setTimeout(() => ctrl.abort(), 8000)
  try {
    const resp = await fetch('/api/sync/version', {
      method: 'GET',
      cache: 'no-store',
      headers: { Authorization: `Bearer ${token}` },
      signal: ctrl.signal,
    })
    if (resp.status === 401) {
      kickToLogin()
      return
    }
    if (!resp.ok) return
    const data = (await resp.json()) as { version?: string }
    const version = data?.version
    if (!version || !started) return
    if (lastVersion === null) {
      // 首次只记录基线，不触发刷新
      lastVersion = version
      return
    }
    if (version !== lastVersion) {
      lastVersion = version
      await emitChanged(version)
    }
  } catch {
    /* 后端忙或瞬时网络错误：静默跳过，下一轮再试 */
  } finally {
    window.clearTimeout(timeout)
    polling = false
  }
}

/** 在布局（MainLayout）挂载时调用；重复调用安全 */
export function startDataSync() {
  if (started) return
  started = true
  kicked = false
  lastVersion = null
  if (typeof BroadcastChannel !== 'undefined') {
    try {
      channel = new BroadcastChannel('sp_data_sync')
      channel.onmessage = (ev: MessageEvent) => {
        const msg = ev.data as { type?: string; version?: string }
        if (msg?.type !== 'version' || !msg.version || !started) return
        if (msg.version !== lastVersion) {
          lastVersion = msg.version
          void emitChanged(msg.version)
        }
      }
    } catch {
      channel = null
    }
  }
  document.addEventListener('visibilitychange', onVisibilityChange)
  window.addEventListener('focus', onVisibilityChange)
  timer = window.setInterval(() => {
    if (document.visibilityState === 'hidden') return
    void pollOnce()
  }, POLL_MS)
  void pollOnce()
}

/** 退出登录 / 布局卸载时调用 */
export function stopDataSync() {
  started = false
  if (timer !== null) {
    window.clearInterval(timer)
    timer = null
  }
  document.removeEventListener('visibilitychange', onVisibilityChange)
  window.removeEventListener('focus', onVisibilityChange)
  try {
    channel?.close()
  } catch {
    /* ignore */
  }
  channel = null
  lastVersion = null
  polling = false
}

function onVisibilityChange() {
  if (document.visibilityState === 'visible') void pollOnce()
}

/**
 * 管理员后台改动后立即通知所有已打开页面（含同浏览器其它标签页）同步，
 * 不必等下一轮轮询。拉取最新版本指纹并广播。
 */
export async function notifyDataChanged(): Promise<void> {
  const token = sessionStorage.getItem(TOKEN_KEY)
  if (!token) return
  try {
    const resp = await fetch('/api/sync/version', {
      method: 'GET',
      cache: 'no-store',
      headers: { Authorization: `Bearer ${token}` },
    })
    if (!resp.ok) return
    const data = (await resp.json()) as { version?: string }
    if (!data?.version) return
    lastVersion = data.version
    await emitChanged(data.version)
  } catch {
    /* 静默失败，轮询会兜底 */
  }
}

/** 订阅数据变更；返回取消订阅函数 */
export function subscribeDataSync(fn: Listener): () => void {
  listeners.add(fn)
  return () => listeners.delete(fn)
}

/** 页面里一行搞定：管理员改了数据就自动重新拉取当前页面 */
export function useDataSync(fn: Listener) {
  const dispose = subscribeDataSync(fn)
  onBeforeUnmount(dispose)
}
