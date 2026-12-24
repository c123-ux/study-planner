<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessageBox } from 'element-plus'
import { useAuthStore } from '../stores/auth'
import ThemePicker from '../components/ThemePicker.vue'
import { startDataSync, stopDataSync, useDataSync } from '../utils/dataSync'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()

// 学习主线：所有登录用户可见
const studyItems = [
  { path: '/dashboard', label: '首页', icon: 'House' },
  { path: '/goals', label: '学习目标', icon: 'Flag' },
  { path: '/materials', label: '学习资料', icon: 'Folder' },
  { path: '/plans', label: '学习计划', icon: 'List' },
  { path: '/checkins', label: '每日任务打卡', icon: 'CircleCheck' },
  { path: '/learn', label: '学习中心', icon: 'Collection' },
  { path: '/reviews', label: 'AI阶段复盘', icon: 'MagicStick' },
  { path: '/chat', label: 'AI 助手', icon: 'ChatDotRound' },
]

// 所有用户可见的工具模块
const toolItems = [
  { path: '/manager/ai-model', label: 'AI模型配置', icon: 'Cpu' },
  { path: '/manager/ai-log', label: 'AI调用日志', icon: 'DataLine' },
]

// 角色分流：管理员只走 /admin 管理后台（AdminLayout），这里只保留普通用户的学习主线 + 个人工具
const sideItems = computed(() => [...studyItems, ...toolItems])

function normalize(p: string) {
  if (p.startsWith('/manager')) return p
  if (p.startsWith('/goals')) return '/goals'
  if (p.startsWith('/materials')) return '/materials'
  if (p.startsWith('/reviews')) return '/reviews'
  return p.startsWith('/dashboard') ? '/dashboard' : p
}

const activeSide = computed(() => normalize(route.path))
const isHome = computed(() => route.path === '/dashboard' || route.path === '/')
// AI 助手页面铺满：去掉内容区四周留白，与侧栏/顶栏紧贴
const isChat = computed(() => route.path === '/chat')
const currentTitle = computed(() => (route.meta.title as string) || '')

onMounted(() => {
  auth.refreshMe().catch(() => {})
  // 管理员后台改动后，用户已打开的页面自动同步（无需手动刷新）
  startDataSync()
})

onBeforeUnmount(() => {
  stopDataSync()
})

useDataSync(async () => {
  await auth.refreshMe().catch(() => {})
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
        <div class="logo" @click="router.push('/dashboard')">
          <img class="logo-icon" src="../assets/brand-icon.png" alt="知页 StudyLeaf" />
          <span class="logo-text">知页</span>
          <span class="logo-latin">StudyLeaf</span>
        </div>
        <nav class="topnav">
          <el-breadcrumb separator="/" class="crumb">
            <el-breadcrumb-item :to="{ path: '/dashboard' }">首页</el-breadcrumb-item>
            <el-breadcrumb-item v-if="!isHome">{{ currentTitle }}</el-breadcrumb-item>
          </el-breadcrumb>
        </nav>
      </div>

      <div class="topbar-right">
        <ThemePicker class="top-theme" />
        <el-dropdown trigger="click" @command="onCommand">
          <div class="avatar-box">
            <span class="avatar-name">{{ auth.isAdmin ? `管理员${auth.displayName}` : `普通用户${auth.displayName}` }}</span>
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
      <!-- 纯图标侧栏：默认只显示图标，鼠标悬停时浮出功能名称 -->
      <aside class="sidebar">
        <nav class="side-menu">
          <button
            v-for="item in sideItems"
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

      <main class="content" :class="{ 'content-flush': isChat }">
        <router-view v-slot="{ Component }">
          <component :is="Component" />
        </router-view>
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

/* 顶栏：浅褐卡纸 */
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

/* 徽标：一条竖线 + 衬线名字 */
.logo {
  display: flex;
  align-items: center;
  gap: var(--s2);
  cursor: pointer;
  user-select: none;
}
.logo-icon {
  width: 24px;
  height: 24px;
  border-radius: 6px;
  display: block;
}
.logo-text {
  font-size: 16px;
  font-weight: 600;
  color: var(--ink);
}
.logo-latin {
  font-size: 11px;
  letter-spacing: 0.08em;
  color: var(--t3);
  margin-left: 2px;
}

.topnav { display: flex; align-items: center; }
.crumb { font-size: 14px; }
.crumb :deep(.el-breadcrumb__inner) { color: var(--t2); font-weight: 400; }
.crumb :deep(.el-breadcrumb__inner.is-link):hover { color: var(--accent); }
.crumb :deep(.el-breadcrumb__item:last-child .el-breadcrumb__inner) { color: var(--ink); font-weight: 600; }

.topbar-right { display: flex; align-items: center; gap: var(--s3); }
.top-theme { margin-right: var(--s2); }
.avatar-box {
  display: flex;
  align-items: center;
  gap: var(--s2);
  cursor: pointer;
  padding: var(--s1);
  border-radius: var(--r-row);
  transition: background var(--dur) var(--ease);
}
.avatar-box:hover { background: var(--sidebar-active); }
.avatar-name { font-size: 14px; color: var(--ink); max-width: 160px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

/* 主体 */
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
.side-menu {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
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
/* 悬停提示：只在这个图标旁浮出功能名称 */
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
.content > * { max-width: 1440px; margin-left: auto; margin-right: auto; }
/* AI 助手：铺满内容区，四周无留白、无宽度限制 */
.content-flush { padding: 0; overflow: hidden; display: flex; }
.content-flush > * { max-width: none; width: 100%; }
</style>
