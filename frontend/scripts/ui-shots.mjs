#!/usr/bin/env node
/**
 * 知页 UI 截图工具：系统自带 Edge 的无头模式 + CDP，截图直接落进项目 test-results/，
 * 不经过下载目录，也不动用户自己的浏览器配置（临时配置目录建在 test-results/.tmp 下）。
 *
 * 用法：
 *   SHOT_PASS=... node scripts/ui-shots.mjs --user <账号> --tag <前缀> [--flow settings,chat,login]
 *
 * 口令只从环境变量 SHOT_PASS 读；本脚本只打印显式列出的非敏感字段，不打印口令和 Key。
 */
import { spawn } from 'node:child_process'
import { existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const EDGE = 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe'

/** 支持 `--key=value` 和 `--key value` 两种写法 */
function parseArgs(argv) {
  const out = {}
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i]
    if (!a.startsWith('--')) continue
    const eq = a.indexOf('=')
    if (eq > 0) {
      out[a.slice(2, eq)] = a.slice(eq + 1)
      continue
    }
    const next = argv[i + 1]
    if (next !== undefined && !next.startsWith('--')) {
      out[a.slice(2)] = next
      i++
    } else {
      out[a.slice(2)] = 'true'
    }
  }
  return out
}
const args = parseArgs(process.argv.slice(2))
const base = (args.base ?? 'http://127.0.0.1:8000').replace(/\/$/, '')
const root = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..')
const out = resolve(args.out ?? join(root, 'test-results'))
const tag = args.tag ?? 'ui'
const user = args.user ?? ''
const pass = process.env.SHOT_PASS ?? ''
const flows = (args.flow ?? 'login,settings,chat').split(',')
/** --mock=models,chat：只用固定数据渲染界面状态，不写任何数据 */
const mockOn = Object.fromEntries(
  (args.mock ?? '').split(',').filter(Boolean).map((k) => [k.trim(), true]),
)
const VIEW = { width: Number(args.width ?? 1440), height: Number(args.height ?? 900) }

if (!user || !pass) {
  console.error('缺少 --user 或环境变量 SHOT_PASS')
  process.exit(2)
}

mkdirSync(out, { recursive: true })
const profile = join(out, '.tmp', `edge-${process.pid}`)
mkdirSync(profile, { recursive: true })

