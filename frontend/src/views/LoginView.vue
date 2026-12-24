<script setup lang="ts">
import { reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, type FormInstance, type FormRules } from 'element-plus'
import { useAuthStore } from '../stores/auth'
import ThemePicker from '../components/ThemePicker.vue'

const auth = useAuthStore()
const router = useRouter()
const route = useRoute()

const mode = ref<'login' | 'register'>('login')
const formRef = ref<FormInstance>()
const form = reactive({ username: '', password: '', password2: '' })
// 密码明文/密文切换：用「显示 / 隐藏」文字，比眼睛图标更贴近纸质手册风
const pwdVisible = ref(false)
const pwd2Visible = ref(false)

// 页眉日期：2026 年 12 月 13 日 · 星期日
const _now = new Date()
const dateText = `${_now.getFullYear()} 年 ${_now.getMonth() + 1} 月 ${_now.getDate()} 日 · 星期${
  '日一二三四五六'[_now.getDay()]
}`

const rules: FormRules = {
  username: [
    { required: true, message: '请输入用户名', trigger: 'blur' },
    { min: 2, max: 32, message: '用户名 2-32 个字符', trigger: 'blur' },
    {
      pattern: /^[A-Za-z0-9_\-\u4e00-\u9fa5]+$/,
      message: '只能用中英文、数字、下划线或短横线',
      trigger: 'blur',
    },
  ],
  password: [
    { required: true, message: '请输入密码', trigger: 'blur' },
    { min: 6, max: 64, message: '密码长度 6 到 64 位', trigger: 'blur' },
  ],
  password2: [
    {
      validator: (_r: any, value: string, cb: (e?: Error) => void) => {
        if (mode.value === 'register' && value !== form.password) {
          cb(new Error('两次输入的密码不一致'))
        } else cb()
      },
      trigger: 'blur',
    },
  ],
}

async function submit() {
  if (!formRef.value) return
  const ok = await formRef.value.validate().catch(() => false)
  if (!ok) return

  try {
    if (mode.value === 'register') {
      await auth.register(form.username.trim(), form.password)
      ElMessage.success('注册成功，正在帮你登录')
    }
    const user = await auth.login(form.username.trim(), form.password)
    ElMessage.success(`登录成功，${user.username}`)
    const q = (route.query.redirect as string) || ''
    const redirect = user.role === 'admin'
      ? '/admin'
      : (q && q !== '/login' && q.startsWith('/') && !q.startsWith('/admin') ? q : '/dashboard')
    router.replace(redirect)
    // 兜底：极少数情况下路由替换未落地时强制跳转，避免停在登录页
    setTimeout(() => {
      if (location.hash.includes('/login')) window.location.replace('#' + redirect)
    }, 400)
  } catch {
    /* 错误提示已由 axios 拦截器统一处理 */
  }
}

function setMode(next: 'login' | 'register') {
  if (mode.value === next) return
  mode.value = next
  form.password = ''
  form.password2 = ''
  pwdVisible.value = false
  pwd2Visible.value = false
  formRef.value?.clearValidate()
}
</script>

