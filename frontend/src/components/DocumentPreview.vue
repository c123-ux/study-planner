<script setup lang="ts">
/**
 * 资料正文预览：把 PDF 抽取出来的纯文本按「封面块 / 标题 / 正文 / 列表」重新排版，
 * 让它在页面里看起来像一页规整的文档，而不是一坨散乱的原样文本。
 * 只做展示层格式化，不改动后端抽取出来的正文内容。
 */
import { computed } from 'vue'
import MarkdownIt from 'markdown-it'

const props = defineProps<{ text: string }>()

const md = new MarkdownIt({ html: true, linkify: true, breaks: false })

/** 判断是否为 Markdown / HTML 源码（GitHub 仓库抓来的资料） */
const isMarkdown = computed(() => {
  const t = props.text || ''
  return /^#{1,6}\s/m.test(t) || /<(p|div|h[1-6]|a|img|ul|li|pre|code|table)\b/i.test(t) || /```/.test(t)
})

/** Markdown 渲染结果：过滤 badge 图片、来源行外的纯徽章，保留正文 */
const renderedHtml = computed(() => {
  if (!isMarkdown.value) return ''
  let html = md.render(props.text || '')
  // 去掉 GitHub badge 图片（shields.io / img.shields / travis / badge）
  html = html.replace(/<p[^>]*>\s*(<a[^>]*>)?\s*<img[^>]*(?:shields\.io|badge|travis|codecov|github\.com\/[^\/"]+\/[^\/"]+\/workflows)[^>]*>\s*(<\/a>)?\s*<\/p>/gi, '')
  html = html.replace(/<img[^>]*(?:shields\.io|badge|travis|codecov)[^>]*>/gi, '')
  // 去掉独立的 tiny 来源行里多余的空 div
  return html
})

type Block = { type: 'title' | 'subtitle' | 'meta' | 'heading' | 'lead' | 'paragraph' | 'list'; text: string }

const HEADING_RE = /^(第[一二三四五六七八九十百零\d]+[章节篇部]|附录|Part\s*\d+|Chapter\s*\d+|[一二三四五六七八九十]+[、.])/i
const NUMBER_RE = /^\d+(\.\d+){1,}[\s、.．]/   // 只认 5.1 / 5.1.2 这种小节号，不认独立的 7 6 5
const BULLET_RE = /^(?:[•·※\-*]|\d+[.)、．])\s*/
const END_PUNCT_RE = /[。！？；，,!?;]$/

/** 真正的标题：明确章节前缀 / 小节编号 / 以冒号结尾的短句；不再把任意短行当标题 */
function isHeading(t: string) {
  if (t.length > 40 || t.length < 2) return false
  if (END_PUNCT_RE.test(t)) return false
  if (HEADING_RE.test(t) || NUMBER_RE.test(t)) return true
  return false
}

const blocks = computed<Block[]>(() => {
  const lines = (props.text || '').replace(/\r/g, '').split('\n')
  const out: Block[] = []
  let para: string[] = []
  let cover = true
  let coverLines = 0

  const flush = () => {
    if (para.length) {
      out.push({ type: 'paragraph', text: para.join('') })
      para = []
    }
  }

  for (const line of lines) {
    const t = line.trim()
    if (!t) {
      flush()
      if (out.length) cover = false
      continue
    }

    // 封面：开头连续几行当标题/副标题/元信息
    if (cover) {
      if (out.length === 0) out.push({ type: 'title', text: t })
      else if (out.length === 1) out.push({ type: 'subtitle', text: t })
      else out.push({ type: 'meta', text: t })
      coverLines++
      // 封面遇到明显的正文标志就结束，避免把整页都塞进封面
      if (coverLines >= 8 || BULLET_RE.test(t) || isHeading(t)) cover = false
      continue
    }

    if (isHeading(t)) {
      flush()
      out.push({ type: 'heading', text: t })
      continue
    }
    if (BULLET_RE.test(t)) {
      flush()
      out.push({ type: 'list', text: t.replace(BULLET_RE, '') })
      continue
    }
    if (t.length <= 60 && /[：:]$/.test(t)) {
      flush()
      out.push({ type: 'lead', text: t })
      continue
    }

    // 关键：碎片行不再单独成段，并入当前段落，凑够一句再输出
    para.push(t)
    const joined = para.join('')
    // 段落达到一定长度，或遇到句末标点，就收段（避免每段几十个单字行挤成一小撮）
    if (joined.length >= 90 || (joined.length >= 20 && END_PUNCT_RE.test(t))) flush()
  }
  flush()
  // 合并过短的相邻段落（PDF 按栏切行会留下一堆 1-10 字的段）
  const merged: Block[] = []
  for (const b of out) {
    const prev = merged[merged.length - 1]
    if (b.type === 'paragraph' && prev?.type === 'paragraph' && prev.text.length < 60) {
      prev.text += b.text
    } else if (b.type === 'list' && prev?.type === 'list') {
      prev.text += '　' + b.text
    } else {
      merged.push({ ...b })
    }
  }
  return merged
})
</script>

