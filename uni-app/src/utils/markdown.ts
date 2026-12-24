/**
 * 与桌面端一致的 AI 内容展示层：
 * 1) 兜底脱敏：清掉来源标注、资料名、题号等不该出现的内容
 * 2) Markdown -> 带内联样式的 HTML（供 rich-text 渲染，样式对齐桌面端）
 * 3) LaTeX -> 可读公式块（小程序无 KaTeX，避免 $$ 源码裸露成乱码）
 * 4) 资料正文 -> 照抄 DocumentPreview.vue 的封面/标题/段落/列表分块排版
 */

function esc(s: string): string {
  return String(s ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

/** 兜底脱敏：去掉 AI 回答里可能泄漏的资料来源、题号、检索痕迹 */
export function desensitize(text: string): string {
  let s = String(text ?? '').replace(/\r/g, '')
  // 整行来源标注
  s = s.split('\n').filter((ln) => {
    const t = ln.trim()
    if (/^来源\s*[：:]/.test(t)) return false
    if (/^(?:许可|License|来源链接|参考来源|参考文档|资料来源|出自|引自)\s*[：:]/.test(t)) return false
    if (/^来自(?:内置)?资料[《「【]/.test(t)) return false
    if (/^(?:同上|同前|上述)资料/.test(t)) return false
    if (/^来自《[^》]+》/.test(t)) return false
    return true
  }).join('\n')
  // 行内来源标注
  s = s.replace(/来自(?:内置)?资料[《「【][^》」】]+[》」】]/g, '')
  s = s.replace(/来自《[^》]+》/g, '')
  s = s.replace(/根据(?:内置)?资料[《「【][^》」】]+[》」】]/g, '根据你提供的内容')
  s = s.replace(/(?:来源|出处|参考来源|资料来源)\s*[：:][^\n。；;]{1,80}/g, '')
  // 去掉 AI 偶发的裸星号 / 装饰点（** 未配对、行首 *、孤立 *）
  s = s.split('\n').map((ln) => ln.replace(/^\s*[*•·☆★]+\s*/, '').replace(/(?<!\w)\*{2,}(?!\w)/g, '')).join('\n')
  return s.replace(/\n{3,}/g, '\n\n').trim()
}

/** 常见 LaTeX 记号转可读字符 */
function mathReadable(expr: string): string {
  let s = expr
    .replace(/\\text\{([^}]*)\}/g, '$1')
    .replace(/\\mathrm\{([^}]*)\}/g, '$1')
    .replace(/\\mathbf\{([^}]*)\}/g, '$1')
    .replace(/\\hat\{([^}]*)\}/g, '$1')
    .replace(/\\bar\{([^}]*)\}/g, '$1')
    .replace(/\\sum_\{([^}]*)\}\^\{([^}]*)\}/g, '∑[$1..$2]')
    .replace(/\\sum_\{([^}]*)\}/g, '∑[$1]')
    .replace(/\\frac\{([^{}]+)\}\{([^{}]+)\}/g, '($1)/($2)')
    .replace(/\\sqrt\{([^}]*)\}/g, '√($1)')
    .replace(/\\binom\{([^}]+)\}\{([^}]+)\}/g, 'C($1,$2)')
    .replace(/\\times/g, '×').replace(/\\cdot/g, '·').replace(/\\div/g, '÷')
    .replace(/\\le/g, '≤').replace(/\\geq?/g, '≥').replace(/\\neq/g, '≠')
    .replace(/\\approx/g, '≈').replace(/\\infty/g, '∞').replace(/\\pm/g, '±')
    .replace(/\\alpha/g, 'α').replace(/\\beta/g, 'β').replace(/\\gamma/g, 'γ')
    .replace(/\\delta/g, 'δ').replace(/\\theta/g, 'θ').replace(/\\lambda/g, 'λ')
    .replace(/\\mu/g, 'μ').replace(/\\pi/g, 'π').replace(/\\sigma/g, 'σ')
    .replace(/\\omega/g, 'ω').replace(/\\rho/g, 'ρ').replace(/\\varepsilon/g, 'ε')
    .replace(/\\sum/g, '∑').replace(/\\int/g, '∫').replace(/\\prod/g, '∏')
    .replace(/\\to/g, '→').replace(/\\Rightarrow/g, '⇒').replace(/\\in/g, '∈')
    .replace(/\\left|\\right|\\,/g, '')
  // 多次展开嵌套 frac，直到没有可替换项
  for (let i = 0; i < 3; i++) {
    s = s.replace(/\\frac\{([^{}]+)\}\{([^{}]+)\}/g, '($1)/($2)')
  }
  return s
    .replace(/\^\{([^}]*)\}/g, '^($1)').replace(/_\{([^}]*)\}/g, '_($1)')
    .replace(/\{|\}/g, '')
    .replace(/\\([a-zA-Z]+)/g, '$1')
    .replace(/\s+/g, ' ').trim()
}

