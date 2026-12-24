import axios, { AxiosError } from 'axios'
import { ElMessage } from 'element-plus'

// 桌面版由 desktop.py 提供静态文件 + 同源 /api，所以 baseURL 留空即可
export const TOKEN_KEY = 'sp_token'
export const USER_KEY = 'sp_user'

const http = axios.create({
  baseURL: '',
  timeout: 180000, // AI 生成计划/复盘可能比较慢
})

// 请求拦截：自动带上 JWT
http.interceptors.request.use((config) => {
  const token = sessionStorage.getItem(TOKEN_KEY)
  if (token) {
    config.headers = config.headers ?? {}
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

// 响应拦截：把后端的 detail 统一成中文提示；401 自动踢回登录页
http.interceptors.response.use(
  (resp) => resp,
  (error: AxiosError<any>) => {
    const status = error.response?.status
    const data = error.response?.data
    const method = (error.config?.method || 'get').toUpperCase()
    const url = error.config?.url || ''
    let msg = '请求失败，请稍后再试'

    if (data?.detail) {
      if (typeof data.detail === 'string') {
        msg = data.detail
      } else if (Array.isArray(data.detail)) {
        // Pydantic 校验错误：拼成人话
        msg = data.detail
          .map((d: any) => {
            const field = Array.isArray(d.loc) ? d.loc.slice(1).join('.') : ''
            return field ? `${field}：${d.msg}` : d.msg
          })
          .join('；')
      }
    } else if (error.code === 'ECONNABORTED') {
      msg = '请求超时了，AI 那边可能比较慢，稍等再试一次'
    } else if (!error.response) {
      msg = '连不上后端服务，确认后端已经启动（127.0.0.1:8000）'
    }

    // 状态码兜底说明：后端没给 detail（比如纯 404/500）时也要说清是什么情况
    if (msg === '请求失败，请稍后再试' && status) {
      msg =
        status === 400 ? '请求参数不对，后端拒绝了这次请求'
        : status === 403 ? '没有权限执行这个操作'
        : status === 404 ? '接口或数据不存在（可能是权限不足，也可能是地址写错）'
        : status === 409 ? '操作冲突：数据已被其他请求改动，请刷新后再试'
        : status === 413 ? '文件或请求太大，超出上限'
        : status === 422 ? '提交的内容格式不对，请检查必填项和字段格式'
        : status === 429 ? '请求太频繁，稍等一会儿再试'
        : status >= 500 ? '后端出错了，请把这条信息发给开发排查'
        : `请求失败（HTTP ${status}）`
    }

    // 附上请求本身，方便定位是哪个接口；不猜原因，只说事实
    if (status && status !== 401) {
      msg = `${msg}（${method} ${url} → HTTP ${status}）`
    }

    // 登录接口自己的 401 是「用户名或密码错」，不是会话过期：提示后留在登录页，
    // 不要再做一次「踢回登录页」的过期处理。
    const isLoginCall = (error.config?.url || '').includes('/auth/login')
    // 登录被限流（429）同样不算会话过期：只提示，不清登录状态。
    const isLoginThrottled = status === 429 && isLoginCall
    if (status === 401 && !isLoginCall) {
      sessionStorage.removeItem(TOKEN_KEY)
      sessionStorage.removeItem(USER_KEY)
      if (!location.hash.includes('/login')) {
        // 用 replace 而不是直接赋值：不在历史里留一条被踢的记录，
        // 登录后返回键不会又回到过期页面。
        window.location.replace('#/login')
      }
      msg = msg || '登录已过期，请重新登录'
    } else if (isLoginThrottled) {
      msg = '尝试次数过多，请 15 分钟后再试'
    }

    ElMessage.closeAll()
    ElMessage.error(msg)
    return Promise.reject(new Error(msg))
  },
)

export default http
