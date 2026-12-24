/** 本地日期工具，统一用 YYYY-MM-DD 作为 key，避免 iOS 解析横杠日期的兼容问题。 */
export function pad2(n: number): string {
  return n < 10 ? '0' + n : String(n)
}

export function dateKey(d: Date): string {
  return d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate())
}

export function todayKey(): string {
  return dateKey(new Date())
}

export function parseKey(key: string): Date {
  const [y, m, d] = key.split('-').map(Number)
  return new Date(y, (m || 1) - 1, d || 1)
}

export interface CalCell {
  key: string
  day: number
  inMonth: boolean
  isToday: boolean
}

/** 生成整月日历格子，周一开头，补齐前后空白到完整的周。 */
export function buildMonthCells(year: number, month: number): CalCell[] {
  const today = todayKey()
  const first = new Date(year, month - 1, 1)
  const days = new Date(year, month, 0).getDate()
  const lead = (first.getDay() + 6) % 7
  const cells: CalCell[] = []
  const total = Math.ceil((lead + days) / 7) * 7
  for (let i = 0; i < total; i++) {
    const d = new Date(year, month - 1, 1 - lead + i)
    const key = dateKey(d)
    cells.push({
      key,
      day: d.getDate(),
      inMonth: d.getMonth() === month - 1,
      isToday: key === today,
    })
  }
  return cells
}

export function shiftMonth(year: number, month: number, delta: number): { year: number; month: number } {
  const d = new Date(year, month - 1 + delta, 1)
  return { year: d.getFullYear(), month: d.getMonth() + 1 }
}

export function weekdayCn(d: Date): string {
  return '一二三四五六日'[d.getDay()]
}

export function formatMinutes(seconds: number): string {
  const total = Math.max(0, seconds || 0) / 60
  if (total < 60) {
    // 不足 1 分钟显示 0.x 分钟，避免直接取整成 0 分钟
    const m = Math.round(total * 10) / 10
    return m.toFixed(1).replace(/\.0$/, '') + ' 分钟'
  }
  const h = Math.floor(total / 60)
  const m = Math.round((total - h * 60) * 10) / 10
  return h + ' 小时 ' + (m % 60).toFixed(1).replace(/\.0$/, '') + ' 分钟'
}
