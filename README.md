# 知页 StudyLeaf

把一份学习资料拆成每天能完成的任务：上传资料 / 关联内置资料 → AI 提取知识点、生成按天学习计划 → 每天打卡、专注计时 → AI 阶段复盘，全流程可追踪。

项目包含两个客户端，共用同一套 FastAPI 后端：

- **桌面端**：Vue 3 + Element Plus + Vite（浏览器 / Electron 桌面壳）
- **手机端**：uni-app（Vue 3）编译为微信小程序
- **后端**：FastAPI + SQLAlchemy + MySQL，支持 SSE 流式 AI 回答、用户自定义模型、AI 调用日志

## 功能界面预览

### 桌面端 · 用户端

| 学习目标 | 学习资料 |
|---|---|
| <img src="docs/screenshots/desktop/03-goals.png" width="460" /> | <img src="docs/screenshots/desktop/05-materials.png" width="460" /> |
| **学习计划** | **每日任务打卡** |
| <img src="docs/screenshots/desktop/06-plans.png" width="460" /> | <img src="docs/screenshots/desktop/07-checkins.png" width="460" /> |
| **学习中心** | **AI 阶段复盘** |
| <img src="docs/screenshots/desktop/08-learn.png" width="460" /> | <img src="docs/screenshots/desktop/09-reviews.png" width="460" /> |

### 桌面端 · 管理后台

| 系统内置资料 | 资料分类管理 |
|---|---|
| <img src="docs/screenshots/desktop/15-admin-builtin.png" width="460" /> | <img src="docs/screenshots/desktop/16-admin-categories.png" width="460" /> |
| **学习方向管理** | **Prompt 模板管理** |
| <img src="docs/screenshots/desktop/17-admin-directions.png" width="460" /> | <img src="docs/screenshots/desktop/18-admin-prompts.png" width="460" /> |

### 手机端（微信小程序）

| 学习目标 | 学习资料 | 学习计划 |
|---|---|---|
| <img src="docs/screenshots/mobile/03-goals.png" width="220" /> | <img src="docs/screenshots/mobile/04-materials.png" width="220" /> | <img src="docs/screenshots/mobile/05-plans.png" width="220" /> |
| **每日任务打卡** | **学习中心** | **AI 阶段复盘** |
| <img src="docs/screenshots/mobile/06-checkins.png" width="220" /> | <img src="docs/screenshots/mobile/07-learn.png" width="220" /> | <img src="docs/screenshots/mobile/08-reviews.png" width="220" /> |

## 主要功能

- **学习目标**：设定学习方向、周期与每日投入时长，支持多目标并行管理。
- **资料库**：上传 PDF / Word / TXT / MD，支持关键词、目标、分类组合查找；系统内置资料可关联到目标。
- **AI 提取知识点**：支持整目标批量提取或按单份资料提取，提取结果可在学习中心查看。
- **学习计划**：按天拆分任务，生成每日学习内容与验收标准。
- **每日任务打卡**：日历视图、连续打卡统计、补卡与欠学提醒。
- **学习中心**：知识点学习卡片、AI 讲解、自测、笔记、正计时 / 倒计时专注计时（自定义时长最高 24 小时）。
- **AI 阶段复盘**：基于打卡与学习时长生成阶段总结与下一步建议。
- **AI 助手**：流式回答、图片输入、知识库检索增强，回答只围绕当前问题、不跑题。
- **AI 模型配置**：用户可配置自己的 OpenAI 兼容模型（Base URL / 模型名 / API Key），支持图片输入开关。
- **AI 调用日志**：分页查看成功 / 失败记录，失败时展示详细报错并可一键复制。
- **外观主题**：桌面端与手机端共用 10 套配色（暖纸 / 墨绿 / 藏蓝 / 赤陶 / 灰紫 / 黑白 / 青瓷 / 可可 / 玫瑰 / 暗夜金），一键切换并记住选择。
- **管理后台**：数据概览、用户管理、系统内置资料、资料分类、学习方向、Prompt 模板、AI 调用日志。

