<script setup lang="ts">
/** AI 统一加载态：只显示转圈和提示文字，不叠加遮罩、不显示旧内容。 */
withDefaults(defineProps<{
  detail?: string
  compact?: boolean
}>(), {
  detail: 'AI 正在处理，请稍后',
  compact: false,
})
</script>

<template>
  <div class="ai-loading" :class="{ 'is-compact': compact }" role="status" aria-live="polite">
    <span class="ai-spinner" aria-hidden="true"></span>
    <span class="ai-loading-text">
      <span class="ai-loading-title">正在加载中，请稍后</span>
      <span class="ai-loading-detail">{{ detail }}</span>
    </span>
  </div>
</template>

<style scoped>
.ai-loading {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 22px 16px;
  min-height: 96px;
  background: transparent;
  color: var(--t2);
}
.ai-loading.is-compact {
  padding: 12px 8px;
  min-height: 72px;
  gap: 10px;
}
.ai-spinner {
  flex: 0 0 auto;
  width: 22px;
  height: 22px;
  border: 2px solid var(--line);
  border-top-color: var(--accent);
  border-radius: 50%;
  animation: ai-spin 0.8s linear infinite;
}
.is-compact .ai-spinner {
  width: 18px;
  height: 18px;
}
.ai-loading-text {
  display: flex;
  flex-direction: column;
  gap: 4px;
  line-height: 1.5;
}
.ai-loading-title {
  font-size: 13.5px;
  font-weight: 600;
  color: var(--t1);
}
.ai-loading-detail {
  font-size: 12.5px;
  color: var(--t3);
}
@keyframes ai-spin {
  to { transform: rotate(360deg); }
}
</style>