<template>
  <div class="login-page">
    <!-- ===== 左半：手册封面 ===== -->
    <section class="login-left">
      <div class="left-top">
        <div class="brand">
          <img class="brand-icon" src="../assets/brand-icon.png" alt="知页 StudyLeaf" />
          <span class="brand-name">知页</span>
          <span class="brand-divider">|</span>
          <span class="brand-latin">StudyLeaf</span>
        </div>
        <span class="today">{{ dateText }}</span>
      </div>

      <div class="hero">
        <span class="eyebrow">STUDY PLANNER · 学习计划</span>
        <h1 class="headline">把一份资料<br />拆成每天<em>做得完</em>的任务</h1>
        <p class="subline">上传、提取、排期、打卡、复盘。一天一格，往前推。</p>

        <!-- 示例：一页计划表，第三行夹着书签 -->
        <div class="sheet-shell">
          <div class="sample-sheet">
            <div class="sample-head">
              <span>示例 · 7 天计划</span>
              <b>第 3 天 / 共 7 天</b>
            </div>
            <div class="sample-row is-done">
              <span class="sample-day">D1</span>
              <span class="sample-text">读第 1 章 · 写下三个问题</span>
              <span class="sample-check">
                <svg viewBox="0 0 10 10"><path d="M2 5.2 L4.2 7.4 L8 3" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" /></svg>
              </span>
            </div>
            <div class="sample-row is-done">
              <span class="sample-day">D2</span>
              <span class="sample-text">整理第 1 章笔记</span>
              <span class="sample-check">
                <svg viewBox="0 0 10 10"><path d="M2 5.2 L4.2 7.4 L8 3" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" /></svg>
              </span>
            </div>
            <div class="sample-row is-today">
              <span class="sample-day">D3</span>
              <span class="sample-text">做第 2 章课后题</span>
              <span class="sample-flag">今天</span>
            </div>
            <div class="sample-row">
              <span class="sample-day">D4</span>
              <span class="sample-text">回看错题</span>
            </div>
            <div class="sample-foot">
              <span class="sample-progress-label">本周进度</span>
              <div class="sample-progress-bar"><i /></div>
              <span class="sample-progress-val">3 / 7</span>
            </div>
          </div>
        </div>
      </div>

      <div class="steps">
        <span class="step"><b>01</b> 上传资料</span>
        <i class="step-line" />
        <span class="step"><b>02</b> 拆成任务</span>
        <i class="step-line" />
        <span class="step"><b>03</b> 每天打卡</span>
      </div>
    </section>

    <!-- ===== 右半：登录 / 注册 ===== -->
    <section class="login-right">
      <div class="form-shell">
        <div class="form-card">
          <span class="card-ribbon" />

          <!-- 登录 / 注册：纸质分段控件 -->
          <div class="mode-tabs" role="tablist">
            <button
              type="button"
              role="tab"
              :aria-selected="mode === 'login'"
              :class="{ active: mode === 'login' }"
              @click="setMode('login')"
            >
              登录
            </button>
            <button
              type="button"
              role="tab"
              :aria-selected="mode === 'register'"
              :class="{ active: mode === 'register' }"
              @click="setMode('register')"
            >
              注册
            </button>
          </div>

          <h2 class="form-title">{{ mode === 'login' ? '欢迎回来' : '创建新账号' }}</h2>
          <p class="form-desc">
            {{ mode === 'login' ? '用你的账号继续今天的那一格' : '注册后自动登录（仅创建普通用户）' }}
          </p>

          <el-form
            ref="formRef"
            :model="form"
            :rules="rules"
            label-position="top"
            hide-required-asterisk
            @submit.prevent="submit"
          >
            <el-form-item label="用户名" prop="username">
              <el-input v-model="form.username" placeholder="2-32 个字符" prefix-icon="User" clearable />
            </el-form-item>
            <el-form-item label="密码" prop="password">
              <el-input
                v-model="form.password"
                :type="pwdVisible ? 'text' : 'password'"
                placeholder="至少 6 位"
                prefix-icon="Lock"
                @keyup.enter="submit"
              >
                <template #suffix>
                  <span class="pwd-toggle" @click="pwdVisible = !pwdVisible">
                    {{ pwdVisible ? '隐藏' : '显示' }}
                  </span>
                </template>
              </el-input>
            </el-form-item>
            <el-form-item
              label="确认密码"
              prop="password2"
              :class="{ 'confirm-hidden': mode === 'login' }"
              :aria-hidden="mode === 'login'"
            >
              <el-input
                v-model="form.password2"
                :type="pwd2Visible ? 'text' : 'password'"
                placeholder="再输一次"
                prefix-icon="Lock"
                @keyup.enter="submit"
              >
                <template #suffix>
                  <span class="pwd-toggle" @click="pwd2Visible = !pwd2Visible">
                    {{ pwd2Visible ? '隐藏' : '显示' }}
                  </span>
                </template>
              </el-input>
            </el-form-item>

            <el-button
              type="primary"
              class="submit-btn"
              :loading="auth.loading"
              @click="submit"
            >
              <span class="submit-label">{{ mode === 'login' ? '登 录' : '注册并登录' }}</span>
              <el-icon v-if="!auth.loading" class="submit-arrow"><ArrowRight /></el-icon>
            </el-button>
          </el-form>

        </div>
      </div>

      <!-- 外观主题：登录页与登录后共用同一套选择 -->
      <div class="appearance">
        <span class="appearance-label">外观</span>
        <ThemePicker />
      </div>
    </section>
  </div>