## 内置知识库

开箱即用的学习资料库：系统预置 **14,316 份** 已解析的 Markdown 学习资料，累计约 **6,300 万字**，解析完成率 100%，全部可直接检索、关联学习目标并由 AI 提取知识点。

覆盖面从 **小学 → 初中 → 高中 → 中考 / 高考 → 考研 → 大学 → 编程与技术提升**，横跨 K12 九大学科、考研公共课与 408、大学理工科专业课、40+ 编程语言与框架，以及 40 个文 / 理 / 工 / 医 / 经管交叉学科主题。

大致包含这些内容：

- **中小学同步**：小学、初中、高中全科概念与知识点精讲，覆盖语文、数学、英语、物理、化学、生物、政治、历史、地理。
- **中考 / 高考备考**：九大学科概念详解、高频考点、逐题精讲、详解与题库，覆盖选择、填空、解答等题型。
- **考研**：考研数学、英语、政治、计算机 408 与专业课的概念精讲和题库。
- **大学课程**：高等数学、线性代数、概率统计、离散数学、大学物理、大学化学、大学生物、经济学、大学英语，以及计算机核心课（数据结构、操作系统、计算机组成、计算机网络、数据库、编译原理、软件工程）。
- **编程开发**：Python、Java、C / C++ / C#、Go、Rust、Kotlin、PHP、JavaScript / TypeScript 等语言；Web 前端（Vue、React、HTML、CSS）、后端（Django、Flask、FastAPI）、数据库（MySQL、Redis、MongoDB）、AI 与数据科学（PyTorch、TensorFlow、Pandas、NumPy）、工具链（Linux、Docker、Git）等。
- **跨学科专题**：人工智能与机器学习、深度学习与大模型、强化学习、NLP、计算机视觉、网络与信息安全、云计算与分布式、信号与系统、信息论、自动控制、材料科学、机械与土木、电气与能源、环境科学、地球与天文、医学与人体、经济与金融、人文社科、学习方法等 40 个主题。

## 技术栈

| 层 | 技术 |
|---|---|
| 后端 | Python 3 / FastAPI / SQLAlchemy / MySQL / Pydantic |
| 桌面端 | Vue 3 / TypeScript / Vite / Element Plus / Pinia |
| 手机端 | uni-app（Vue 3）/ 微信小程序 |
| AI | OpenAI 兼容接口（流式 SSE）、用户自定义模型配置 |

## 快速开始

### 1. 后端

```bash
cd backend
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt      # Windows
# source .venv/bin/activate && pip install -r requirements.txt   # macOS / Linux

cp .env.example .env        # 填入数据库连接与 JWT_SECRET
python -m uvicorn main:app --host 127.0.0.1 --port 8756
```

### 2. 桌面端

```bash
cd frontend
npm install
npm run build      # 产物在 frontend/dist，由后端同源托管
# 开发模式：npm run dev
```

构建完成后打开 `http://127.0.0.1:8756/`。

### 3. 手机端（微信小程序）

```bash
cd uni-app
npm install
npm run build:mp-weixin
```

用微信开发者工具导入 `uni-app/dist/build/mp-weixin`，在 `uni-app/src/manifest.json` 填入自己的小程序 AppID 后运行。

## 目录结构

```
study-planner/
├── backend/            FastAPI 后端（routers / models / data 内置资料）
├── frontend/           桌面端 Vue 3 前端
├── uni-app/            手机端 uni-app 源码
├── docs/screenshots/   功能界面预览截图
├── branding/           图标等品牌资源
├── desktop.py          桌面端启动入口（Electron 壳）
└── study-planner.spec  PyInstaller 打包配置
```

## 许可证

本项目基于 [MIT License](LICENSE) 开源。