function mathHtml(expr: string, block: boolean): string {
  const readable = esc(mathReadable(expr))
  if (block) {
    return `<div style="margin:20rpx 0;padding:18rpx 12rpx;border-top:1rpx solid var(--line-soft);border-bottom:1rpx solid var(--line-soft);text-align:center;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI','PingFang SC','Microsoft YaHei',sans-serif;font-variant-numeric:lining-nums tabular-nums;font-size:29rpx;line-height:1.6;letter-spacing:1rpx;color:var(--ink);">${readable}</div>`
  }
  return `<span style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI','PingFang SC','Microsoft YaHei',sans-serif;font-variant-numeric:lining-nums tabular-nums;color:var(--accent);padding:0 4rpx;">${readable}</span>`
}

function inline(s: string): string {
  let h = esc(s)
  // 行内代码
  h = h.replace(/`([^`]+)`/g, '<code style="background:var(--bg);border:1px solid var(--line);border-radius:6rpx;padding:2rpx 8rpx;font-size:24rpx;color:var(--accent);">$1</code>')
  // 粗体 / 斜体
  h = h.replace(/\*\*([^*]+)\*\*/g, '<strong style="font-weight:700;color:var(--ink);">$1</strong>')
  h = h.replace(/(?<!\*)\*([^*]+)\*(?!\*)/g, '<em style="color:var(--accent);font-style:normal;font-weight:600;">$1</em>')
  // 链接保留文字（小程序 rich-text 不支持外链跳转）
  h = h.replace(/\[([^\]]+)\]\([^)]+\)/g, '<span style="color:var(--accent);text-decoration:underline;">$1</span>')
  // 成对的 ** 已转成 <strong>，剩下的都是未配对的裸星号，一律清掉
  h = h.replace(/\*/g, '')
  return h
}

/**
 * 把历史 AI 输出里「一、总体数据：… 二、节奏分析：…」「①…②…」「【总体数据】…」
 * 这种挤在一整段的文本，拆成 Markdown 小节 + 分点，保证一眼看清。
 */
export function normalizeStructured(text: string): string {
  let s = desensitize(text || '')
  if (!s) return ''
  // 已经是规范 ## 小节，直接返回
  if (/(?:^|\n)##\s/.test(s)) return s

  // 先处理独立成行的「一、标题：」「①标题：」→ 统一转成小节标题
  s = s.split('\n').map((ln) => {
    const t = ln.trim()
    const m = t.match(/^([一二三四五六七八九十]{1,3}、|[①②③④⑤⑥⑦⑧⑨])\s*([^：:\n]{1,24})[：:]\s*(.*)$/)
    if (m) return `## ${m[2].trim()}${m[3] ? '\n' + m[3] : ''}`
    // 独立成行的「一、小节标题」（无冒号）也统一成小节，避免同篇里标题样式不统一
    const m2 = t.match(/^(?:[一二三四五六七八九十]{1,3}、|[①②③④⑤⑥⑦⑧⑨])\s*([^：:\n。！？；，,]{2,30})$/)
    if (m2) return `## ${m2[1].trim()}`
    const b = t.match(/^【([^】]{1,24})】\s*(.*)$/)
    if (b) return `## ${b[1].trim()}${b[2] ? '\n' + b[2] : ''}`
    return ln
  }).join('\n')
  if (/(?:^|\n)##\s/.test(s)) return s

  // 行内多编号：一、… 二、… / ①…②… / 【…】… / 第一，… 第二，…
  const marker = /(?:[一二三四五六七八九十]{1,3}、|①②③④⑤⑥⑦⑧⑨|【[^】]{1,20}】|第[一二三四五六七八九十]{1,3}[，,])/g
  const hits = [...s.matchAll(marker)]
  if (hits.length >= 2) {
    const parts: string[] = []
    // 保留第一个编号之前的总起结论句，绝不丢掉开头第一句
    const lead = s.slice(0, hits[0].index!).trim()
    if (lead) parts.push(lead)
    for (let i = 0; i < hits.length; i++) {
      const start = hits[i].index!
      const end = i + 1 < hits.length ? hits[i + 1].index! : s.length
      let chunk = s.slice(start, end).trim()
      const m = chunk.match(/^([一二三四五六七八九十]{1,3}、|[①②③④⑤⑥⑦⑧⑨])([^：:\n]{1,24})[：:]\s*([\s\S]*)$/)
      if (m) {
        parts.push(`## ${m[2].trim()}\n${m[3].trim()}`)
      } else if (chunk.startsWith('【')) {
        const close = chunk.indexOf('】')
        parts.push(`## ${chunk.slice(1, close).trim()}\n${chunk.slice(close + 1).trim()}`)
      } else if (/^第[一二三四五六七八九十]{1,3}[，,]/.test(chunk)) {
        parts.push(`- ${chunk.replace(/^第[一二三四五六七八九十]{1,3}[，,]\s*/, '')}`)
      } else {
        parts.push(chunk)
      }
    }
    s = parts.join('\n\n')
  }

  // 序号一体（1) … 2) … / (1)…(2)… / 1. … 2. …）拆成逐条
  // 序号后不能紧跟数字或小数点，避免把 0.5 / 0.75 / 3.14 这类小数误拆成列表项
  const numbered = /(?:^|\s)(?:\(\d{1,2}\)|\d{1,2}[).、．])(?![\d.])\s*/g
  if ((s.match(numbered) || []).length >= 2 && !/(?:^|\n)-\s/.test(s)) {
    s = s.replace(numbered, '\n- ').replace(/\n{2,}/g, '\n')
  }

  // 小节内若仍是一整段长句且含「；」分句，把分句拆成逐条，避免糊成一团
  const lines = s.split('\n')
  const out: string[] = []
  for (const ln of lines) {
    const t = ln.trim()
    if (t.length > 120 && !t.startsWith('##') && !t.startsWith('-') && t.includes('；')) {
      const clauses = t.split('；').map((c) => c.trim()).filter(Boolean)
      if (clauses.length >= 3) {
        clauses.forEach((c) => out.push('- ' + c.replace(/[。；]$/, '')))
        continue
      }
    }
    out.push(ln)
  }
  return out.join('\n').replace(/\n{3,}/g, '\n\n').trim()
}

