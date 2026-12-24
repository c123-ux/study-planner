<script setup lang="ts">
import { useThemePage } from '../../utils/theme'
import ThemePicker from '../../components/ThemePicker.vue'
import { ref } from 'vue'
import { homeUrl, login } from '../../utils/auth'
import { api } from '../../utils/api'
const { themeClass } = useThemePage()
const mode = ref<'login' | 'register'>('login')
const username = ref(String(uni.getStorageSync('studyleaf_last_username') || ''))
const password = ref('')
const loading = ref(false)
const errorMsg = ref('')

function switchMode(m: 'login' | 'register') {
  mode.value = m
  errorMsg.value = ''
  password.value = ''
}

async function submit() {
  if (loading.value) return
  if (!username.value.trim() || !password.value) {
    errorMsg.value = '请输入账号和密码'
    return
  }
  if (mode.value === 'register' && password.value.length < 6) {
    errorMsg.value = '密码至少 6 位'
    return
  }
  loading.value = true
  errorMsg.value = ''
  try {
    if (mode.value === 'login') {
      await login(username.value.trim(), password.value)
    } else {
      await api.register(username.value.trim(), password.value)
      await login(username.value.trim(), password.value)
      uni.showToast({ title: '注册成功', icon: 'success' })
    }
    uni.reLaunch({ url: homeUrl() })
  } catch (e: any) {
    errorMsg.value = e?.message || (mode.value === 'login' ? '登录失败' : '注册失败')
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <view class="login-page" :class="themeClass">
    <view class="brand">
      <image class="brand-logo" src="/static/logo.png" mode="aspectFit" />
      <view class="brand-title">知页 StudyLeaf</view>
      <view class="brand-sub">按天推进，把学到的变成做到</view>
    </view>

    <view class="card">
      <view class="tabs">
        <text class="tab" :class="{ active: mode === 'login' }" @click="switchMode('login')">登录</text>
        <text class="tab" :class="{ active: mode === 'register' }" @click="switchMode('register')">注册</text>
      </view>
      <view class="tab-line"></view>

      <view class="field">
        <text class="label">账号</text>
        <input v-model="username" class="input" placeholder="请输入账号" placeholder-class="ph" />
      </view>
      <view class="field">
        <text class="label">密码</text>
        <input v-model="password" class="input" password :placeholder="mode === 'register' ? '至少 6 位' : '请输入密码'" placeholder-class="ph" @confirm="submit" />
      </view>

      <view v-if="errorMsg" class="err">{{ errorMsg }}</view>

      <button class="submit" :disabled="loading" @click="submit">
        <view v-if="loading" class="loading-row">
          <view class="spinner"></view>
          <text>{{ mode === 'login' ? '正在登录，请稍后' : '正在注册，请稍后' }}</text>
        </view>
        <text v-else>{{ mode === 'login' ? '登录' : '注册并进入' }}</text>
      </button>

    </view>

    <view class="theme-row">
      <text class="theme-label">外观</text>
      <ThemePicker />
    </view>
  </view>
</template>

<style scoped>
.login-page { min-height: 100vh; padding: 70rpx 40rpx 60rpx; display: flex; flex-direction: column; }
.brand { text-align: center; margin-bottom: 48rpx; }
.brand-logo { width: 176rpx; height: 176rpx; margin: 0 auto 20rpx; display: block; }
.brand-title { font-size: 42rpx; font-weight: 700; color: var(--ink); }
.brand-sub { margin-top: 10rpx; font-size: 25rpx; color: var(--t2); }
.card { background: var(--paper); border: 1rpx solid var(--line); border-radius: 24rpx; padding: 16rpx 32rpx 36rpx; }
.tabs { display: flex; gap: 48rpx; padding: 18rpx 8rpx 12rpx; }
.tab { font-size: 30rpx; color: var(--t3); padding-bottom: 12rpx; }
.tab.active { color: var(--accent); font-weight: 700; }
.tab-line { height: 1rpx; background: var(--line); margin-bottom: 28rpx; }
.field { margin-bottom: 26rpx; }
.label { display: block; font-size: 25rpx; color: var(--t2); margin-bottom: 10rpx; }
.input { width: 100%; height: 86rpx; padding: 0 24rpx; background: var(--bg); border: 1rpx solid var(--line); border-radius: 16rpx; font-size: 29rpx; color: var(--ink); }
.ph { color: var(--placeholder); }
.err { margin-bottom: 18rpx; padding: 14rpx 18rpx; background: var(--danger-soft); color: var(--danger); border-radius: 12rpx; font-size: 25rpx; }
.submit { width: 100%; height: 90rpx; line-height: 90rpx; background: var(--accent); color: var(--paper); border-radius: 16rpx; font-size: 31rpx; font-weight: 600; }
.submit[disabled] { opacity: 0.75; }
.loading-row { display: flex; align-items: center; justify-content: center; gap: 16rpx; }
.spinner { width: 30rpx; height: 30rpx; border: 3rpx solid rgba(255,253,248,0.4); border-top-color: var(--paper); border-radius: 50%; animation: spin 0.8s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
.reg-tip { margin-top: 20rpx; text-align: center; font-size: 22rpx; color: var(--t3); }
.server-card { margin-top: 30rpx; background: var(--paper); border: 1rpx solid var(--line); border-radius: 20rpx; padding: 24rpx 28rpx; }
.server-head { display: flex; align-items: center; gap: 16rpx; font-size: 25rpx; color: var(--ink); }
.server-val { flex: 1; font-size: 23rpx; color: var(--t2); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.arrow { color: var(--accent); }
.server-body { margin-top: 18rpx; }
.server-hint { display: block; margin-top: 12rpx; font-size: 21rpx; color: var(--t3); line-height: 1.6; }
.save-btn { margin-top: 18rpx; height: 70rpx; line-height: 70rpx; background: var(--accent-soft); color: var(--accent); border-radius: 14rpx; font-size: 27rpx; }
.theme-row { display: flex; align-items: center; justify-content: center; gap: 16rpx; margin-top: 36rpx; }
.theme-label { font-size: 23rpx; color: var(--t3); }
</style>
