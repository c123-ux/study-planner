import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { authApi } from '../api'
import { TOKEN_KEY, USER_KEY } from '../api/client'
import type { UserOut } from '../api/types'

function readUser(): UserOut | null {
  const raw = sessionStorage.getItem(USER_KEY)
  if (!raw) return null
  try {
    return JSON.parse(raw) as UserOut
  } catch {
    return null
  }
}

export const useAuthStore = defineStore('auth', () => {
  const token = ref<string>(sessionStorage.getItem(TOKEN_KEY) || '')
  const user = ref<UserOut | null>(readUser())
  const loading = ref(false)

  const isLoggedIn = computed(() => !!token.value)
  const isAdmin = computed(() => user.value?.role === 'admin')
  const displayName = computed(() => user.value?.username ?? '')
  const avatarText = computed(() => (user.value?.username ?? '?').slice(0, 1).toUpperCase())

  function persist(t: string, u: UserOut) {
    token.value = t
    user.value = u
    sessionStorage.setItem(TOKEN_KEY, t)
    sessionStorage.setItem(USER_KEY, JSON.stringify(u))
  }

  async function login(username: string, password: string) {
    loading.value = true
    try {
      const data = await authApi.login(username, password)
      persist(data.access_token, data.user)
      return data.user
    } finally {
      loading.value = false
    }
  }

  async function register(username: string, password: string) {
    loading.value = true
    try {
      return await authApi.register(username, password)
    } finally {
      loading.value = false
    }
  }

  /** 用本地 token 拉一次最新身份，顺便验证 token 还有效 */
  async function refreshMe() {
    if (!token.value) return null
    const u = await authApi.me()
    user.value = u
    sessionStorage.setItem(USER_KEY, JSON.stringify(u))
    return u
  }

  function logout() {
    token.value = ''
    user.value = null
    sessionStorage.removeItem(TOKEN_KEY)
    sessionStorage.removeItem(USER_KEY)
  }

  return { token, user, loading, isLoggedIn, isAdmin, displayName, avatarText, login, register, refreshMe, logout }
})