/** 只打印显式给出的非敏感字段 */
function note(step, data = {}) {
  console.log(`[shot] ${step} ${JSON.stringify(data)}`)
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

const edge = spawn(
  EDGE,
  [
    '--headless=new',
    '--remote-debugging-port=0',
    `--user-data-dir=${profile}`,
    '--no-first-run',
    '--no-default-browser-check',
    '--disable-extensions',
    '--disable-gpu',
    `--window-size=${VIEW.width},${VIEW.height}`,
    'about:blank',
  ],
  { stdio: 'ignore' },
)

async function connect() {
  const portFile = join(profile, 'DevToolsActivePort')
  for (let i = 0; i < 100 && !existsSync(portFile); i++) await sleep(150)
  if (!existsSync(portFile)) throw new Error('无头浏览器没有起来（缺 DevToolsActivePort）')
  const port = readFileSync(portFile, 'utf8').split('\n')[0].trim()
  for (let i = 0; i < 60; i++) {
    try {
      const list = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json()
      const page = list.find((t) => t.type === 'page')
      if (page?.webSocketDebuggerUrl) return page.webSocketDebuggerUrl
    } catch {
      /* 还没就绪，再等 */
    }
    await sleep(150)
  }
  throw new Error('拿不到页面调试地址')
}

class Cdp {
  constructor(url) {
    this.id = 0
    this.pending = new Map()
    this.ws = new WebSocket(url)
  }
  ready() {
    return new Promise((res, rej) => {
      this.ws.onopen = res
      this.ws.onerror = () => rej(new Error('调试通道连不上'))
    })
  }
  send(method, params = {}) {
    const id = ++this.id
    this.ws.send(JSON.stringify({ id, method, params }))
    return new Promise((res, rej) => this.pending.set(id, { res, rej }))
  }
  pump() {
    this.ws.onmessage = (m) => {
      const d = JSON.parse(m.data)
      const p = this.pending.get(d.id)
      if (!p) return
      this.pending.delete(d.id)
      if (d.error) p.rej(new Error(`${d.error.message}`))
      else p.res(d.result)
    }
  }
}

let cdp
async function evaluate(expression) {
  const r = await cdp.send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true })
  if (r.exceptionDetails) {
    throw new Error(`页面脚本出错：${r.exceptionDetails.text} ${r.exceptionDetails.exception?.description ?? ''}`)
  }
  return r.result.value
}
async function waitFor(expr, timeout = 15000, label = expr) {
  const t0 = Date.now()
  while (Date.now() - t0 < timeout) {
    try {
      if (await evaluate(`Boolean(${expr})`)) return
    } catch {
      /* 页面在跳转，继续等 */
    }
    await sleep(150)
  }
  throw new Error(`等待超时：${label}`)
}
async function nav(url) {
  await cdp.send('Page.navigate', { url })
  await sleep(400)
}
async function shot(name) {
  await sleep(350) // 等过渡动画收尾
  const r = await cdp.send('Page.captureScreenshot', { format: 'png' })
  const file = join(out, `${tag}-${name}.png`)
  writeFileSync(file, Buffer.from(r.data, 'base64'))
  note('截图', { file })
}
const inPage = {
  fillByPlaceholder: (placeholder, value) => `(() => {
    const el = [...document.querySelectorAll('input')].find((e) => e.placeholder === ${JSON.stringify(placeholder)})
    if (!el) return false
    el.focus(); el.select?.()
    document.execCommand('insertText', false, ${JSON.stringify(value)})
    return true
  })()`,
  appendByPlaceholder: (placeholder, text) => `(() => {
    const el = [...document.querySelectorAll('input')].find((e) => e.placeholder === ${JSON.stringify(placeholder)})
    if (!el) return false
    el.focus(); el.setSelectionRange(el.value.length, el.value.length)
    document.execCommand('insertText', false, ${JSON.stringify(text)})
    return true
  })()`,
  clickText: (selector, text, nth = 0) => `(() => {
    const norm = (s) => s.replace(/\\s+/g, '')
    const els = [...document.querySelectorAll(${JSON.stringify(selector)})].filter(
      (e) => e.offsetParent !== null && norm(e.textContent).includes(norm(${JSON.stringify(text)})),
    )
    const el = els[${nth}]
    if (!el) return false
    el.click()
    return true
  })()`,
}
const dialogState = `(() => {
  const d = [...document.querySelectorAll('.el-dialog')].find((e) => e.offsetParent !== null)
  if (!d) return null
  const val = (p) => {
    const i = [...d.querySelectorAll('input')].find((e) => e.placeholder === p)
    return i ? i.value : null
  }
  const keyBox = [...d.querySelectorAll('input')].find((e) => /Key/.test(e.placeholder))
  return {
    title: d.querySelector('.el-dialog__title')?.textContent.trim() ?? '',
    name: val('给自己看的名字，例如：我的主用模型'),
    provider: val('选填，例如 OpenAI 兼容服务的名字'),
    base: val('服务商文档里的 API 基础地址'),
    model: val('照服务商的模型标识原样填写'),
    keyLen: keyBox ? keyBox.value.length : null,
    keyState: d.querySelector('.um-key-state')?.textContent.trim() ?? '',
  }
})()`
const testResult = `(() => {
  const r = [...document.querySelectorAll('.um-test-result')].find((e) => e.offsetParent !== null)
  if (!r) return null
  return {
    kind: r.classList.contains('is-ok') ? 'ok' : r.classList.contains('is-warn') ? 'warn' : 'bad',
    stale: r.classList.contains('is-stale'),
    text: r.innerText.replace(/\\s+/g, ' ').trim(),
  }
})()`
const configList = `fetch('/api/user-models', { headers: { Authorization: 'Bearer ' + localStorage.getItem('sp_token') } })
  .then((r) => r.json())
  .then((rows) => rows.map((x) => ({ id: x.id, name: x.name, model: x.model, base: x.base_url, key: !!x.api_key?.configured })))`