</template>

<style scoped>
.login-page {
  display: flex;
  min-height: 100vh;
  background: var(--paper-soft);
}

/* ========== 左半：手册封面 ========== */
.login-left {
  flex: 1.15;
  position: relative;
  overflow: hidden;
  padding: 48px 72px 40px;
  background: var(--sidebar);
  border-right: 1px solid var(--line);
  display: flex;
  flex-direction: column;
  justify-content: space-between;
}
/* 纸张点阵纹理 */
.login-left::before {
  content: '';
  position: absolute;
  inset: 0;
  background-image: radial-gradient(color-mix(in srgb, var(--ink) 6%, transparent) 1px, transparent 1px);
  background-size: 18px 18px;
  pointer-events: none;
}
/* 右下角同心圆水印 */
.login-left::after {
  content: '';
  position: absolute;
  right: -200px;
  bottom: -240px;
  width: 620px;
  height: 620px;
  border-radius: 50%;
  border: 1px solid color-mix(in srgb, var(--ink) 6%, transparent);
  box-shadow:
    0 0 0 100px color-mix(in srgb, var(--ink) 1.8%, transparent),
    0 0 0 200px color-mix(in srgb, var(--ink) 1.2%, transparent);
  pointer-events: none;
}
.login-left > * { position: relative; z-index: 1; }

.left-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--s4);
}

.brand { display: flex; align-items: center; gap: var(--s2); }
.brand-icon { width: 28px; height: 28px; border-radius: 7px; display: block; }
.brand-name { font-size: 16px; font-weight: 600; color: var(--ink); }
.brand-divider { color: var(--t3); font-size: 12px; margin: 0 2px; }
.brand-latin { font-size: 11px; letter-spacing: 0.18em; text-transform: uppercase; color: var(--t3); }
.today { font-size: 12.5px; color: var(--t3); letter-spacing: 0.04em; font-variant-numeric: tabular-nums; }

.hero { max-width: 520px; }
.eyebrow {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  font-size: 11px;
  letter-spacing: 0.24em;
  text-transform: uppercase;
  color: var(--accent);
  font-weight: 600;
  margin-bottom: var(--s5);
}
.eyebrow::before { content: ''; width: 34px; height: 1px; background: var(--accent); opacity: 0.6; }

.headline {
  font-family: var(--font-serif);
  font-size: 44px;
  line-height: 1.32;
  font-weight: 600;
  letter-spacing: -0.01em;
  margin: 0 0 var(--s4);
  color: var(--ink);
}
/* 「做得完」下的一道淡墨线 */
.headline em {
  font-style: normal;
  background: linear-gradient(
    transparent 70%,
    color-mix(in srgb, var(--accent) 22%, transparent) 70%,
    color-mix(in srgb, var(--accent) 22%, transparent) 94%,
    transparent 94%
  );
  padding: 0 2px;
}

.subline {
  color: var(--t2);
  font-size: 14px;
  line-height: 1.8;
  margin: 0 0 var(--s8);
  max-width: 420px;
}

