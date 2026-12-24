import { post } from './request'

export interface MobileUser {
  id: number
  username: string
  role: string
  is_active: boolean
  created_at: string
}

export interface LoginResult {
  access_token: string
  token_type: string
  user: MobileUser
}

export function getToken(): string {
  return String(uni.getStorageSync('studyleaf_token') || '')
}

export function getUser(): MobileUser | null {
  return uni.getStorageSync('studyleaf_user') || null
}

export function isLoggedIn(): boolean {
  return Boolean(getToken())
}

export function isAdmin(): boolean {
  return getUser()?.role === 'admin'
}

export function homeUrl(): string {
  return isAdmin() ? '/pages/admin/index' : '/pages/index/index'
}

export async function login(username: string, password: string): Promise<LoginResult> {
  const res = await post<LoginResult>('/api/auth/login', { username, password })
  uni.setStorageSync('studyleaf_token', res.access_token)
  uni.setStorageSync('studyleaf_user', res.user)
  uni.setStorageSync('studyleaf_last_username', username)
  return res
}

export function logout(): void {
  uni.removeStorageSync('studyleaf_token')
  uni.removeStorageSync('studyleaf_user')
  uni.reLaunch({ url: '/pages/login/index' })
}
