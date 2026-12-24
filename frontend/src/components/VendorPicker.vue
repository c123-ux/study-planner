<script setup lang="ts">
import { computed } from 'vue'
import { ArrowDown } from '@element-plus/icons-vue'
import type { VendorPreset } from '../api/types'

const props = defineProps<{ presets: VendorPreset[]; disabled?: boolean }>()
const emit = defineEmits<{ pick: [preset: VendorPreset] }>()

const primaryIds = ['zhipu', 'deepseek', 'qwen', 'kimi']
const primary = computed(() => primaryIds.map((id) => props.presets.find((p) => p.id === id)).filter(Boolean) as VendorPreset[])
const more = computed(() => props.presets.filter((p) => !primaryIds.includes(p.id)))
function choose(preset: VendorPreset) {
  emit('pick', preset)
}
</script>

<template>
  <div v-if="presets.length" class="vp-root">
    <div class="vp-label">选一家服务商，自动填好接口地址和示例模型（只需再填 API Key）</div>
    <div class="vp-row">
      <el-button
        v-for="p in primary"
        :key="p.id"
        size="small"
        plain
        :disabled="disabled"
        @click="choose(p)"
      >{{ p.label }}</el-button>
      <el-dropdown v-if="more.length" trigger="click" @command="choose">
        <el-button size="small" plain :disabled="disabled">
          更多服务商 <el-icon class="el-icon--right"><arrow-down /></el-icon>
        </el-button>
        <template #dropdown>
          <el-dropdown-menu>
            <el-dropdown-item v-for="p in more" :key="p.id" :command="p">{{ p.label }}</el-dropdown-item>
          </el-dropdown-menu>
        </template>
      </el-dropdown>
    </div>
  </div>
</template>

<style scoped>
.vp-root { padding: 10px 12px; margin-bottom: 14px; background: var(--paper-soft, #F5F1E8); border: 1px solid var(--line, #E0D7C4); border-radius: var(--r-row, 8px); }
.vp-label { font-size: 12px; color: var(--t2, #8B7F6B); margin-bottom: 8px; }
.vp-row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.vp-note { margin-top: 8px; font-size: 11px; color: var(--t3, #A1967F); word-break: break-all; }
</style>