/* 双层嵌套：外托盘 + 内纸张 */
.sheet-shell {
  max-width: 470px;
  padding: 6px;
  border-radius: 22px;
  background: color-mix(in srgb, var(--ink) 4.5%, transparent);
  border: 1px solid var(--line-soft);
}
.sample-sheet {
  background: var(--paper);
  border: 1px solid var(--line-soft);
  border-radius: 17px;
  overflow: hidden;
  box-shadow: inset 0 1px 1px color-mix(in srgb, #fff 90%, transparent),
    0 18px 40px -34px color-mix(in srgb, var(--ink) 40%, transparent);
}
.sample-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 13px 18px 11px;
  border-bottom: 1px solid var(--line-soft);
  font-size: 11.5px;
  color: var(--t3);
  letter-spacing: 0.04em;
}
.sample-head b { color: var(--t2); font-weight: 500; font-variant-numeric: tabular-nums; }
.sample-row {
  position: relative;
  display: flex;
  align-items: center;
  gap: var(--s4);
  padding: 14px 18px;
  border-bottom: 1px solid var(--line-soft);
  font-size: 14px;
  color: var(--t2);
}
.sample-row.is-done .sample-text { color: var(--t3); }
.sample-check {
  width: 16px;
  height: 16px;
  flex: none;
  border-radius: 50%;
  border: 1.5px solid var(--dot-done);
  color: var(--dot-done);
  display: flex;
  align-items: center;
  justify-content: center;
}
.sample-check svg { width: 8px; height: 8px; display: block; }
.sample-row.is-today {
  background: var(--accent-soft);
  color: var(--ink);
  font-weight: 500;
}
/* 签名细节：2px 竖线标记「今天」 */
.sample-row.is-today::before {
  content: '';
  position: absolute;
  left: 0;
  top: 11px;
  bottom: 11px;
  width: 2px;
  border-radius: 1px;
  background: var(--accent);
}
.sample-day {
  width: 28px;
  flex: none;
  font-family: var(--font-serif);
  font-size: 13.5px;
  font-variant-numeric: tabular-nums;
  color: var(--t3);
}
.sample-row.is-today .sample-day { color: var(--accent); font-weight: 600; }
.sample-text { flex: 1; }
.sample-flag {
  font-size: 11.5px;
  color: var(--accent);
  border: 1px solid color-mix(in srgb, var(--accent) 32%, transparent);
  border-radius: 999px;
  padding: 2px 10px;
}
.sample-foot {
  display: flex;
  align-items: center;
  gap: var(--s3);
  padding: 12px 18px 14px;
  border-top: 1px solid var(--line-soft);
  font-size: 11.5px;
  color: var(--t3);
}
.sample-progress-label { flex: none; }
.sample-progress-bar {
  flex: 1;
  height: 4px;
  border-radius: 2px;
  background: var(--line-soft);
  overflow: hidden;
}
.sample-progress-bar i { display: block; width: 43%; height: 100%; background: var(--dot-done); border-radius: 2px; }
.sample-progress-val { flex: none; font-variant-numeric: tabular-nums; }

/* 底部三步 */
.steps {
  display: flex;
  align-items: center;
  gap: var(--s3);
  font-size: 12.5px;
  color: var(--t3);
}
.step { display: inline-flex; align-items: center; gap: 6px; white-space: nowrap; }
.step b {
  font-family: var(--font-serif);
  font-weight: 600;
  color: var(--accent);
  font-variant-numeric: tabular-nums;
}
.step-line { width: 70px; height: 0; border-top: 1px dashed var(--line); }

/* ========== 右半：表单 ========== */
.login-right {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: var(--s8);
  background:
    radial-gradient(640px 400px at 68% 32%, color-mix(in srgb, var(--accent) 5%, transparent), transparent 70%),
    var(--paper-soft);
}

