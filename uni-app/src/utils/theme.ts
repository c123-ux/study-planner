import { computed, ref } from 'vue'
import { onShow } from '@dcloudio/uni-app'

/**
 * 外观主题：与桌面端同一套 10 个配色。
 * 色值定义在 App.vue 的 `.t-<id>` 变量里，页面根节点绑定 themeClass 即可生效。
 */
export interface ThemeOption {
  id: string
  name: string
  /** 预览色点：底色 + 主色 + 强调色 */
  swatch: [string, string, string]
  dark?: boolean
}

export const THEMES: ThemeOption[] = [
  { id: 'warm-paper', name: '暖纸', swatch: ['#F5F1E8', '#FFFDF8', '#8B6F47'] },
  { id: 'ink-green', name: '墨绿', swatch: ['#EFF4EE', '#FCFDFB', '#2F6B4B'] },
  { id: 'sea-navy', name: '藏蓝', swatch: ['#EEF1F7', '#FDFDFF', '#27477E'] },
  { id: 'terracotta', name: '赤陶', swatch: ['#F6F0EB', '#FFFDFB', '#A4553A'] },
  { id: 'grey-lilac', name: '灰紫', swatch: ['#F2F0F6', '#FEFDFF', '#5D4B7A'] },
  { id: 'mono', name: '黑白', swatch: ['#F4F4F3', '#FFFFFF', '#2B2B28'] },
  { id: 'celadon', name: '青瓷', swatch: ['#EEF5F2', '#FDFFFE', '#2E6B5A'] },
  { id: 'cocoa', name: '可可', swatch: ['#F5EEE4', '#FFFDF9', '#7A5533'] },
  { id: 'rose', name: '玫瑰', swatch: ['#F7F0F1', '#FFFDFD', '#98525F'] },
  { id: 'midnight', name: '暗夜金', swatch: ['#14171C', '#1B1F26', '#C9A15B'], dark: true },
]

const STORAGE_KEY = 'sp_theme'
const DEFAULT_THEME = 'warm-paper'

function isKnown(id: any): boolean {
  return THEMES.some((t) => t.id === id)
}

function readSaved(): string {
  try {
    const s = String(uni.getStorageSync(STORAGE_KEY) || '')
    return isKnown(s) ? s : DEFAULT_THEME
  } catch {
    return DEFAULT_THEME
  }
}

// 全局共享的当前主题（所有页面同一个 ref）
const themeId = ref<string>(readSaved())

/** 原生导航栏跟随主题背景与文字颜色 */
export function applyNavColor(id: string) {
  const t = THEMES.find((x) => x.id === id) || THEMES[0]
  try {
    uni.setNavigationBarColor({
      frontColor: t.dark ? '#ffffff' : '#000000',
      backgroundColor: t.swatch[0],
      animation: { duration: 0, timingFunc: 'linear' },
    } as any)
  } catch {
    /* 忽略不支持的环境 */
  }
}

export function useTheme() {
  function setTheme(id: string) {
    if (!isKnown(id)) return
    themeId.value = id
    try {
      uni.setStorageSync(STORAGE_KEY, id)
    } catch {
      /* 忽略 */
    }
    applyNavColor(id)
  }
  return { themeId, setTheme }
}

/** 页面用：返回根节点 class（t-主题id）并在每次 onShow 同步导航栏颜色 */
export function useThemePage() {
  const themeClass = computed(() => 't-' + themeId.value)
  onShow(() => {
    applyNavColor(themeId.value)
  })
  return { themeId, themeClass, setTheme: useTheme().setTheme }
}