<template>
  <div class="doc-scroll">
    <article v-if="isMarkdown" class="doc-page doc-markdown" v-html="renderedHtml" />
    <article v-else class="doc-page">
      <template v-for="(b, i) in blocks" :key="i">
        <h2 v-if="b.type === 'heading'" class="doc-h2">{{ b.text }}</h2>
        <h1 v-else-if="b.type === 'title'" class="doc-title">{{ b.text }}</h1>
        <p v-else-if="b.type === 'subtitle'" class="doc-subtitle">{{ b.text }}</p>
        <p v-else-if="b.type === 'meta'" class="doc-meta">{{ b.text }}</p>
        <p v-else-if="b.type === 'lead'" class="doc-lead">{{ b.text }}</p>
        <p v-else-if="b.type === 'list'" class="doc-list">{{ b.text }}</p>
        <p v-else class="doc-p">{{ b.text }}</p>
      </template>
      <p v-if="!blocks.length" class="doc-empty">（没有解析出文本）</p>
    </article>
  </div>
</template>

<style scoped>
.doc-scroll {
  max-height: 78vh;
  overflow-y: auto;
  background: var(--paper-soft);
  border: 1px solid var(--line);
  border-radius: var(--r-row);
  padding: var(--s4);
}
.doc-page {
  max-width: 880px;
  margin: 0 auto;
  padding: 44px 56px 56px;
  background: var(--paper);
  border: 1px solid var(--line);
  border-radius: 6px;
  box-shadow: 0 12px 26px -22px rgba(61, 52, 40, 0.45);
  color: var(--ink);
  font-family: var(--font-sans);
  font-variant-numeric: lining-nums tabular-nums;
  font-size: 14px;
  line-height: 1.95;
  overflow-wrap: anywhere;
}
.doc-title {
  font-family: var(--font-serif);
  font-size: 24px;
  font-weight: 600;
  line-height: 1.5;
  text-align: center;
  margin: 0 0 6px;
}
.doc-subtitle {
  text-align: center;
  color: var(--t2);
  font-size: 14px;
  margin: 0 0 16px;
}
.doc-meta {
  text-align: center;
  color: var(--t3);
  font-size: 12.5px;
  line-height: 1.9;
  margin: 0;
}
.doc-h2 {
  font-family: var(--font-serif);
  font-size: 17px;
  font-weight: 600;
  color: var(--ink);
  line-height: 1.6;
  margin: 26px 0 10px;
  padding-left: 12px;
  border-left: 3px solid var(--accent);
}
.doc-lead {
  margin: 12px 0 8px;
  color: var(--ink);
  font-weight: 500;
}
.doc-p {
  margin: 0 0 12px;
  text-align: justify;
  text-indent: 2em;
}
.doc-list {
  position: relative;
  margin: 4px 0 4px 2em;
  padding-left: 14px;
  color: var(--t2);
}
.doc-list::before {
  content: '';
  position: absolute;
  left: 0;
  top: 0.95em;
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--accent);
}
.doc-empty {
  text-align: center;
  color: var(--t3);
  margin: 0;
}
/* Markdown 渲染正文 */
.doc-markdown { font-size: 14px; line-height: 1.85; }
.doc-markdown h1, .doc-markdown h2, .doc-markdown h3, .doc-markdown h4 {
  font-family: var(--font-serif); color: var(--ink); font-weight: 600;
  margin: 22px 0 10px; line-height: 1.5;
}
.doc-markdown h1 { font-size: 22px; padding-bottom: 8px; border-bottom: 1px solid var(--line); }
.doc-markdown h2 { font-size: 18px; padding-left: 10px; border-left: 3px solid var(--accent); }
.doc-markdown h3 { font-size: 16px; }
.doc-markdown h4 { font-size: 14px; }
.doc-markdown p { margin: 0 0 12px; }
.doc-markdown a { color: var(--accent); text-decoration: none; }
.doc-markdown a:hover { text-decoration: underline; }
.doc-markdown ul, .doc-markdown ol { margin: 0 0 14px; padding-left: 24px; }
.doc-markdown li { margin-bottom: 4px; }
.doc-markdown code {
  background: var(--paper-soft); border: 1px solid var(--line-soft);
  border-radius: 4px; padding: 1px 5px; font-size: 12.5px;
}
.doc-markdown pre {
  background: var(--paper-soft); border: 1px solid var(--line);
  border-radius: 8px; padding: 12px 14px; overflow-x: auto; margin: 0 0 14px;
}
.doc-markdown pre code { background: none; border: none; padding: 0; }
.doc-markdown blockquote {
  margin: 0 0 14px; padding: 8px 14px; border-left: 3px solid var(--accent);
  background: var(--paper-soft); color: var(--t2);
}
.doc-markdown table { width: 100%; border-collapse: collapse; margin: 0 0 14px; font-size: 13px; }
.doc-markdown th, .doc-markdown td { border: 1px solid var(--line); padding: 6px 10px; text-align: left; }
.doc-markdown th { background: var(--paper-soft); font-weight: 600; }
.doc-markdown img { max-width: 100%; height: auto; }
.doc-markdown hr { border: none; border-top: 1px solid var(--line); margin: 18px 0; }
@media (max-width: 720px) {
  .doc-page { padding: 24px 20px 32px; }
  .doc-title { font-size: 20px; }
}
</style>
