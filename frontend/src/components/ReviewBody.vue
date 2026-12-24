<script setup lang="ts">
/**
 * 复盘正文：后端返回 Markdown（## 小节 + - 逐条），这里渲染成整齐的排版，
 * 不再让整段文字挤成一团。
 */
import MarkdownIt from 'markdown-it'

const props = defineProps<{ content: string }>()

const md = new MarkdownIt({ html: false, linkify: true, breaks: true })
function renderMarkdown(text: string): string {
  return md.render(text || '')
}
</script>

<template>
  <div class="rv-doc" v-html="renderMarkdown(props.content)" />
</template>

<style scoped>
/* 把复盘正文排成文档样式：小节标题 / 逐条列表 / 段落之间留白，一目了然 */
.rv-doc {
  font-size: 14px;
  line-height: 1.95;
  color: var(--t1);
  overflow-wrap: anywhere;
}
.rv-doc :deep(h2) {
  font-family: var(--font-serif);
  font-size: 15px;
  font-weight: 600;
  color: var(--ink);
  margin: 18px 0 10px;
  padding-left: 10px;
  border-left: 3px solid var(--accent);
}
.rv-doc :deep(h2:first-child) { margin-top: 0; }
.rv-doc :deep(h3) {
  font-size: 14px;
  font-weight: 600;
  color: var(--ink);
  margin: 16px 0 8px;
}
.rv-doc :deep(ul),
.rv-doc :deep(ol) {
  margin: 0 0 12px;
  padding-left: 22px;
}
.rv-doc :deep(li) { margin-bottom: 6px; }
.rv-doc :deep(li:last-child) { margin-bottom: 0; }
.rv-doc :deep(p) { margin: 0 0 12px; }
.rv-doc :deep(p:last-child) { margin-bottom: 0; }
.rv-doc :deep(strong) { color: var(--ink); font-weight: 600; }
.rv-doc :deep(em) { color: var(--accent); font-style: normal; font-weight: 600; }
</style>