/** Markdown -> rich-text HTML（卡片式分点排版，清晰对齐） */
export function renderMd(text: string): string {
  let s = normalizeStructured(text)
  if (!s) return ''
  // 公式占位，避免 markdown 解析破坏反斜杠
  const slots: string[] = []
  const hold = (html: string) => {
    slots.push(html)
    return `@@MATH_SLOT_${slots.length - 1}@@`
  }
  s = s.replace(/\$\$([\s\S]+?)\$\$/g, (_, e: string) => hold(mathHtml(e, true)))
  s = s.replace(/(?<!\\)\$([^$\n]+?)\$/g, (_, e: string) => hold(mathHtml(e, false)))

  const lines = s.split('\n')
  const out: string[] = []
  let i = 0
  let inList = false
  const closeList = () => {
    if (inList) { out.push('</div>'); inList = false }
  }
  while (i < lines.length) {
    const line = lines[i]
    const t = line.trim()
    if (!t) { closeList(); i++; continue }
    if (/^#{1,6}\s+/.test(t)) {
      closeList()
      const level = t.match(/^#+/)![0].length
      const content = inline(t.replace(/^#{1,6}\s+/, ''))
      const size = level <= 2 ? 28 : level === 3 ? 26 : 25
      const style = level <= 2
        ? 'background:var(--soft);border-left:6rpx solid var(--accent);border-radius:8rpx;padding:14rpx 18rpx;margin:28rpx 0 16rpx;'
        : 'border-bottom:1rpx solid var(--line);padding-bottom:8rpx;margin:24rpx 0 12rpx;'
      out.push(`<div style="font-size:${size}rpx;font-weight:700;color:var(--ink);line-height:1.5;${style}">${content}</div>`)
      i++; continue
    }
    if (/^---+$/.test(t) || /^\*\*\*+$/.test(t)) {
      closeList()
      out.push('<div style="height:1rpx;background:var(--line);margin:20rpx 0;"></div>')
      i++; continue
    }
    if (/^```/.test(t)) {
      closeList()
      const code: string[] = []
      i++
      while (i < lines.length && !/^```/.test(lines[i].trim())) { code.push(lines[i]); i++ }
      i++
      out.push(`<div style="background:var(--bg);border:1rpx solid var(--line);border-radius:12rpx;padding:16rpx;margin:14rpx 0;font-size:23rpx;line-height:1.7;color:var(--ink);white-space:pre-wrap;word-break:break-all;">${esc(code.join('\n'))}</div>`)
      continue
    }
    if (/^>\s?/.test(t)) {
      closeList()
      out.push(`<div style="margin:12rpx 0;padding:12rpx 18rpx;border-left:6rpx solid var(--accent);background:var(--bg);color:var(--t2);font-size:24rpx;">${inline(t.replace(/^>\s?/, ''))}</div>`)
      i++; continue
    }
    // 表格
    if (/^\|.*\|$/.test(t) && i + 1 < lines.length && /^\|[\s:|-]+\|$/.test(lines[i + 1].trim())) {
      closeList()
      const head = t.split('|').filter((x) => x.trim()).map((x) => inline(x.trim()))
      i += 2
      const rows: string[][] = []
      while (i < lines.length && /^\|.*\|$/.test(lines[i].trim())) {
        rows.push(lines[i].split('|').filter((x) => x.trim()).map((x) => inline(x.trim())))
        i++
      }
      if (head.length >= 3) {
        // 窄屏多列表格改成逐行卡片，避免每列挤成单字换行
        const cards = rows.map((r) => {
          const lines = r.map((c, j) => `<div style="margin-bottom:6rpx;"><span style="color:var(--accent);font-weight:600;">${head[j] || ''}：</span><span style="color:var(--ink);">${c}</span></div>`).join('')
          return `<div style="background:var(--paper);border:1rpx solid var(--line-soft);border-radius:12rpx;padding:14rpx 16rpx;margin-bottom:12rpx;font-size:23rpx;line-height:1.7;">${lines}</div>`
        }).join('')
        out.push(`<div style="margin:16rpx 0;">${cards}</div>`)
      } else {
        const cell = (c: string, isHead = false) => `<td style="border:1rpx solid var(--line);padding:10rpx 12rpx;font-size:22rpx;${isHead ? 'background:var(--bg);font-weight:700;' : ''}">${c}</td>`
        const body = rows.map((r) => `<tr>${r.map((c) => cell(c)).join('')}</tr>`).join('')
        out.push(`<div style="margin:14rpx 0;"><table style="width:100%;border-collapse:collapse;">${`<tr>${head.map((c) => cell(c, true)).join('')}</tr>`}${body}</table></div>`)
      }
      continue
    }
    if (/^(?:[-*•]|\d+[.)、．])\s+/.test(t)) {
      if (!inList) { out.push('<div style="margin:10rpx 0 16rpx;">'); inList = true }
      const body = inline(t.replace(/^(?:[-*•]|\d+[.)、．])\s+/, ''))
      out.push(`<div style="background:var(--paper);border:1rpx solid var(--line-soft);border-left:6rpx solid var(--accent);border-radius:12rpx;padding:16rpx 18rpx;margin-bottom:14rpx;font-size:25rpx;line-height:1.85;color:var(--ink);">${body}</div>`)
      i++; continue
    }
    closeList()
    out.push(`<p style="margin:0 0 18rpx;font-size:25rpx;line-height:1.9;color:var(--ink);">${inline(t)}</p>`)
    i++
  }
  closeList()
  const body = out.join('').replace(/@@MATH_SLOT_(\d+)@@/g, (_, n: string) => slots[Number(n)] ?? '')
  return `<div style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI','PingFang SC','Microsoft YaHei',sans-serif;font-variant-numeric:lining-nums tabular-nums;">${body}</div>`
}

