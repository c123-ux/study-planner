<script setup lang="ts">
import { THEMES, useThemeStore } from '../stores/theme'

const theme = useThemeStore()
</script>

<template>
  <!-- 外观切换：一排色点，当前主题带描边和名字提示；登录页和主界面共用 -->
  <div class="theme-picker" role="radiogroup" aria-label="外观主题">
    <button
      v-for="t in THEMES"
      :key="t.id"
      type="button"
      class="theme-dot"
      :class="{ active: theme.current === t.id }"
      :title="t.name"
      :aria-label="t.name"
      :aria-checked="theme.current === t.id"
      role="radio"
      @click="theme.setTheme(t.id)"
    >
      <span
        class="theme-swatch"
        :style="{
          background: `linear-gradient(135deg, ${t.swatch[0]} 0 50%, ${t.swatch[2]} 50% 100%)`,
          borderColor: t.swatch[1],
        }"
      />
    </button>
  </div>
</template>

<style scoped>
.theme-picker { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.theme-dot {
  width: 26px; height: 26px;
  border-radius: 50%;
  border: 1px solid transparent;
  background: none;
  padding: 2px;
  cursor: pointer;
  display: flex; align-items: center; justify-content: center;
  transition: border-color 140ms var(--ease), transform 140ms var(--ease);
}
.theme-dot:hover { transform: scale(1.1); }
.theme-dot.active { border-color: var(--accent); }
.theme-swatch {
  width: 18px; height: 18px;
  border-radius: 50%;
  border: 1.5px solid transparent;
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.15);
  display: block;
}
</style>
