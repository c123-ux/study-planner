import { defineStore } from 'pinia'
import { ref } from 'vue'

/**
 * 外观主题：登录页和登录后的所有页面共用一套。
 * 具体色值定义在 style.css 的 `:root[data-theme='...']` 里，这里只管：
 * 有哪些主题、叫什么名字、色点是什么、当前选中的是哪个、怎么持久化。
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

function isKnown(id: string | null): id is string {
  return !!id && THEMES.some(t => t.id === id)
}

/** 应用到 <html>：所有 CSS 变量都挂在根元素上，一处生效全站。 */
export function applyTheme(id: string): void {
  const root = document.documentElement
  root.dataset.theme = id
  // 暗色主题需要浏览器/控件也切到暗色：原生滚动条、输入框、日期选择器才不刺眼
  const dark = THEMES.find(t => t.id === id)?.dark ?? false
  root.style.colorScheme = dark ? 'dark' : 'light'
}

export const useThemeStore = defineStore('theme', () => {
  const saved = localStorage.getItem(STORAGE_KEY)
  const current = ref<string>(isKnown(saved) ? saved : DEFAULT_THEME)

  function setTheme(id: string): void {
    if (!isKnown(id)) return
    current.value = id
    localStorage.setItem(STORAGE_KEY, id)
    applyTheme(id)
  }

  function init(): void {
    applyTheme(current.value)
  }

  return { current, setTheme, init }
})
