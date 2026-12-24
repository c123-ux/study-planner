/**
 * AI 回答兜底整理（与手机端 utils/markdown.ts 保持同一套规则）：
 * 1) 脱敏：清掉来源标注、检索痕迹与裸星号
 * 2) 结构化：把挤在一整段的「一、… 二、…」「①…②…」「【…】」拆成分节与分点，
 *    保证桌面端和手机端看到的排版一样整洁明了
 */

export function desensitize(text: string): string {
  let s = String(text ?? '').replace(/\r/g, '')
  s = s.split('\n').filter((ln) => {
    const t = ln.trim()
    if (/^来源\s*[：:]/.test(t)) return false
    if (/^(?:许可|License|来源链接|参考来源|参考文档|资料来源|出自|引自)\s*[：:]/.test(t)) return false
    if (/^来自(?:内置)?资料[《「【]/.test(t)) return false
    if (/^(?:同上|同前|上述)资料/.test(t)) return false
    if (/^来自《[^》]+》/.test(t)) return false
    return true
  }).join('\n')
  s = s.replace(/来自(?:内置)?资料[《「【][^》」】]+[》」】]/g, '')
  s = s.replace(/来自《[^》]+》/g, '')
  s = s.replace(/根据(?:内置)?资料[《「【][^》」】]+[》」】]/g, '根据你提供的内容')
  s = s.replace(/(?:来源|出处|参考来源|资料来源)\s*[：:][^\n。；;]{1,80}/g, '')
  s = s.split('\n').map((ln) => ln.replace(/^\s*[*•·☆★]+\s*/, '').replace(/(?<!\w)\*{2,}(?!\w)/g, '')).join('\n')
  return s.replace(/\n{3,}/g, '\n\n').trim()
}

export function normalizeStructured(text: string): string {
  let s = desensitize(text || '')
  if (!s) return ''
  if (/(?:^|\n)##\s/.test(s)) return s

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

  // 序号后不能紧跟数字或小数点，避免把 0.5 / 0.75 / 3.14 这类小数误拆成列表项
  const numbered = /(?:^|\s)(?:\(\d{1,2}\)|\d{1,2}[).、．])(?![\d.])\s*/g
  if ((s.match(numbered) || []).length >= 2 && !/(?:^|\n)-\s/.test(s)) {
    s = s.replace(numbered, '\n- ').replace(/\n{2,}/g, '\n')
  }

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
