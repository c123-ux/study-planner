# DESIGN.md — AI 学习计划助手 · 温暖纸质学习风

> 本文件是本项目的**视觉常量唯一来源**。所有页面、组件只引用 `src/style.css` 里由这里派生的 CSS 变量，禁止散落硬编码颜色。
> 改版模式：Redesign - Overhaul（换掉整套视觉语言，保留功能、路由、文案结构、交互逻辑）。
> 方向一句话：像一本在用的手册，有温度、不像办公后台。

---

## 1. Design Read

Redesign of a personal study planner for self-learners, with a warm paper-and-ink language, leaning toward native CSS + Element Plus + a serif/sans pairing.

## 2. 方向（五条，用户已确认，不再变更）

- **Product**：给自学者——把一份资料拆成每天做得完的任务，靠打卡往前推。
- **Character**：温暖、克制、有笔迹感。
- **World**：书桌与纸。米白纸面、浅褐卡纸、棕褐墨水。
- **Moments**：①登录页右侧的示例书页（D1–D4 + 今天书签线）；②工作台的连续打卡日历格（7 个墨点）。
- **Signature**：**2px 书签线**标记「今天」，在计划表当前行、今日任务卡、日历格今日格三处位置一致、颜色一致（`#8B6F47`）。

## 3. 调色板（精确色值，照抄）

| 角色 | 色值 | 用途 |
| --- | --- | --- |
| 页面底 | `#F5F1E8` | 全局背景 |
| 侧栏底 | `#EDE6D6` | 左侧导航 + 顶栏底色 |
| 侧栏选中 | `#DCD2BC` | 当前导航项 |
| 卡片底 | `#FFFDF8` | 所有卡片、弹窗、输入框 |
| 边框 | `#E0D7C4` | 一切 1px 细线 |
| 主文字 | `#3D3428` | 标题、正文 |
| 次文字 | `#8B7F6B` | 说明、元信息、占位符 |
| 强调（棕褐） | `#8B6F47` | 主按钮、进度条、选中、书签线、今天 |
| 完成（墨绿） | `#4A6B5A` | 仅作状态墨点、完成勾选 |
| 待办（琥珀棕） | `#A8703C` | 仅作状态墨点、待办标记 |

**严禁**：渐变、发光、彩色大色块、emoji 图标、700 字重、彩色阴影、霓虹边框。
状态色只用于小圆点/小勾，绝不铺满背景或大面积色块。

## 4. 字体

- 标题：`Georgia, 'Noto Serif SC', serif`
- 正文：`system-ui, 'Segoe UI', 'Microsoft YaHei', sans-serif`
- 字重：400 / 500，最多 600
- 字号阶梯：12 / 14 / 16 / 20 / 28 / 32（px）
- 数字：`font-variant-numeric: tabular-nums`

## 5. 组件规范

- 侧栏宽 240px；内容区最大 1440px
- 间距 4px 网格：4 / 8 / 12 / 16 / 20 / 24 / 32 / 40
- 卡片圆角 12–16px；按钮圆角 8px；边框一律 1px `#E0D7C4`
- 任务行用细分隔线分组，不嵌套卡片
- 输入框、选择器、表格、弹窗统一用 Element Plus 组件，通过 CSS 变量改色
- 交互：hover 仅变底色/边框色（140ms），按下可 0.98 微缩；无循环动画、无位移动画

## 6. 页面清单

1. 登录页（含注册切换）— 左示例书页 / 右暖底白卡表单
2. 工作台 Dashboard — 今天 · M 月 D 日 · 星期X + 今日任务 + 连续打卡日历格 + AI 建议
3. 我的目标 Goals — 目标卡片网格 + 新建/编辑弹窗 + 删除预览弹窗
4. 目标详情 GoalDetail — 四标签页（计划 / 资料知识点 / 打卡 / 复盘）
5. 资料库 Materials — 按目标分组的资料表
6. AI 复盘 Reviews — 全局复盘列表
7. 设置 Settings — 账号信息 + 运行环境

## 7. 设计令牌派生（src/style.css 中的变量名）

```
--paper: #F5F1E8        --sidebar: #EDE6D6      --sidebar-active: #DCD2BC
--card: #FFFDF8         --line: #E0D7C4         --ink: #3D3428
--ink-2: #8B7F6B        --accent: #8B6F47       --accent-soft: #EFE6D6
--done: #4A6B5A         --todo: #A8703C
--s1..--s10: 4/8/12/16/20/24/32/40 px
--r-control: 8px        --r-card: 14px          --r-panel: 16px
--font-serif / --font-sans
--ease: cubic-bezier(0.22,1,0.36,1)   --dur: 140ms
```
