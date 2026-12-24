<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount } from 'vue'
import { startDataSync, stopDataSync } from '../utils/dataSync'
import { useRoute, useRouter } from 'vue-router'
import { ElMessageBox } from 'element-plus'
import { useAuthStore } from '../stores/auth'
import ThemePicker from '../components/ThemePicker.vue'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()

// 管理员后台：只保留管理类菜单（学习功能与 AI 模型配置只对普通用户开放）
const adminItems = [
  { path: '/admin', label: '数据概览', icon: 'DataBoard' },
  { path: '/admin/users', label: '用户管理', icon: 'User' },
  { path: '/admin/builtin', label: '系统内置资料', icon: 'Collection' },
  { path: '/admin/categories', label: '资料分类管理', icon: 'Files' },
  { path: '/admin/directions', label: '学习方向管理', icon: 'Compass' },
  { path: '/admin/prompts', label: 'Prompt 模板管理', icon: 'Document' },
  { path: '/admin/logs', label: 'AI 调用日志', icon: 'DataLine' },
]

const activeSide = computed(() => route.path)
const isHome = computed(() => route.path === '/admin')
const currentTitle = computed(() => (route.meta.title as string) || '')

onMounted(() => {
  auth.refreshMe().catch(() => {})
  startDataSync()
})

onBeforeUnmount(() => {
  stopDataSync()
})

async function onCommand(cmd: string) {
  if (cmd === 'logout') {
    try {
      await ElMessageBox.confirm('确定要退出登录吗？', '退出登录', {
        confirmButtonText: '退出',
        cancelButtonText: '取消',
      })
    } catch {
      return
    }
    auth.logout()
    router.replace('/login')
  }
}
</script>

<template>
  <div class="layout">
    <header class="topbar">
      <div class="topbar-left">
        <div class="logo" @click="router.push('/admin')">
          <img class="logo-icon" src="../assets/brand-icon.png" alt="知页 StudyLeaf" />
          <span class="logo-text">知页</span>
          <span class="logo-latin">StudyLeaf · 管理后台</span>
        </div>
        <nav class="topnav">
          <el-breadcrumb separator="/" class="crumb">
            <el-breadcrumb-item :to="{ path: '/admin' }">管理后台</el-breadcrumb-item>
            <el-breadcrumb-item v-if="!isHome">{{ currentTitle }}</el-breadcrumb-item>
          </el-breadcrumb>
        </nav>
      </div>

      <div class="topbar-right">
        <ThemePicker class="top-theme" />
        <el-dropdown trigger="click" @command="onCommand">
          <div class="avatar-box">
            <span class="avatar-name">管理员 {{ auth.displayName }}</span>
          </div>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item command="logout" divided>退出登录</el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
      </div>
    </header>

    <div class="body">
      <!-- 纯图标侧栏：与普通用户端完全一致，悬停浮出功能名称 -->
      <aside class="sidebar">
        <nav class="side-menu">
          <button
            v-for="item in adminItems"
            :key="item.path"
            type="button"
            class="side-item"
            :class="{ active: activeSide === item.path }"
            :title="item.label"
            @click="router.push(item.path)"
          >
            <el-icon :size="18"><component :is="item.icon" /></el-icon>
            <span class="nav-tip">{{ item.label }}</span>
          </button>
        </nav>
      </aside>

      <main class="content">
        <router-view />
      </main>
    </div>
  </div>
</template>

<style scoped>
.layout {
  height: 100vh;
  max-height: 100vh;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  background: var(--paper-soft);
}
.topbar {
  height: 60px;
  flex: none;
  background: var(--sidebar);
  border-bottom: 1px solid var(--line);
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 var(--s6);
}
.topbar-left { display: flex; align-items: center; gap: var(--s10); }
.logo { display: flex; align-items: center; gap: var(--s2); cursor: pointer; user-select: none; }
.logo-icon { width: 24px; height: 24px; border-radius: 6px; display: block; }
.logo-text { font-size: 16px; font-weight: 600; color: var(--ink); }
.logo-latin { font-size: 11px; letter-spacing: 0.08em; color: var(--t3); margin-left: 2px; }
.topnav { display: flex; align-items: center; }
.crumb { font-size: 14px; }
.crumb :deep(.el-breadcrumb__inner) { color: var(--t2); font-weight: 400; }
.crumb :deep(.el-breadcrumb__inner.is-link):hover { color: var(--accent); }
.crumb :deep(.el-breadcrumb__item:last-child .el-breadcrumb__inner) { color: var(--ink); font-weight: 600; }
.topbar-right { display: flex; align-items: center; gap: var(--s3); }
.top-theme { margin-right: var(--s2); }
.avatar-box { display: flex; align-items: center; gap: var(--s2); cursor: pointer; padding: var(--s1); }
.avatar-name { font-size: 13px; color: var(--t1); }

.body { flex: 1; display: flex; min-height: 0; overflow: hidden; }
.sidebar {
  width: 60px;
  flex: none;
  background: var(--sidebar);
  border-right: 1px solid var(--line);
  padding: var(--s4) 6px;
  display: flex;
  flex-direction: column;
}
.side-menu { display: flex; flex-direction: column; gap: 6px; }
.side-item {
  position: relative;
  width: 48px;
  height: 44px;
  border: none;
  border-radius: var(--r-row);
  background: transparent;
  color: var(--t2);
  display: grid;
  place-items: center;
  cursor: pointer;
  transition: background var(--dur) var(--ease), color var(--dur) var(--ease);
}
.side-item:hover { background: var(--sidebar-active); color: var(--ink); }
.side-item.active { background: var(--sidebar-active); color: var(--accent); }
.side-item.active::before {
  content: '';
  position: absolute;
  left: 0;
  top: 10px;
  bottom: 10px;
  width: 2px;
  background: var(--accent);
  border-radius: 1px;
}
.nav-tip {
  position: absolute;
  left: calc(100% + 12px);
  top: 50%;
  transform: translateY(-50%) translateX(-4px);
  padding: 6px 12px;
  border-radius: 7px;
  background: var(--ink);
  color: var(--paper);
  font-size: 12.5px;
  line-height: 1.4;
  white-space: nowrap;
  pointer-events: none;
  opacity: 0;
  z-index: 100;
  box-shadow: 0 6px 16px rgba(0, 0, 0, 0.12);
  transition: opacity 0.14s var(--ease), transform 0.14s var(--ease);
}
.side-item:hover .nav-tip,
.side-item:focus-visible .nav-tip {
  opacity: 1;
  transform: translateY(-50%) translateX(0);
}
.content {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: var(--s6) var(--s8) var(--s10);
  min-width: 0;
}
.content > :deep(*) { max-width: 1440px; margin-left: auto; margin-right: auto; }
</style>
