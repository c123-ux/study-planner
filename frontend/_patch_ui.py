"""一次性补丁：前端改名 + 面包屑 + 普通用户可见 AI 配置/日志。

- 「工作台」「系统首页」→「首页」
- 顶部平铺导航 → 面包屑「首页 / 当前页名」
- AI模型配置、AI调用日志 对所有用户可见（路由 requiresAdmin 移除 + 侧边菜单移出 admin 组）
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent / "src"


def patch(path: Path, pairs: list[tuple[str, str]]) -> None:
    text = path.read_text(encoding="utf-8")
    for i, (old, new) in enumerate(pairs, 1):
        n = text.count(old)
        if n != 1:
            raise SystemExit(f"{path.name} 替换 {i} 命中 {n} 次（应为 1），终止：{old[:70]!r}")
        text = text.replace(old, new, 1)
    path.write_text(text, encoding="utf-8")
    print(f"OK {path.name}: {len(pairs)} 处")


# ---------- router/index.ts ----------
patch(ROOT / "router" / "index.ts", [
    ("meta: { title: '工作台' },", "meta: { title: '首页' },"),
    ("          component: () => import('../views/AIModelView.vue'),\n          meta: { title: 'AI模型配置', requiresAdmin: true },",
     "          component: () => import('../views/AIModelView.vue'),\n          meta: { title: 'AI模型配置' },"),
    ("          component: () => import('../views/AILogView.vue'),\n          meta: { title: 'AI 调用日志', requiresAdmin: true },",
     "          component: () => import('../views/AILogView.vue'),\n          meta: { title: 'AI 调用日志' },"),
])

# ---------- layouts/MainLayout.vue ----------
patch(ROOT / "layouts" / "MainLayout.vue", [
    # 删掉平铺导航数据
    ("const navItems = [\n  { path: '/dashboard', label: '工作台' },\n  { path: '/goals', label: '我的目标' },\n  { path: '/materials', label: '资料库' },\n  { path: '/chat', label: 'AI 助手' },\n  { path: '/reviews', label: '复盘' },\n]\n\n", ""),
    # 侧边首页改名
    ("{ path: '/dashboard', label: '系统首页', icon: 'House' },", "{ path: '/dashboard', label: '首页', icon: 'House' },"),
    # AI 配置/日志从 admin 组移到公共组
    ("// 管理模块：仅管理员可见\nconst adminItems = [\n  { path: '/manager/direction', label: '学习方向管理', icon: 'Compass' },\n  { path: '/manager/material-category', label: '资料分类管理', icon: 'Files' },\n  { path: '/manager/ai-model', label: 'AI模型配置', icon: 'Cpu' },\n  { path: '/manager/prompt', label: 'Prompt模板管理', icon: 'Document' },\n  { path: '/manager/ai-log', label: 'AI调用日志', icon: 'DataLine' },\n  { path: '/manager/user', label: '用户管理', icon: 'User' },\n]\n\nconst sideItems = computed(() => (auth.isAdmin ? [...studyItems, ...adminItems] : studyItems))",
     "// 所有用户可见的工具模块\nconst toolItems = [\n  { path: '/manager/ai-model', label: 'AI模型配置', icon: 'Cpu' },\n  { path: '/manager/ai-log', label: 'AI调用日志', icon: 'DataLine' },\n]\n\n// 管理模块：仅管理员可见\nconst adminItems = [\n  { path: '/manager/direction', label: '学习方向管理', icon: 'Compass' },\n  { path: '/manager/material-category', label: '资料分类管理', icon: 'Files' },\n  { path: '/manager/prompt', label: 'Prompt模板管理', icon: 'Document' },\n  { path: '/manager/user', label: '用户管理', icon: 'User' },\n]\n\nconst sideItems = computed(() => (auth.isAdmin ? [...studyItems, ...toolItems, ...adminItems] : [...studyItems, ...toolItems]))"),
    # active 状态 + 面包屑计算属性
    ("const activeTop = computed(() => normalize(route.path))\nconst activeSide = computed(() => normalize(route.path))",
     "const activeSide = computed(() => normalize(route.path))\nconst isHome = computed(() => route.path === '/dashboard' || route.path === '/')\nconst currentTitle = computed(() => (route.meta.title as string) || '')"),
    # 模板：平铺导航 → 面包屑
    ("        <nav class=\"topnav\">\n          <router-link\n            v-for=\"item in navItems\"\n            :key=\"item.path\"\n            :to=\"item.path\"\n            class=\"topnav-item\"\n            :class=\"{ active: activeTop === item.path }\"\n          >\n            {{ item.label }}\n          </router-link>\n        </nav>",
     "        <nav class=\"topnav\">\n          <el-breadcrumb separator=\"/\" class=\"crumb\">\n            <el-breadcrumb-item :to=\"{ path: '/dashboard' }\">首页</el-breadcrumb-item>\n            <el-breadcrumb-item v-if=\"!isHome\">{{ currentTitle }}</el-breadcrumb-item>\n          </el-breadcrumb>\n        </nav>"),
    # CSS：平铺导航样式 → 面包屑样式
    (".topnav { display: flex; align-items: center; gap: var(--s1); }\n.topnav-item {\n  position: relative;\n  padding: var(--s2) var(--s3);\n  border-radius: var(--r-row);\n  font-size: 14px;\n  color: var(--t2);\n  transition: color var(--dur) var(--ease);\n}\n.topnav-item:hover { color: var(--ink); }\n.topnav-item.active { color: var(--accent); font-weight: 600; }\n.topnav-item.active::after {\n  content: '';\n  position: absolute;\n  left: var(--s3);\n  right: var(--s3);\n  bottom: -1px;\n  height: 2px;\n  background: var(--accent);\n  border-radius: 1px;\n}",
     ".topnav { display: flex; align-items: center; }\n.crumb { font-size: 14px; }\n.crumb :deep(.el-breadcrumb__inner) { color: var(--t2); font-weight: 400; }\n.crumb :deep(.el-breadcrumb__inner.is-link):hover { color: var(--accent); }\n.crumb :deep(.el-breadcrumb__item:last-child .el-breadcrumb__inner) { color: var(--ink); font-weight: 600; }"),
])

# ---------- CheckinsView.vue 文案 ----------
patch(ROOT / "views" / "CheckinsView.vue", [
    ("按目标列出学习任务，完成后打卡并记录一句心得。工作台也能快速打卡今日任务。",
     "按目标列出学习任务，完成后打卡并记录一句心得。首页也能快速打卡今日任务。"),
    ("<el-button @click=\"router.push('/dashboard')\">回工作台</el-button>",
     "<el-button @click=\"router.push('/dashboard')\">回首页</el-button>"),
])

print("全部前端补丁完成")
