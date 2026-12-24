/** 后端地址固定为本机服务，不提供运行时修改入口。 */
const BASE_KEY = 'studyleaf_api_base'
const DEFAULT_BASE = 'http://127.0.0.1:8756'

export function getBaseUrl(): string {
  // 兼容清理历史版本保存的自定义地址，始终固定使用本机地址
  if (uni.getStorageSync(BASE_KEY)) uni.removeStorageSync(BASE_KEY)
  return DEFAULT_BASE
}
