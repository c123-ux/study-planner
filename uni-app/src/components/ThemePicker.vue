<script setup lang="ts">
import { THEMES, useTheme } from '../utils/theme'

const { themeId, setTheme } = useTheme()
</script>

<template>
  <!-- 外观切换：与桌面端一致的一排色点，当前主题带描边 -->
  <view class="theme-picker">
    <view
      v-for="t in THEMES"
      :key="t.id"
      class="theme-dot"
      :class="{ active: themeId === t.id }"
      @click="setTheme(t.id)"
    >
      <view
        class="theme-swatch"
        :style="{
          background: `linear-gradient(135deg, ${t.swatch[0]} 0 50%, ${t.swatch[2]} 50% 100%)`,
          borderColor: t.swatch[1],
        }"
      ></view>
    </view>
  </view>
</template>

<style scoped>
.theme-picker { display: flex; align-items: center; flex-wrap: wrap; gap: 12rpx; }
.theme-dot {
  width: 52rpx;
  height: 52rpx;
  border-radius: 50%;
  border: 2rpx solid transparent;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 4rpx;
  box-sizing: border-box;
}
.theme-dot.active { border-color: var(--accent); }
.theme-swatch {
  width: 36rpx;
  height: 36rpx;
  border-radius: 50%;
  border: 2rpx solid transparent;
  box-shadow: 0 2rpx 4rpx rgba(0, 0, 0, 0.15);
  display: block;
}
</style>
