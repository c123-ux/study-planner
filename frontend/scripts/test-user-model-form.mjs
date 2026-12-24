// 个人模型配置表单纯函数自测：编译真实源码（tsc）后直接 import，不复制实现
import { execFileSync } from 'node:child_process'
import { createRequire } from 'node:module'
import path from 'node:path'
import fs from 'node:fs'

const outDir = '.tmp/umf-ts'
fs.rmSync(path.resolve(outDir), { recursive: true, force: true })
execFileSync(
  process.execPath,
  [path.resolve('node_modules/typescript/bin/tsc'), 'src/components/userModelForm.ts', '--ignoreConfig',
   '--outDir', outDir, '--module', 'commonjs', '--target', 'es2022',
   '--moduleResolution', 'bundler', '--skipLibCheck', '--noEmitOnError', 'false'],
  { stdio: 'ignore' },
)
fs.writeFileSync(path.resolve(outDir, 'package.json'), '{"type":"commonjs"}')
const entry = path.resolve(outDir, 'components/userModelForm.js')
if (!fs.existsSync(entry)) {
  console.log('编译产物缺失，无法测试')
  process.exit(1)
}
const require = createRequire(import.meta.url)
const {
  emptyUserModelForm, formFromRow, buildSavePayload, buildTestPayload,
  resolveKeyState, testBlockReason, keyStateText, testResultTitle, isInUse, effectiveTitle, effectiveTagLabel,
  applyVendor, testMeta,
} = require(entry)

let pass = 0
let fail = 0
const check = (ok, name, extra = '') => {
  if (ok) { pass++; console.log(`[通过] ${name}`) }
  else { fail++; console.log(`[失败] ${name} ${extra}`) }
}

const row = {
  id: 18, name: 'agnes', provider: 'agnes', model: 'm-1', base_url: 'https://x.example/v1',
  api_key: { configured: true, masked: 'sk-***abcd' }, api_key_masked: 'sk-***abcd',
  temperature: 0.2, max_tokens: 2048, status: 'enabled', is_active: true, is_default: true,
  note: null, remark: null, created_at: '',
}

