import { getBaseUrl } from './config'

export interface ApiError extends Error {
  status?: number
}

function goLogin() {
  uni.removeStorageSync('studyleaf_token')
  uni.removeStorageSync('studyleaf_user')
  uni.reLaunch({ url: '/pages/login/index' })
}

/** 统一请求封装：自动带 JWT，401 清登录态，错误翻成大白话。 */
export function request<T = any>(
  path: string,
  method: 'GET' | 'POST' | 'PUT' | 'DELETE' = 'GET',
  data?: any,
): Promise<T> {
  return new Promise((resolve, reject) => {
    const token = String(uni.getStorageSync('studyleaf_token') || '')
    uni.request({
      url: getBaseUrl() + path,
      method,
      data,
      header: {
        'Content-Type': 'application/json',
        Authorization: token ? 'Bearer ' + token : '',
      },
      success: (res) => {
        if (res.statusCode === 401) {
          goLogin()
          const e: ApiError = new Error('登录已过期，请重新登录')
          e.status = 401
          reject(e)
          return
        }
        if (res.statusCode >= 200 && res.statusCode < 300) {
          resolve(res.data as T)
          return
        }
        const body: any = res.data
        let msg = '请求失败（' + res.statusCode + '）'
        if (typeof body === 'string' && body.trim()) msg = body.trim()
        else if (body && typeof body.detail === 'string') msg = body.detail
        else if (body && typeof body.message === 'string') msg = body.message
        else if (body && Array.isArray(body.detail) && body.detail.length) {
          msg = String(body.detail[0]?.msg || msg)
        }
        const e: ApiError = new Error(msg)
        e.status = res.statusCode
        reject(e)
      },
      fail: (err) => {
        const hint = '连不上服务器，请确认本机后端服务已启动'
        reject(new Error(hint + '（' + (err.errMsg || '网络错误') + '）'))
      },
    })
  })
}

export function get<T = any>(path: string, data?: any): Promise<T> {
  return request<T>(path, 'GET', data)
}

export function post<T = any>(path: string, data?: any): Promise<T> {
  return request<T>(path, 'POST', data)
}

export function put<T = any>(path: string, data?: any): Promise<T> {
  return request<T>(path, 'PUT', data)
}
