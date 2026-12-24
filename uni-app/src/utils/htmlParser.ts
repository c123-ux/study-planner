/** 把带内联 style 的 HTML 摊平成「块 + 行内片段」，页面里直接用 view/text 渲染，避开 rich-text 拦截滚动 */
export interface InlinePart {
  tag: 'text' | 'br'
  style: string
  text?: string
}
export interface FlatBlock {
  style: string
  parts: InlinePart[]
}

const VOID = new Set(['br', 'img', 'hr', 'input'])
const BLOCK = new Set(['div', 'p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'ul', 'ol', 'li', 'table', 'tr', 'td', 'th', 'pre', 'blockquote'])

interface RawNode {
  tag: string
  style: string
  text?: string
  children: RawNode[]
}

function parse(html: string): RawNode[] {
  const root: RawNode = { tag: 'root', style: '', children: [] }
  const stack: RawNode[] = [root]
  const re = /<(\/?)([a-zA-Z0-9]+)([^>]*?)(\/?)>|([^<]+)/g
  let m: RegExpExecArray | null
  while ((m = re.exec(html || '')) !== null) {
    const [, closing, rawTag, attrs, selfClose, text] = m
    if (text !== undefined) {
      const decoded = text
        .replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"')
        .replace(/&#39;/g, "'").replace(/&amp;/g, '&')
      stack[stack.length - 1].children.push({ tag: '#text', style: '', text: decoded, children: [] })
      continue
    }
    const tag = rawTag.toLowerCase()
    const style = (attrs.match(/style="([^"]*)"/i) || [])[1] || ''
    if (VOID.has(tag)) {
      stack[stack.length - 1].children.push({ tag, style, children: [] })
      continue
    }
    if (closing) {
      for (let i = stack.length - 1; i > 0; i--) {
        if (stack[i].tag === tag) { stack.length = i; break }
      }
      continue
    }
    const node: RawNode = { tag, style, children: [] }
    stack[stack.length - 1].children.push(node)
    if (!selfClose) stack.push(node)
  }
  return root.children
}

function mergeStyle(a: string, b: string): string {
  if (!a) return b
  if (!b) return a
  return a.replace(/;\s*$/, '') + ';' + b
}

export function flattenHtml(html: string): FlatBlock[] {
  const out: FlatBlock[] = []
  let current: FlatBlock = { style: '', parts: [] }
  const flush = () => {
    if (current.style || current.parts.length) out.push(current)
    current = { style: '', parts: [] }
  }
  const walk = (nodes: RawNode[], blockStyle: string, inlineStyle: string) => {
    for (const n of nodes) {
      if (n.tag === '#text') {
        if (n.text) current.parts.push({ tag: 'text', style: inlineStyle, text: n.text })
        continue
      }
      if (n.tag === 'br') { current.parts.push({ tag: 'br', style: '' }); continue }
      if (n.tag === 'hr') {
        flush()
        out.push({ style: 'height:1rpx;background:var(--line);margin:18rpx 0;', parts: [] })
        continue
      }
      if (n.tag === 'img') continue
      const st = mergeStyle(blockStyle, n.style)
      if (BLOCK.has(n.tag)) {
        flush()
        current = { style: st, parts: [] }
        walk(n.children, '', '')
        flush()
      } else {
        walk(n.children, blockStyle, mergeStyle(inlineStyle, n.style))
      }
    }
  }
  walk(parse(html), '', '')
  flush()
  return out
}