const summary = []
async function stepLogin() {
  await nav(`${base}/#/login`)
  await waitFor("document.querySelector('input') !== null", 15000, '登录页')
  await shot('login')
  if (!(await evaluate(inPage.fillByPlaceholder('2-32 个字符', user)))) throw new Error('登录页找不到用户名输入框')
  if (!(await evaluate(inPage.fillByPlaceholder('至少 6 位', pass)))) throw new Error('登录页找不到口令输入框')
  if (!(await evaluate(inPage.clickText('button', '登录')))) throw new Error('登录页找不到登录按钮')
  await waitFor("!location.hash.includes('/login')", 15000, '登录后跳转')
  await sleep(3600) // 等「登录成功」提示自动消失，后面的截图不带它
  summary.push({ step: 'login', ok: true, hash: await evaluate('location.hash') })
}
async function stepSettings() {
  const before = await evaluate(configList)
  await nav(`${base}/#/settings`)
  await waitFor("document.body.innerText.includes('AI 模型与接口')", 15000, '设置页')
  await waitFor("document.querySelectorAll('.el-table__row').length > 0", 15000, '模型列表')
  await shot('settings')
  const current = await evaluate("document.querySelector('.um-current')?.innerText.replace(/\\s+/g, ' ').trim() ?? ''")
  summary.push({ step: 'effective', text: current })

  // 1）新增：表单必须全空
  if (!(await evaluate(inPage.clickText('button', '添加模型')))) throw new Error('找不到「添加模型」')
  await waitFor("document.body.innerText.includes('添加模型配置')", 8000, '新增弹窗')
  const add = await evaluate(dialogState)
  await shot('add-empty')
  summary.push({ step: 'add-empty', form: add })
  if (!(await evaluate(inPage.clickText('.el-dialog button', '取消')))) throw new Error('新增弹窗找不到「取消」')
  await waitFor("[...document.querySelectorAll('.el-dialog')].every((e) => e.offsetParent === null)", 8000, '新增弹窗关闭')

  // 2）编辑：Key 框留空 + 状态行；直接测试（用的是已保存的 Key）
  if (!(await evaluate(inPage.clickText('button', '编辑')))) throw new Error('找不到「编辑」')
  await waitFor("document.body.innerText.includes('编辑模型配置')", 8000, '编辑弹窗')
  const edit = await evaluate(dialogState)
  await shot('edit-blank-key')
  summary.push({ step: 'edit-blank-key', form: edit })
  if (!(await evaluate(inPage.clickText('.el-dialog button', '测试连接')))) throw new Error('找不到「测试连接」')
  await waitFor("(() => { const r = document.querySelector('.um-test-result'); return r && r.offsetParent !== null && !r.classList.contains('is-loading') })()", 60000, '测试结果')
  await sleep(400)
  const result = await evaluate(testResult)
  await shot('edit-test-result')
  summary.push({ step: 'test-saved-key', result })

  // 3）测试后改表单 → 结果标过期（不保存）；只补空白不算改动，所以补一个可见字符
  if (!(await evaluate(inPage.appendByPlaceholder('照服务商的模型标识原样填写', 'x')))) throw new Error('找不到模型名称输入框')
  await waitFor("document.body.innerText.includes('已过期')", 8000, '结果过期提示')
  await sleep(250)
  const stale = await evaluate(testResult)
  await shot('test-stale')
  summary.push({ step: 'test-stale', result: stale })
  if (!(await evaluate(inPage.clickText('.el-dialog button', '取消')))) throw new Error('编辑弹窗找不到「取消」')
  await waitFor("[...document.querySelectorAll('.el-dialog')].every((e) => e.offsetParent === null)", 8000, '编辑弹窗关闭')

  const after = await evaluate(configList)
  summary.push({ step: 'no-save-on-cancel', unchanged: JSON.stringify(before) === JSON.stringify(after) })
}
// 服务商快捷选择：新增弹窗里点「智谱 AI」，验证地址/模型/厂商一键填好，Key 不受影响
async function stepVendor() {
  await nav(`${base}/#/settings`)
  await waitFor("document.body.innerText.includes('AI 模型与接口')", 15000, '设置页')
  await waitFor("document.querySelectorAll('.el-table__row').length > 0", 15000, '模型列表')
  if (!(await evaluate(inPage.clickText('button', '添加模型')))) throw new Error('找不到「添加模型」')
  await waitFor("document.body.innerText.includes('添加模型配置')", 8000, '新增弹窗')
  await waitFor("document.querySelector('.vp-root')?.innerText.includes('选一家服务商')", 8000, '服务商选择器')
  await shot('vendor-picker')
  if (!(await evaluate(inPage.clickText('.vp-root button', '智谱 AI')))) throw new Error('找不到「智谱 AI」快捷按钮')
  await sleep(300)
  const picked = await evaluate(dialogState)
  await shot('vendor-zhipu-picked')
  summary.push({ step: 'vendor-zhipu', form: picked })
  // 「更多服务商」下拉里能选到非主推厂商（验证冷门厂商也可自由配置）
  if (!(await evaluate(inPage.clickText('.vp-root button', '更多服务商')))) throw new Error('找不到「更多服务商」')
  await waitFor("document.querySelectorAll('.el-dropdown-menu__item').length > 0", 8000, '更多服务商下拉')
  await shot('vendor-more-dropdown')
  if (!(await evaluate(inPage.clickText('.el-dropdown-menu__item', '豆包')))) throw new Error('下拉里找不到「豆包」')
  const moreLabel = '豆包'
  await sleep(300)
  const more = await evaluate(dialogState)
  await shot('vendor-more-picked')
  summary.push({ step: 'vendor-more', label: moreLabel, form: more })
  if (!(await evaluate(inPage.clickText('.el-dialog button', '取消')))) throw new Error('新增弹窗找不到「取消」')
  await waitFor("[...document.querySelectorAll('.el-dialog')].every((e) => e.offsetParent === null)", 8000, '弹窗关闭')
}
async function stepChat() {
  await nav(`${base}/#/chat`)
  await waitFor("document.body.innerText.includes('今天想聊点什么')", 15000, '聊天空态')
  await shot('chat-welcome')
  if (!(await evaluate(inPage.clickText('.starter-chip', '学习进度')))) throw new Error('找不到起步问题')
  await waitFor("document.querySelector('.chat-input textarea')?.value.length > 0", 12000, '问题回填到输入框')
  await sleep(500)
  const filled = await evaluate("document.querySelector('.chat-input textarea')?.value ?? ''")
  const sent = await evaluate("document.querySelectorAll('.msg-row').length")
  await shot('chat-starter-filled')
  summary.push({ step: 'starter-fill', filled, messageRows: sent })
}

