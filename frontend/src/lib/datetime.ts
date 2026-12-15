/** 后端接口时间统一为 UTC（isoformat 无时区标记），展示时需按浏览器本地时区转换。 */
export function parseServerTime(value: string | null | undefined): Date | null {
  if (!value) return null
  const hasZone = /(?:z|[+-]\d{2}:?\d{2})$/i.test(value)
  const date = new Date(hasZone ? value : `${value}Z`)
  return Number.isNaN(date.getTime()) ? null : date
}

/** UTC 时间字符串 → 本地 HH:mm */
export function formatClock(value: string | null | undefined): string {
  const date = parseServerTime(value)
  if (!date) return "—"
  const hours = String(date.getHours()).padStart(2, "0")
  const minutes = String(date.getMinutes()).padStart(2, "0")
  return `${hours}:${minutes}`
}

/** UTC 时间字符串 → 本地日期键 YYYY-MM-DD（用于按天分组） */
export function localDayKey(value: string | null | undefined): string {
  const date = parseServerTime(value)
  if (!date) return ""
  const month = String(date.getMonth() + 1).padStart(2, "0")
  const day = String(date.getDate()).padStart(2, "0")
  return `${date.getFullYear()}-${month}-${day}`
}
