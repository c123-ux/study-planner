import { createRouter, createWebHashHistory } from 'vue-router'
import { TOKEN_KEY, USER_KEY } from '../api/client'

const router = createRouter({
  history: createWebHashHistory(),
  routes: [
    {
      path: '/login',
      name: 'login',
      component: () => import('../views/LoginView.vue'),
      meta: { public: true, title: '登录' },
    },
    // ---------- 管理员后台（仅管理员；纯管理，无学习功能、无 AI 模型配置） ----------
    {
      path: '/admin',
      component: () => import('../layouts/AdminLayout.vue'),
      meta: { requiresAdmin: true },
      children: [
        {
          path: '',
          name: 'admin-overview',
          component: () => import('../views/AdminDashboardView.vue'),
          meta: { title: '数据概览', requiresAdmin: true },
        },
        {
          path: 'users',
          name: 'admin-users',
          component: () => import('../views/UserView.vue'),
          meta: { title: '用户管理', requiresAdmin: true },
        },
        {
          path: 'builtin',
          name: 'admin-builtin',
          component: () => import('../views/BuiltinMaterialView.vue'),
          meta: { title: '系统内置资料', requiresAdmin: true },
        },
        {
          path: 'categories',
          name: 'admin-categories',
          component: () => import('../views/CategoryView.vue'),
          meta: { title: '资料分类管理', requiresAdmin: true },
        },
        {
          path: 'directions',
          name: 'admin-directions',
          component: () => import('../views/DirectionView.vue'),
          meta: { title: '学习方向管理', requiresAdmin: true },
        },
        {
          path: 'prompts',
          name: 'admin-prompts',
          component: () => import('../views/PromptView.vue'),
          meta: { title: 'Prompt 模板管理', requiresAdmin: true },
        },
        {
          path: 'logs',
          name: 'admin-logs',
          component: () => import('../views/AILogView.vue'),
          meta: { title: 'AI 调用日志', requiresAdmin: true },
        },
      ],
    },
    // ---------- 普通用户：学习主线 + 个人模型配置 + 自己的 AI 日志 ----------
    {
      path: '/',
      component: () => import('../layouts/MainLayout.vue'),
      meta: { requiresStudent: true },
      children: [
        { path: '', redirect: '/dashboard' },
        {
          path: 'dashboard',
          name: 'dashboard',
          component: () => import('../views/DashboardView.vue'),
          meta: { title: '首页' },
        },
        {
          path: 'goals',
          name: 'goals',
          component: () => import('../views/GoalsView.vue'),
          meta: { title: '我的目标' },
        },
        {
          path: 'goals/:id',
          name: 'goal-detail',
          component: () => import('../views/GoalDetailView.vue'),
          meta: { title: '目标详情' },
        },
        {
          path: 'learn',
          name: 'learn',
          component: () => import('../views/LearnView.vue'),
          meta: { title: '学习中心' },
        },
        {
          path: 'materials',
          name: 'materials',
          component: () => import('../views/MaterialsView.vue'),
          meta: { title: '资料库' },
        },
        {
          path: 'plans',
          name: 'plans',
          component: () => import('../views/PlansView.vue'),
          meta: { title: '学习计划' },
        },
        {
          path: 'checkins',
          name: 'checkins',
          component: () => import('../views/CheckinsView.vue'),
          meta: { title: '每日任务打卡' },
        },
        {
          path: 'reviews',
          name: 'reviews',
          component: () => import('../views/ReviewsView.vue'),
          meta: { title: 'AI 复盘' },
        },
        {
          path: 'chat',
          name: 'chat',
          component: () => import('../views/ChatView.vue'),
          meta: { title: 'AI 助手' },
        },
        {
          path: 'manager/ai-model',
          name: 'my-model',
          component: () => import('../views/AIModelView.vue'),
          meta: { title: 'AI模型配置' },
        },
        {
          path: 'manager/ai-log',
          name: 'my-ai-log',
          component: () => import('../views/AILogView.vue'),
          meta: { title: 'AI 调用日志' },
        },
      ],
    },
    // 旧的地址兼容：管理员常用链接跳转到新的后台路径
    { path: '/manager/direction', redirect: '/admin/directions' },
    { path: '/manager/material-category', redirect: '/admin/categories' },
    { path: '/manager/prompt', redirect: '/admin/prompts' },
    { path: '/manager/user', redirect: '/admin/users' },
    { path: '/:pathMatch(.*)*', redirect: '/dashboard' },
  ],
})

function localIsAdmin(): boolean {
  const raw = sessionStorage.getItem(USER_KEY)
  if (!raw) return false
  try {
    return (JSON.parse(raw) as { role?: string }).role === 'admin'
  } catch {
    return false
  }
}

router.beforeEach((to) => {
  const token = sessionStorage.getItem(TOKEN_KEY)
  if (!to.meta.public && !token) {
    return { path: '/login', query: { redirect: to.fullPath } }
  }
  const isAdmin = localIsAdmin()
  if (to.meta.public && token && to.path === '/login') {
    return { path: isAdmin ? '/admin' : '/dashboard' }
  }
  // 后端会按 Token 角色再次校验（管理员访问学习接口 403，普通用户访问管理接口 404），这里只是体验优化。
  if (to.matched.some((r) => r.meta.requiresAdmin) && !isAdmin) {
    return { path: '/dashboard' }
  }
  if (to.matched.some((r) => r.meta.requiresStudent) && isAdmin) {
    return { path: to.path === '/manager/ai-log' ? '/admin/logs' : '/admin' }
  }
  return true
})

router.afterEach((to) => {
  const t = to.meta.title as string | undefined
  document.title = t ? `${t} · 知页 StudyLeaf` : '知页 StudyLeaf'
})

export default router