// 1. 新增配置默认值：文字字段全空，不预选任何服务商
{
  const f = emptyUserModelForm()
  check(
    [f.name, f.provider, f.model, f.base_url, f.api_key, f.note].every((v) => v === ''),
    '1. 新增表单文字字段全部为空',
  )
  check(!JSON.stringify(f).includes('deepseek'), '2. 默认值里没有 deepseek')
  check(f.temperature === 0.3 && f.max_tokens === 4096, '3. 数值参数保留中性初值')
  check(f.is_default === false && f.is_active === true && f.clear_api_key === false, '4. 新增不自动设为默认')
}
// 2. 编辑回填：Key 永远不回填
{
  const f = formFromRow(row)
  check(f.api_key === '' && f.clear_api_key === false, '5. 编辑回填时 Key 输入框为空')
  check(f.name === 'agnes' && f.model === 'm-1' && f.base_url === 'https://x.example/v1', '6. 编辑回填其它字段')
}
// 3. 保存请求体
{
  const f = emptyUserModelForm()
  f.name = ' a '; f.model = 'm'; f.base_url = 'https://x.example'
  const p = buildSavePayload(f, false)
  check(!('id' in p) && !('api_key' in p) && !('clear_api_key' in p), '7. 新增保存不带 id、不带空 Key', JSON.stringify(p))
  check(p.name === 'a' && p.provider === null, '8. 保存前去掉首尾空格，空服务商为 null')
  f.api_key = 'sk-new'
  check(buildSavePayload(f, false).api_key === 'sk-new', '9. 填了 Key 就随保存提交')
  const e = formFromRow(row)
  const ep = buildSavePayload(e, true)
  check(!('id' in ep) && !('api_key' in ep) && !('clear_api_key' in ep), '10. 编辑留空 Key → 不提交 Key 字段（后端保留）')
  e.clear_api_key = true
  check(buildSavePayload(e, true).clear_api_key === true, '11. 勾选清除 → clear_api_key=true')
}
// 4. 测试请求体：编辑带 id，新增不带
{
  const f = emptyUserModelForm()
  f.name = 'n'; f.model = 'm'; f.base_url = 'https://x.example'; f.api_key = 'sk-draft'
  const tp = buildTestPayload(f, null)
  check(!('id' in tp) && tp.api_key === 'sk-draft', '12. 新增草稿测试：不带 id，用本次填写的 Key')
  const e = formFromRow(row)
  const et = buildTestPayload(e, row.id)
  check(et.id === 18 && !('api_key' in et), '13. 编辑留空测试：带 id、不带 Key 字段（后端沿用已保存的 Key）')
  e.api_key = 'sk-replace'
  check(buildTestPayload(e, row.id).api_key === 'sk-replace', '14. 编辑输入新 Key：测试用新 Key')
}
// 5. Key 状态
{
  const e = formFromRow(row)
  check(resolveKeyState(e, true, true) === 'saved', '15. 编辑留空且已保存 → saved')
  e.api_key = 'sk-x'
  check(resolveKeyState(e, true, true) === 'replaced', '16. 输入新 Key → replaced')
  e.api_key = ''; e.clear_api_key = true
  check(resolveKeyState(e, true, true) === 'cleared', '17. 勾清除 → cleared')
  check(resolveKeyState(emptyUserModelForm(), false, false) === 'empty', '18. 新增未填 → empty')
  check(resolveKeyState(formFromRow({ ...row, api_key: { configured: false, masked: '' } }), false, true) === 'empty', '19. 编辑无已存且未填 → empty')
}
// 6. 测试门槛
{
  const f = emptyUserModelForm()
  f.name = 'n'; f.model = 'm'; f.base_url = 'https://x.example'
  check(typeof testBlockReason(f, 'empty') === 'string', '20. 没有 Key 时不发请求，给出原因')
  check(testBlockReason(f, 'saved') === null, '21. 编辑留空且有已存 Key → 可以测试')
  check(typeof testBlockReason(f, 'cleared') === 'string', '22. 勾了清除 → 先粘贴再测')
  const noBase = { ...f, base_url: '' }
  check(typeof testBlockReason(noBase, 'saved') === 'string', '23. 没填接口地址 → 先填地址')
  const noModel = { ...f, model: '' }
  check(typeof testBlockReason(noModel, 'saved') === 'string', '24. 没填模型名称 → 先填模型')
  check(testBlockReason(f, 'replaced') === null, '25. 填了新 Key → 可以测试')
}
// 7. 文案
{
  const saved = keyStateText('saved', 'sk-***abcd')
  check(saved.includes('sk-***abcd') && saved.includes('留空'), '26. Key 状态文案含打码值并说明留空含义')
  check(!keyStateText('empty', '').includes('***'), '27. 没有 Key 时不显示打码占位')
  check(testResultTitle({ ok: true, mode: 'real', message: '' }) === '测试通过', '28. 成功标题')
  check(testResultTitle({ ok: false, mode: 'real', message: '' }) === '测试失败', '29. 失败标题')
  check(testResultTitle({ ok: false, mode: 'unconfigured', message: '' }) === '还不能测试', '30. 未配置标题')
}
// 8. 使用中判定：以后端 effective 为准
{
  const eff = { source: 'user', source_label: '个人默认', config_id: 18, name: 'agnes', provider: null, model: 'm-1', base_url: '', configured: true, available: true, note: '' }
  check(isInUse(eff, row) === true, '31. effective.config_id 匹配 → 使用中')
  check(isInUse(eff, { ...row, id: 19, is_default: true }) === false, '32. 即使 is_default 也不算使用中')
  check(isInUse({ ...eff, source: 'db', config_id: null }, row) === false, '33. 来源是系统默认时个人行都不算使用中')
  check(effectiveTitle(eff) === 'agnes · m-1', '34. 个人模型标题含配置名与完整模型名')
  const db = { ...eff, source: 'db', source_label: '管理员系统默认', config_id: null, name: '默认模型', model: 'deepseek-chat' }
  check(effectiveTitle(db) === '默认模型 · deepseek-chat' && effectiveTagLabel(db) === '管理员系统默认', '35. 系统默认：标签写来源，标题写配置名与完整模型名')
  const none = { ...eff, source: 'env', configured: false }
  check(effectiveTitle(none) === '尚未配置可用模型', '36. 没有可用模型时明确提示')
}
// 9. 测试结果指纹：测试后改了表单就能识别出「结果已过期」
{
  const m = require(entry)
  const base = emptyUserModelForm()
  base.name = 'a'; base.model = 'm'; base.base_url = 'https://x.example/v1'; base.api_key = 'sk-test-key-123'
  const fp = m.formFingerprint(base, null)
  check(fp === m.formFingerprint({ ...base }, null), '37. 表单没变 → 指纹不变')
  check(fp !== m.formFingerprint({ ...base, model: 'm2' }, null), '38. 改模型名 → 指纹变化')
  check(fp !== m.formFingerprint({ ...base, base_url: 'https://y.example/v1' }, null), '39. 改接口地址 → 指纹变化')
  check(fp !== m.formFingerprint({ ...base, api_key: 'sk-test-key-456' }, null), '40. 换 Key → 指纹变化')
  check(fp !== m.formFingerprint(base, 18), '41. 编辑目标不同 → 指纹不同')
  check(!fp.includes('sk-test-key'), '42. 指纹里不出现 Key 本身', fp)
}
// 10. 「使用中」只有一个：状态文案以后端 usage 为准，旧接口按两个开关推导
{
  const m = require(entry)
  const standby = { is_active: true, is_default: false }
  const inUse = { is_active: true, is_default: true }
  const off = { is_active: false, is_default: true }
  check(m.usageOf({ ...standby }).usage === 'standby', '43. 只启用、没设为当前使用 → 备用')
  check(m.usageOf({ ...standby }).label === '备用', '44. 备用配置显示「备用」，不显示「使用中」')
  check(m.usageOf({ ...inUse }).usage === 'in_use', '45. 启用 + 设为当前使用 → 使用中')
  check(m.usageOf({ ...off }).usage === 'disabled', '46. 停用的配置即使带着默认标记也是「已停用」')
  check(m.usageOf({ ...standby, usage: 'in_use', usage_label: '使用中' }).usage === 'in_use', '47. 后端给了 usage 就以后端为准')
  // 11. 保存后的提示
  const current = '正在使用管理员系统默认：默认模型 · m-s'
  check(m.saveMessage({ usage: 'standby' }, current, true).includes('备用'), '48. 新增但没勾「设为当前使用」→ 提示是备用')
  check(m.saveMessage({ usage: 'standby' }, current, true).includes('默认模型 · m-s'), '49. 备用提示里写明此刻真正在用的是谁')
  check(m.saveMessage({ usage: 'in_use' }, current, true).includes('当前使用'), '50. 新增并勾选 → 提示已设为当前使用')
  check(m.saveMessage({ usage: 'disabled', cleared_default: true }, current, false).includes('取消'), '51. 停用使用中的配置 → 提示已取消使用中')
  check(m.saveMessage({ usage: 'standby' }, current, false).includes('备用'), '52. 编辑成备用 → 提示备用')
  // 12. 已保存的 Key 解不开：必须提示重新输入，不能当「已配置」也不能当普通未配置
  const broken = { ...row, api_key: { configured: false, masked: '', state: 'damaged' } }
  check(m.keyNeedsReentry(broken) === true, '53. 解不开的 Key 标记为需要重新输入')
  check(m.savedKeyUsable(broken) === false, '54. 解不开的 Key 不能拿来测试')
  const f = formFromRow(broken)
  check(m.resolveKeyState(f, false, true, 'damaged') === 'unreadable', '55. 编辑框留空 → Key 状态是 unreadable')
  check(m.resolveKeyState({ ...f, api_key: 'sk-new' }, false, true, 'damaged') === 'replaced', '56. 粘贴新 Key → 状态变为 replaced')
  check(String(m.testBlockReason(f, 'unreadable')).includes('无法解密'), '57. 测试被拦并说明原因')
  check(String(m.keyStateText('unreadable', '')).includes('重新输入'), '58. Key 状态文案提示重新输入')
  check(m.keyNeedsReentry({ ...row, api_key: { configured: true, masked: 'x', state: 'ok' } }) === false, '59. 正常 Key 不需要重新输入')
  // 13. 来源标签配色：三种回退来源在视觉上分得开
  check(m.effectiveTagType('user') === 'success' && m.effectiveTagType('db') === 'warning' && m.effectiveTagType('env') === 'info', '60. 来源标签配色区分个人默认 / 管理员系统默认 / 环境变量')
  check(effectiveTagLabel({ ...eff0(), source: 'db', source_label: '管理员系统默认' }) === '管理员系统默认', '61. 回退到系统默认时标签写明「管理员系统默认」')
  check(effectiveTitle({ ...eff0(), source: 'user', name: 'agnes', model: 'agnes-3.0-flash' }) === 'agnes · agnes-3.0-flash', '62. 个人默认显示配置名 + 完整模型名')
  const envOn = { ...eff0(), source: 'env', source_label: '环境变量', name: null, model: 'deepseek-chat', configured: true }
  check(effectiveTitle(envOn) === '环境变量配置 · deepseek-chat' && effectiveTagLabel(envOn) === '环境变量', '63. 环境变量里有可用 Key：标签与标题都写明是环境变量')
  const envOff = { ...envOn, configured: false, available: false }
  check(effectiveTagLabel(envOff) === '未配置' && effectiveTitle(envOff) === '尚未配置可用模型', '64. 连环境变量都没有可用 Key：明确写「未配置」')
  // 14. 服务商快捷选择：一键填好地址/模型/厂商，不覆盖用户已填的名字和 Key
  const zhipuPreset = { id: 'zhipu', label: '智谱 AI', provider: 'zhipu', base_url: 'https://open.bigmodel.cn/api/paas/v4', models: ['glm-4-flash'], endpoint: 'https://open.bigmodel.cn/api/paas/v4/chat/completions', note: '' }
  const blank = emptyUserModelForm()
  const picked = applyVendor(blank, zhipuPreset)
  check(picked.base_url === zhipuPreset.base_url && picked.model === 'glm-4-flash' && picked.provider === 'zhipu', '65. 选服务商后自动填好接口地址 / 模型 / 厂商')
  check(picked.name === '智谱 AI', '66. 名字为空时用服务商名作默认')
  check(applyVendor({ ...blank, name: '我的智谱', api_key: 'sk-keep' }, zhipuPreset).name === '我的智谱', '67. 已填的名字不被覆盖')
  check(applyVendor({ ...blank, api_key: 'sk-keep' }, zhipuPreset).api_key === 'sk-keep', '68. 已填的 Key 不被服务商选择覆盖')
  // 15. 测试结果元信息：写清模型/端点/耗时，但绝不拼进 Key
  const meta = testMeta({ ok: true, mode: 'real', message: '成功', category: 'ok', model: 'glm-4-flash', endpoint: 'https://x/v1/chat/completions', latency_ms: 1523, replied: true })
  check(meta.includes('glm-4-flash') && meta.includes('https://x/v1/chat/completions') && meta.includes('1.5 秒'), '69. 测试元信息含模型 / 端点 / 耗时')
  check(!meta.includes('sk-') && !meta.includes('api_key'), '70. 测试元信息不含 Key 或密钥字样')
  check(testMeta({ ok: false, mode: 'real', message: '失败', category: 'auth' }) === '', '71. 无模型/端点/耗时时元信息为空')
}
function eff0() {
  return { source: 'user', source_label: '个人默认', config_id: null, name: '', provider: null, model: 'm', base_url: '', configured: true, available: true, note: '' }
}

console.log(`\n===== 前端个人模型表单自测：${pass}/${pass + fail} 通过 =====`)
process.exit(fail ? 1 : 0)
