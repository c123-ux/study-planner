// 前端 SSE 分帧纯函数自测：编译真实源码（tsc）后直接 import，不复制实现
import { execFileSync } from 'node:child_process'
import { createRequire } from 'node:module'
import path from 'node:path'
import fs from 'node:fs'

const outDir = '.tmp/sse-ts'
execFileSync(
  process.execPath,
  [path.resolve('node_modules/typescript/bin/tsc'), 'src/api/index.ts', '--ignoreConfig',
   '--outDir', outDir, '--module', 'commonjs', '--target', 'es2022',
   '--moduleResolution', 'bundler', '--skipLibCheck', '--noEmitOnError', 'false'],
  { stdio: 'ignore' },
)
fs.writeFileSync(path.resolve(outDir, 'package.json'), '{\"type\":\"commonjs\"}')
const entry = path.resolve(outDir, 'index.js')
if (!fs.existsSync(entry)) {
  console.log('编译产物缺失，无法测试')
  process.exit(1)
}
const require = createRequire(import.meta.url)
const { parseSseBuffer } = require(entry)

let pass = 0
let fail = 0
const check = (ok, name, extra = '') => {
  if (ok) { pass++; console.log(`[通过] ${name}`) }
  else { fail++; console.log(`[失败] ${name} ${extra}`) }
}
const collect = () => {
  const events = []
  const feed = (chunk) => parseSseBuffer(chunk, (e) => events.push(e))
  return { events, feed }
}

{
  const { events, feed } = collect()
  feed('data: {"type":"meta"}\n\ndata: {"type":"delta","text":"你"}\n\n')
  check(events.length === 2 && events[1].text === '你', '1. \\n\\n 分帧解析')
}
{
  const { events, feed } = collect()
  feed('data: {"type":"meta"}\r\n\r\ndata: {"type":"done"}\r\n\r\n')
  check(events.length === 2 && events[1].type === 'done', '2. \\r\\n\\r\\n 分帧解析')
}
{
  const { events, feed } = collect()
  const rest = feed('data: {"type":"del')
  check(events.length === 0 && rest.startsWith('data:'), '3. 半包不误解析、残帧返回')
  feed(rest + 'ta","text":"好"}\n\n')
  check(events.length === 1 && events[0].text === '好', '3b. 补齐后解析成功')
}
{
  const { events, feed } = collect()
  feed('data: {"type":"delta",\ndata: "text":"多行"}\n\n')
  check(events.length === 1 && events[0].text === '多行', '4. 多行 data 拼接')
}
{
  const { events, feed } = collect()
  feed('data: [DONE]\n\n')
  check(events.length === 0, '5. [DONE] 不当作事件')
}
{
  const { events, feed } = collect()
  feed('data: {坏 JSON\n\ndata: {"type":"done"}\n\n')
  check(events.length === 1 && events[0].type === 'done', '6. 单帧坏掉不影响后续')
}
{
  const { events, feed } = collect()
  feed(': keep-alive\n\ndata: {"type":"meta"}\n\n')
  check(events.length === 1, '7. 注释/心跳帧忽略')
}
{
  const { events, feed } = collect()
  const rest = feed('data: {"type":"a"}\n\ndata: {"type":"b"}\n\ndata: {"type":"c"')
  check(events.length === 2 && rest.includes('"c"'), '8. 多帧连续 + 末尾残帧保留')
}

console.log(`\n===== 前端 SSE 分帧自测：${pass}/${pass + fail} 通过 =====`)
process.exit(fail ? 1 : 0)