// ---- mock 模式：只拦截模型配置与会话列表两类只读/空请求，用后端返回的形状渲染「备用 / 已停用 / 回退来源」等状态 ----
// 不新增账号、不改任何数据；打码值均为编造的示例。
const MOCK_SOURCE = `(() => {
  const now = () => new Date().toISOString()
  const store = { mode: 'dpapi', label: '系统加密（Windows DPAPI）', encrypted: true }
  const row = (o) => ({ user_id: 1, provider: null, temperature: 0.3, max_tokens: 4096, note: null, status: 'enabled',
    api_key_masked: '', remark: null, created_at: now(), updated_at: now(), ...o })
  const LIST = [
    row({ id: 901, name: '我的主用模型', provider: 'agnes', base_url: 'https://apihub.agnes-ai.com/v1', model: 'agnes-3.0-flash',
      api_key: { configured: true, masked: '********', state: 'ok' }, is_default: true, is_active: true, usage: 'in_use', usage_label: '使用中' }),
    row({ id: 902, name: '备用·轻量模型', provider: 'openai', base_url: 'https://api.openai.com/v1', model: 'gpt-4o-mini',
      api_key: { configured: true, masked: '********', state: 'ok' }, is_default: false, is_active: true, usage: 'standby', usage_label: '备用' }),
    row({ id: 903, name: '旧配置（已停用）', provider: '其他服务', base_url: 'https://example.invalid/v1', model: 'old-model',
      api_key: { configured: false, masked: '', state: 'damaged' }, is_default: false, is_active: false, status: 'disabled',
      usage: 'disabled', usage_label: '已停用' }),
  ]
  const EFFECTIVE = {
    A: { source: 'user', source_label: '个人默认', config_id: 901, name: '我的主用模型', provider: 'agnes', model: 'agnes-3.0-flash',
      base_url: 'https://apihub.agnes-ai.com/v1/chat/completions', configured: true, available: true, key_state: 'ok', problem: 'none',
      note: '正在使用你设为「使用中」的个人模型「我的主用模型」', keystore: store },
    B: { source: 'db', source_label: '管理员系统默认', config_id: null, name: '默认模型（待配置）', provider: 'DeepSeek', model: 'deepseek-chat',
      base_url: 'https://api.deepseek.com/chat/completions', configured: false, available: false, key_state: 'missing', problem: 'key_missing',
      note: '正在回退到管理员的默认模型「默认模型（待配置）」，它还没有填写可用的 API Key，AI 功能暂不可用', keystore: store },
    C: { source: 'env', source_label: '环境变量', config_id: null, name: null, provider: null, model: 'deepseek-chat',
      base_url: 'https://api.deepseek.com/chat/completions', configured: false, available: false, key_state: 'missing', problem: 'key_missing',
      note: '还没有可用的模型（没有使用中的个人模型，管理员也没有设置系统默认）：还没有填写可用的 API Key，AI 功能暂不可用', keystore: store },
  }
  const route = (method, url) => {
    const path = String(url).replace(/^https?:\\/\\/[^/]+/, '').split('?')[0]
    const set = window.__fxSet || 'A'
    if (mockOn.models && method === 'GET' && path === '/api/user-models') {
      // 回退场景里不能有「使用中」的个人配置，否则与顶部来源矛盾（后端保证两者一致）
      return set === 'A' ? LIST : LIST.map((x) => (x.id === 901 ? { ...x, is_default: false, usage: 'standby', usage_label: '备用' } : x))
    }
    if (mockOn.models && method === 'GET' && path === '/api/user-models/effective') return EFFECTIVE[set]
    if (mockOn.chat && method === 'GET' && path === '/api/chat/sessions') return []
    if (mockOn.chat && method === 'POST' && path === '/api/chat/sessions') {
      return { id: 990, title: '新对话', created_at: now(), updated_at: now(), message_count: 0 }
    }
    return null
  }
  const XO = XMLHttpRequest.prototype.open, XS = XMLHttpRequest.prototype.send
  XMLHttpRequest.prototype.open = function (m, u) { this.__m = String(m).toUpperCase(); this.__u = String(u); return XO.apply(this, arguments) }
  XMLHttpRequest.prototype.send = function () {
    const hit = route(this.__m, this.__u)
    if (!hit) return XS.apply(this, arguments)
    const text = JSON.stringify(hit)
    for (const [k, v] of Object.entries({ readyState: 4, status: 200, statusText: 'OK', responseText: text, response: text })) {
      Object.defineProperty(this, k, { value: v, configurable: true })
    }
    this.getAllResponseHeaders = () => 'content-type: application/json\\r\\n'
    this.getResponseHeader = (n) => (String(n).toLowerCase() === 'content-type' ? 'application/json' : null)
    const fire = () => {
      this.onreadystatechange && this.onreadystatechange()
      this.onload && this.onload()
      this.onloadend && this.onloadend() // axios 优先用 onloadend
    }
    setTimeout(fire, 5)
  }
  const F = window.fetch
  window.fetch = function (input, init) {
    const u = typeof input === 'string' ? input : input.url
    const hit = route(((init && init.method) || 'GET').toUpperCase(), u)
    return hit ? Promise.resolve(new Response(JSON.stringify(hit), { status: 200, headers: { 'content-type': 'application/json' } })) : F.apply(this, arguments)
  }
})()`

