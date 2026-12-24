<script setup lang="ts">
withDefaults(defineProps<{ detail?: string; compact?: boolean }>(), {
  detail: 'AI 正在处理，请稍后',
  compact: false,
})
</script>

<template>
  <view class="ai-loading" :class="{ compact }">
    <view class="spinner"></view>
    <view class="txt">
      <text class="title">正在加载中，请稍后</text>
      <text class="detail">{{ detail }}</text>
    </view>
  </view>
</template>

<style scoped>
.ai-loading { display: flex; align-items: center; gap: 18rpx; padding: 26rpx 8rpx; }
.ai-loading.compact { padding: 14rpx 8rpx; }
.spinner {
  width: 36rpx; height: 36rpx;
  border: 3rpx solid var(--line);
  border-top-color: var(--accent);
  border-radius: 50%;
  animation: spin 0.8s linear infinite;
}
.txt { display: flex; flex-direction: column; gap: 4rpx; }
.title { font-size: 26rpx; font-weight: 600; color: var(--ink); }
.detail { font-size: 22rpx; color: var(--t3); }
@keyframes spin { to { transform: rotate(360deg); } }
</style>