.form-shell {
  width: 420px;
  max-width: 100%;
  padding: 6px;
  border-radius: 26px;
  background: color-mix(in srgb, var(--ink) 3.5%, transparent);
  border: 1px solid var(--line-soft);
}
.form-card {
  position: relative;
  background: var(--paper);
  border: 1px solid var(--line-soft);
  border-radius: 21px;
  padding: 40px 38px 34px;
  box-shadow: inset 0 1px 1px color-mix(in srgb, #fff 90%, transparent),
    0 30px 60px -44px color-mix(in srgb, var(--ink) 50%, transparent);
}

/* 卡片顶上的书签丝带 */
.card-ribbon {
  position: absolute;
  top: -1px;
  right: 38px;
  width: 18px;
  height: 38px;
  background: linear-gradient(180deg, var(--accent-hover), var(--accent-press));
  clip-path: polygon(0 0, 100% 0, 100% 100%, 50% 76%, 0 100%);
  opacity: 0.9;
}

/* 分段控件：登录 / 注册 */
.mode-tabs {
  display: inline-flex;
  padding: 3px;
  border-radius: 10px;
  background: var(--paper-soft);
  border: 1px solid var(--line-soft);
  margin-bottom: var(--s6);
}
.mode-tabs button {
  border: none;
  background: none;
  padding: 6px 20px;
  font-size: 13.5px;
  font-family: var(--font-sans);
  color: var(--t2);
  border-radius: 8px;
  cursor: pointer;
  transition: background var(--dur) var(--ease), color var(--dur) var(--ease);
}
.mode-tabs button.active {
  background: var(--paper);
  color: var(--ink);
  font-weight: 600;
  box-shadow: 0 1px 2px color-mix(in srgb, var(--ink) 14%, transparent);
}

.form-title { font-size: 26px; margin: 0; color: var(--ink); letter-spacing: 0.02em; }
.form-desc { color: var(--t2); font-size: 13px; margin: 6px 0 var(--s6); }

/* 表单细节：小圆点标记 + 内嵌暖底输入框 */
:deep(.el-form-item) { margin-bottom: 18px; }
/* 确认密码栏在登录态下保留占位但不可见：切换登录/注册时卡片高度和位置完全不变 */
:deep(.el-form-item.confirm-hidden) {
  visibility: hidden;
  pointer-events: none;
}
/* Element Plus 给输入框前后缀图标设了 transition: all .3s，
   不改掉的话隐藏时图标和「显示」会拖 0.3 秒才消失，看上去像卡了一下 */
:deep(.el-form-item.confirm-hidden),
:deep(.el-form-item.confirm-hidden *) {
  transition: none !important;
  animation: none !important;
}
:deep(.el-form-item__label) {
  font-size: 12.5px;
  color: var(--t2);
  padding-bottom: 6px;
  letter-spacing: 0.02em;
}
:deep(.el-form-item__label)::before {
  content: '·';
  color: var(--dot-todo);
  font-weight: 700;
  margin-right: 4px;
}
:deep(.el-input__wrapper) {
  background: var(--paper-soft) !important;
  box-shadow: 0 0 0 1px var(--line) inset !important;
  border-radius: 10px;
  height: 46px;
  padding: 0 14px;
  transition: box-shadow var(--dur) var(--ease), background var(--dur) var(--ease);
}
:deep(.el-input__wrapper.is-focus) {
  background: var(--paper) !important;
  box-shadow: 0 0 0 1px var(--accent) inset, 0 0 0 3px var(--accent-soft) !important;
}
:deep(.el-input__inner) { font-size: 14px; }
:deep(.el-input__prefix) { color: var(--t3); }
.pwd-toggle {
  font-size: 12px;
  color: var(--t3);
  cursor: pointer;
  user-select: none;
  padding-left: 6px;
}
.pwd-toggle:hover { color: var(--accent); }

.submit-btn {
  position: relative;
  width: 100%;
  height: 46px;
  margin-top: 6px;
  border-radius: 10px;
  font-size: 14.5px;
}
/* 文字按“墨迹”真正居中：去掉最后一个字后面的字距，避免整体偏左 */
.submit-label { letter-spacing: 0.32em; margin-right: -0.32em; }
/* 箭头脱离文档流贴右侧，不再把文字往左挤 */
.submit-arrow {
  position: absolute;
  right: 16px;
  top: 50%;
  transform: translateY(-50%);
  margin-left: 0;
  font-size: 14px;
}

/* 外观主题 + 版本号 */
.appearance {
  display: flex;
  align-items: center;
  gap: var(--s2);
  margin-top: var(--s6);
}
.appearance-label { font-size: 11.5px; color: var(--t3); letter-spacing: 0.08em; }

@media (max-width: 900px) {
  .login-left { display: none; }
  .login-right { min-height: 100vh; }
}
</style>