async function stepStates() {
  const waits = async () => {
    await waitFor("document.querySelectorAll('.el-table__row').length === 3", 15000, '模型列表（mock）')
    await waitFor("document.querySelector('.um-current-title')?.textContent.length > 0", 15000, '当前使用块')
    await sleep(500)
  }
  const current = () => evaluate("document.querySelector('.um-current')?.innerText.replace(/\\\\s+/g, ' ').trim() ?? ''")
  await nav(`${base}/#/settings`)
  await evaluate("window.__fxSet = 'A'")
  await waits()
  await shot('settings-usage-states')
  summary.push({ step: 'state-personal-default', text: await current() })
  await evaluate("window.__fxSet = 'B'")
  await nav(`${base}/#/dashboard`)
  await sleep(500)
  await nav(`${base}/#/settings`)
  await waits()
  await shot('settings-fallback-admin')
  summary.push({ step: 'state-admin-default', text: await current() })
  await evaluate("window.__fxSet = 'C'")
  await nav(`${base}/#/dashboard`)
  await sleep(500)
  await nav(`${base}/#/settings`)
  await waits()
  await shot('settings-unconfigured')
  summary.push({ step: 'state-unconfigured', text: await current() })
}

let failed = null
try {
  const ws = await connect()
  cdp = new Cdp(ws)
  await cdp.ready()
  cdp.pump()
  await cdp.send('Page.enable')
  await cdp.send('Runtime.enable')
  await cdp.send('Emulation.setDeviceMetricsOverride', { ...VIEW, deviceScaleFactor: 1, mobile: false })
  if (mockOn.models || mockOn.chat) {
    await cdp.send('Page.addScriptToEvaluateOnNewDocument', {
      source: `const mockOn = ${JSON.stringify(mockOn)}; ${MOCK_SOURCE}`,
    })
  }
  for (const f of flows) {
    if (f === 'login') await stepLogin()
    if (f === 'settings') await stepSettings()
    if (f === 'states') await stepStates()
    if (f === 'vendor') await stepVendor()
    if (f === 'chat') await stepChat()
  }
} catch (err) {
  failed = String(err?.message ?? err)
} finally {
  try {
    edge.kill()
  } catch {
    /* 已退出 */
  }
  await sleep(600)
  for (let i = 0; i < 10 && existsSync(profile); i++) {
    try {
      rmSync(profile, { recursive: true, force: true })
    } catch {
      await sleep(300)
    }
  }
}
console.log(`[shot] 步骤摘要 ${JSON.stringify(summary)}`)
if (failed) {
  console.log(`[shot] 失败 ${failed}`)
  process.exit(1)
}
console.log('[shot] 完成')