/** 资料正文：1:1 照抄 DocumentPreview.vue 的块级排版规则 */
const HEADING_RE = /^(第[一二三四五六七八九十百零\d]+[章节篇部]|附录|Part\s*\d+|Chapter\s*\d+|[一二三四五六七八九十]+[、.])/i
const NUMBER_RE = /^\d+(\.\d+){1,}[\s、.．]/
const BULLET_RE = /^(?:[•·※\-*]|\d+[.)、．])\s*/
const END_PUNCT_RE = /[。！？；，,!?;]$/

function isHeading(t: string): boolean {
  if (t.length > 40 || t.length < 2) return false
  if (END_PUNCT_RE.test(t)) return false
  return HEADING_RE.test(t) || NUMBER_RE.test(t)
}

export function renderDocument(text: string): string {
  const raw = desensitize(text || '')
  if (!raw) return '<p style="text-align:center;color:var(--t3);font-size:24rpx;">（没有解析出文本）</p>'
  // Markdown / HTML 源码资料：只在开头有明确 Markdown/HTML 块标记时才按源码渲染，
  // 避免 PDF 正文里偶发的一个 <a> / <p> 把整份 48K 文档误判成 Markdown、逐行糊开
  const head = raw.slice(0, 2000)
  const isMd = /^#{1,6}\s/m.test(head) || /^```/.test(head)
    || /^<(p|div|h[1-6]|ul|li|pre|table|article)\b/im.test(head)
  if (isMd) {
    let clean = raw
      .replace(/<p[^>]*>\s*(<a[^>]*>)?\s*<img[^>]*(?:shields\.io|badge|travis|codecov|workflows)[^>]*>\s*(<\/a>)?\s*<\/p>/gi, '')
      .replace(/<img[^>]*(?:shields\.io|badge|travis|codecov)[^>]*>/gi, '')
    return renderMd(clean)
  }
  const lines = raw.split('\n').filter((ln) => {
    const t = ln.trim()
    // 跳过 PDF 页眉页脚与图示里的孤立层号
    if (/^谢希仁编著$/.test(t) || /^计算机网络\s*[（(]第\s*8\s*版[）)]$/.test(t)) return false
    if (/^[1-5]$/.test(t)) return false
    return true
  })
  type Block = { type: string; text: string }
  const out: Block[] = []
  let para: string[] = []
  let cover = true
  let coverLines = 0
  const flush = () => {
    if (para.length) { out.push({ type: 'paragraph', text: para.join('') }); para = [] }
  }
  for (const line of lines) {
    const t = line.trim()
    if (!t) {
      flush()
      if (out.length) cover = false
      continue
    }
    if (cover) {
      out.push({ type: out.length === 0 ? 'title' : out.length === 1 ? 'subtitle' : 'meta', text: t })
      coverLines++
      if (coverLines >= 8 || BULLET_RE.test(t) || isHeading(t)) cover = false
      continue
    }
    if (isHeading(t)) { flush(); out.push({ type: 'heading', text: t }); continue }
    if (BULLET_RE.test(t)) { flush(); out.push({ type: 'list', text: t.replace(BULLET_RE, '') }); continue }
    if (t.length <= 60 && /[：:]$/.test(t)) { flush(); out.push({ type: 'lead', text: t }); continue }
    para.push(t)
    const joined = para.join('')
    if (joined.length >= 90 || (joined.length >= 20 && END_PUNCT_RE.test(t))) flush()
  }
  flush()
  const merged: Block[] = []
  for (const b of out) {
    const prev = merged[merged.length - 1]
    if (b.type === 'paragraph' && prev?.type === 'paragraph' && prev.text.length < 60) prev.text += b.text
    else if (b.type === 'list' && prev?.type === 'list') prev.text += '　' + b.text
    else merged.push({ ...b })
  }
  const body = merged.map((b) => {
    const t = esc(b.text)
    switch (b.type) {
      case 'title': return `<h1 style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI','PingFang SC','Microsoft YaHei',sans-serif;font-variant-numeric:lining-nums tabular-nums;font-size:40rpx;font-weight:600;line-height:1.5;text-align:center;margin:0 0 10rpx;color:var(--ink);">${t}</h1>`
      case 'subtitle': return `<p style="font-variant-numeric:lining-nums tabular-nums;text-align:center;color:var(--t2);font-size:25rpx;margin:0 0 24rpx;">${t}</p>`
      case 'meta': return `<p style="font-variant-numeric:lining-nums tabular-nums;text-align:center;color:var(--t3);font-size:22rpx;line-height:1.9;margin:0;">${t}</p>`
      case 'heading': return `<h2 style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI','PingFang SC','Microsoft YaHei',sans-serif;font-variant-numeric:lining-nums tabular-nums;font-size:30rpx;font-weight:600;color:var(--ink);line-height:1.6;margin:36rpx 0 14rpx;padding-left:18rpx;border-left:6rpx solid var(--accent);">${t}</h2>`
      case 'lead': return `<p style="margin:18rpx 0 12rpx;color:var(--ink);font-weight:600;font-size:25rpx;">${t}</p>`
      case 'list': return `<p style="margin:8rpx 0 8rpx 32rpx;padding-left:16rpx;border-left:4rpx solid var(--rule-soft);color:var(--t2);font-size:25rpx;line-height:1.8;">${t}</p>`
      default: return `<p style="margin:0 0 18rpx;text-align:justify;text-indent:2em;font-size:25rpx;line-height:1.95;color:var(--ink);">${t}</p>`
    }
  }).join('')
  return `<div style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI','PingFang SC','Microsoft YaHei',sans-serif;font-variant-numeric:lining-nums tabular-nums;">${body}</div>`
}
