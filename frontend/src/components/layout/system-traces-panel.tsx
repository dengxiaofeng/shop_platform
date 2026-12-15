"use client"

import { useCallback, useEffect, useState } from "react"
import { ChevronDown, ChevronRight, RefreshCw } from "lucide-react"

import { Button } from "@/components/ui/button"
import { FilterSelect, toolbarFieldClass } from "@/components/ui/filter-select"
import { api } from "@/lib/api"
import { parseServerTime } from "@/lib/datetime"
import { cn } from "@/lib/utils"

type TraceRow = {
  id: number
  request_id: string
  method: string
  path: string
  status_code: number
  duration_ms: number
  user_id: number | null
  username: string | null
  client_ip: string | null
  event_count: number
  created_at: string | null
}

type TraceEvent = {
  id: number
  trace_id: string | null
  entity_type: string
  entity_id: number | null
  entity_no: string | null
  action: string
  action_label: string
  status: string
  status_label: string
  message: string | null
  detail: Record<string, unknown> | null
  created_at: string | null
}

type TraceSummary = {
  requests: number
  errors: number
  error_rate: number
  slow: number
  avg_ms: number
  p95_ms: number
  slow_paths: { path: string; calls: number; avg_ms: number }[]
}

type TraceList = {
  items: TraceRow[]
  total: number
  page: number
  page_size: number
  summary: TraceSummary
}

type TraceDetail = {
  id: number
  request_id: string
  method: string
  path: string
  status_code: number
  duration_ms: number
  username: string | null
  client_ip: string | null
  request_query: string | null
  request_body: string | null
  response_body: string | null
  created_at: string | null
  items: TraceEvent[]
}

const RANGE_OPTIONS = [
  { value: "1h", label: "最近 1 小时" },
  { value: "24h", label: "最近 24 小时" },
  { value: "7d", label: "最近 7 天" },
]

const METHOD_OPTIONS = ["GET", "POST", "PUT", "PATCH", "DELETE"]

const SOURCE_OPTIONS = [
  { value: "all", label: "全部来源", dot: "neutral" as const },
  { value: "api", label: "接口请求" },
  { value: "model", label: "模型调用", dot: "warning" as const },
]

export function TracesPanel() {
  const [range, setRange] = useState("24h")
  const [method, setMethod] = useState("")
  const [status, setStatus] = useState("all")
  const [source, setSource] = useState("all")
  const [path, setPath] = useState("")
  const [page, setPage] = useState(1)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")
  const [data, setData] = useState<TraceList | null>(null)
  const [expandedId, setExpandedId] = useState<number | null>(null)
  const [details, setDetails] = useState<Record<number, TraceDetail>>({})
  const [detailLoading, setDetailLoading] = useState<number | null>(null)

  const load = useCallback(() => {
    setLoading(true)
    const params = new URLSearchParams({ range, page: String(page), page_size: "20", status, source })
    if (method) params.set("method", method)
    if (path.trim()) params.set("path", path.trim())
    return api<TraceList>(`/system/traces?${params}`)
      .then((result) => {
        if (result.code !== 0 || !result.data) {
          setError(result.message || "无法加载接口追踪")
          return
        }
        setData(result.data)
        setError("")
        setExpandedId(null)
      })
      .catch(() => setError("无法加载接口追踪，请检查服务连接。"))
      .finally(() => setLoading(false))
  }, [method, page, path, range, source, status])

  useEffect(() => {
    const timer = window.setTimeout(() => void load(), path ? 300 : 0)
    return () => window.clearTimeout(timer)
  }, [load, path])

  function refresh() {
    setDetails({})
    void load()
  }

  function toggleRow(row: TraceRow) {
    if (expandedId === row.id) {
      setExpandedId(null)
      return
    }
    setExpandedId(row.id)
    if (details[row.id]) return
    setDetailLoading(row.id)
    api<TraceDetail>(`/system/traces/${row.id}`)
      .then((result) => {
        if (result.code === 0 && result.data) {
          const detail = result.data
          setDetails((current) => ({ ...current, [row.id]: detail }))
        }
      })
      .catch(() => undefined)
      .finally(() => setDetailLoading((current) => (current === row.id ? null : current)))
  }

  const summary = data?.summary
  const filtered = Boolean(method || status !== "all" || source !== "all" || path.trim())

  return (
    <div className="space-y-4">
      <section className="rounded-xl border bg-card p-5 shadow-xs">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="text-lg font-semibold tracking-tight">接口追踪</h1>
            <p className="mt-1 text-sm text-muted-foreground">
              API 请求与 AI 模型调用的耗时与结果，以及上架、下架、订单同步等业务动作的链路。
            </p>
          </div>
          <Button type="button" variant="outline" size="sm" onClick={refresh} disabled={loading}>
            <RefreshCw className={cn("size-3.5", loading && "animate-spin")} />
            刷新
          </Button>
        </div>
        <dl className="mt-5 grid grid-cols-2 gap-4 sm:grid-cols-4">
          <Metric label="请求数" value={summary ? String(summary.requests) : "—"} detail="追踪窗口内" />
          <Metric
            label="错误率"
            value={summary ? `${summary.error_rate}%` : "—"}
            tone={summary && summary.errors > 0 ? "danger" : undefined}
            detail={summary ? `${summary.errors} 个 4xx/5xx` : "—"}
          />
          <Metric label="平均耗时" value={summary ? `${summary.avg_ms} ms` : "—"} detail="全部接口" />
          <Metric
            label="P95 耗时"
            value={summary ? `${summary.p95_ms} ms` : "—"}
            tone={summary && summary.p95_ms >= 500 ? "warn" : undefined}
            detail={summary ? `${summary.slow} 次慢请求（≥500ms）` : "—"}
          />
        </dl>
        {summary?.slow_paths.length ? (
          <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-1.5 border-t pt-3 text-xs text-muted-foreground">
            <span className="font-medium text-foreground">耗时最高：</span>
            {summary.slow_paths.map((item) => (
              <span key={item.path} className="font-mono">
                {shortPath(item.path)} · {item.avg_ms}ms
              </span>
            ))}
          </div>
        ) : null}
      </section>

      <section className="overflow-hidden rounded-xl border bg-card shadow-xs">
        <div className="grid gap-3 border-b p-4 sm:grid-cols-2 lg:grid-cols-6">
          <FilterField label="时间范围">
            <FilterSelect
              label="时间范围"
              value={range}
              highlight={false}
              onValueChange={(value) => { setRange(value); setPage(1) }}
              className="w-full"
              options={RANGE_OPTIONS}
            />
          </FilterField>
          <FilterField label="来源">
            <FilterSelect
              label="来源筛选"
              value={source}
              onValueChange={(value) => { setSource(value); setPage(1) }}
              className="w-full"
              options={SOURCE_OPTIONS}
            />
          </FilterField>
          <FilterField label="请求方法">
            <FilterSelect
              label="请求方法"
              value={method}
              onValueChange={(value) => { setMethod(value); setPage(1) }}
              className="w-full"
              options={[{ value: "", label: "全部方法" }, ...METHOD_OPTIONS.map((item) => ({ value: item, label: item }))]}
            />
          </FilterField>
          <FilterField label="结果">
            <FilterSelect
              label="结果筛选"
              value={status}
              onValueChange={(value) => { setStatus(value); setPage(1) }}
              className="w-full"
              options={[
                { value: "all", label: "全部请求", dot: "neutral" },
                { value: "error", label: "仅错误（4xx/5xx）", dot: "danger" },
                { value: "slow", label: "仅慢请求（≥500ms）", dot: "warning" },
              ]}
            />
          </FilterField>
          <FilterField label="接口路径">
            <input aria-label="搜索路径" value={path} onChange={(event) => { setPath(event.target.value); setPage(1) }} placeholder="如 /orders 或 /settings" className={cn(toolbarFieldClass, "w-full px-3 font-mono")} />
          </FilterField>
          <div className="flex items-end">
            <Button type="button" variant="ghost" className="h-9 w-full" disabled={!filtered} onClick={() => { setMethod(""); setStatus("all"); setSource("all"); setPath(""); setPage(1) }}>
              重置条件
            </Button>
          </div>
        </div>

        {error ? <p className="p-8 text-center text-sm text-destructive">{error}</p> : loading && !data ? (
          <p className="p-12 text-center text-sm text-muted-foreground">正在加载…</p>
        ) : !data?.items.length ? (
          <div className="px-6 py-16 text-center">
            <p className="text-sm font-medium">{filtered ? "没有符合条件的请求" : "还没有追踪记录"}</p>
            <p className="mx-auto mt-2 max-w-sm text-sm leading-6 text-muted-foreground">
              {filtered ? "调整方法、结果或路径后再查。" : "页面操作与接口调用会自动记录在这里，健康检查和追踪查询本身不记录。"}
            </p>
          </div>
        ) : (
          <div>
            <div className="hidden border-b bg-muted/30 px-5 py-2 text-xs text-muted-foreground sm:grid sm:grid-cols-[7rem_3.5rem_minmax(0,1fr)_4.5rem_5rem_7rem_2.5rem] sm:gap-3">
              <span>时间</span>
              <span>方法</span>
              <span>路径</span>
              <span className="text-right">状态</span>
              <span className="text-right">耗时</span>
              <span>操作人</span>
              <span />
            </div>
            <ol>
              {data.items.map((row) => {
                const open = expandedId === row.id
                const detail = details[row.id]
                const isModelCall = row.path.startsWith("model://")
                return (
                  <li key={row.id} className="border-b last:border-b-0">
                    <button
                      type="button"
                      onClick={() => toggleRow(row)}
                      className="grid w-full grid-cols-[minmax(0,1fr)_2.5rem] items-center gap-3 px-5 py-3 text-left hover:bg-muted/40 sm:grid-cols-[7rem_3.5rem_minmax(0,1fr)_4.5rem_5rem_7rem_2.5rem]"
                    >
                      <time dateTime={row.created_at || undefined} className="hidden font-mono text-xs tabular-nums text-muted-foreground sm:block">
                        {traceClock(row.created_at)}
                      </time>
                      <span className="flex flex-wrap items-center gap-2 sm:contents">
                        <MethodBadge method={row.method} />
                        <span className="flex min-w-0 flex-1 items-center gap-2 overflow-hidden">
                          {isModelCall ? (
                            <span className="shrink-0 rounded bg-violet-100 px-1.5 py-0.5 text-[11px] font-medium text-violet-900 dark:bg-violet-900/40 dark:text-violet-100">模型</span>
                          ) : null}
                          <span className="min-w-0 truncate font-mono text-sm">{row.path}</span>
                        </span>
                      </span>
                      <span className="hidden text-right sm:block"><StatusBadge code={row.status_code} /></span>
                      <span className={cn("hidden text-right font-mono text-xs tabular-nums sm:block", row.duration_ms >= 500 ? "text-amber-600" : "text-muted-foreground")}>
                        {row.duration_ms} ms
                      </span>
                      <span className="hidden truncate text-xs text-muted-foreground sm:block">{row.username || (row.user_id ? `用户 #${row.user_id}` : "匿名")}</span>
                      <span className="flex items-center justify-end gap-1.5 text-xs text-muted-foreground">
                        {row.event_count > 0 ? <span className="rounded-full bg-muted px-2 py-0.5 tabular-nums">{row.event_count}</span> : null}
                        {open ? <ChevronDown className="size-4" /> : <ChevronRight className="size-4" />}
                      </span>
                    </button>
                    {open ? (
                      <div className="border-t bg-muted/20 px-5 py-4">
                        <div className="flex flex-wrap gap-x-6 gap-y-1 text-xs text-muted-foreground">
                          <span>request_id <span className="font-mono text-foreground">{row.request_id}</span></span>
                          <span>来源 {row.client_ip || "—"}</span>
                          <span>状态码 {row.status_code}</span>
                          <span className="sm:hidden">时间 {traceClock(row.created_at)}</span>
                          <span className="sm:hidden">耗时 {row.duration_ms} ms</span>
                        </div>
                        {detailLoading === row.id && !detail ? (
                          <p className="mt-3 text-xs text-muted-foreground">正在加载请求参数…</p>
                        ) : (
                          <div className="mt-3 space-y-3">
                            <div className="grid gap-3 lg:grid-cols-2">
                              <PayloadBlock title="请求参数" text={requestText(detail?.request_query, detail?.request_body)} />
                              <PayloadBlock title="返回参数" text={formatPayload(detail?.response_body)} />
                            </div>
                            {!detail ? null : detail.items.length === 0 ? (
                              <p className="text-xs text-muted-foreground">该请求未产生业务事件。</p>
                            ) : (
                              <div>
                                <p className="mb-2 text-[11px] font-medium text-muted-foreground">业务事件</p>
                                <ol className="space-y-2">
                                  {detail.items.map((event) => (
                                    <li key={event.id} className="flex flex-wrap items-baseline gap-x-3 gap-y-1 text-sm">
                                      <span className={cn("size-1.5 shrink-0 self-center rounded-full", event.status === "failed" ? "bg-destructive" : "bg-foreground/60")} aria-hidden />
                                      <span className="font-medium">{event.action_label}</span>
                                      <span className={cn("text-xs", event.status === "failed" ? "text-destructive" : "text-muted-foreground")}>{event.status_label}</span>
                                      <span className="min-w-0 flex-1 text-xs text-muted-foreground">{event.message || entityText(event)}</span>
                                      <time dateTime={event.created_at || undefined} className="font-mono text-[11px] text-muted-foreground">{traceClock(event.created_at)}</time>
                                    </li>
                                  ))}
                                </ol>
                              </div>
                            )}
                          </div>
                        )}
                      </div>
                    ) : null}
                  </li>
                )
              })}
            </ol>
            {data.total > data.page_size ? (
              <div className="flex items-center justify-end gap-3 border-t px-5 py-3 text-sm">
                <span className="text-muted-foreground">共 {data.total} 条</span>
                <button type="button" disabled={page <= 1} onClick={() => setPage(page - 1)} className="rounded border px-3 py-1 disabled:opacity-40">上一页</button>
                <span>{page}</span>
                <button type="button" disabled={page * data.page_size >= data.total} onClick={() => setPage(page + 1)} className="rounded border px-3 py-1 disabled:opacity-40">下一页</button>
              </div>
            ) : null}
          </div>
        )}
      </section>
    </div>
  )
}

function Metric({ label, value, detail, tone }: { label: string; value: string; detail: string; tone?: "warn" | "danger" }) {
  return (
    <div>
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className={cn("mt-1 text-2xl font-semibold tabular-nums", tone === "danger" && "text-destructive", tone === "warn" && "text-amber-600")}>{value}</dd>
      <dd className="mt-0.5 text-xs text-muted-foreground">{detail}</dd>
    </div>
  )
}

function FilterField({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="space-y-1.5 text-xs text-muted-foreground">
      {label}
      {children}
    </label>
  )
}

function MethodBadge({ method }: { method: string }) {
  const tone: Record<string, string> = {
    GET: "bg-muted text-foreground",
    POST: "bg-emerald-100 text-emerald-900 dark:bg-emerald-900/40 dark:text-emerald-100",
    PUT: "bg-amber-100 text-amber-900 dark:bg-amber-900/40 dark:text-amber-100",
    PATCH: "bg-amber-100 text-amber-900 dark:bg-amber-900/40 dark:text-amber-100",
    DELETE: "bg-red-100 text-red-900 dark:bg-red-900/40 dark:text-red-100",
  }
  return <span className={cn("inline-flex w-14 justify-center rounded px-1.5 py-0.5 font-mono text-[11px] font-medium", tone[method] || "bg-muted")}>{method}</span>
}

function StatusBadge({ code }: { code: number }) {
  const tone = code >= 500 ? "bg-red-100 text-red-900 dark:bg-red-900/40 dark:text-red-100" : code >= 400 ? "bg-amber-100 text-amber-900 dark:bg-amber-900/40 dark:text-amber-100" : "bg-muted text-foreground"
  return <span className={cn("inline-flex min-w-11 justify-center rounded px-1.5 py-0.5 font-mono text-[11px] tabular-nums", tone)}>{code}</span>
}

function PayloadBlock({ title, text }: { title: string; text: string }) {
  return (
    <div className="min-w-0 overflow-hidden rounded-lg border bg-background/70">
      <p className="border-b px-3 py-1.5 text-[11px] font-medium text-muted-foreground">{title}</p>
      {text ? (
        <pre className="max-h-56 overflow-auto whitespace-pre-wrap break-all px-3 py-2 font-mono text-[11px] leading-5">{text}</pre>
      ) : (
        <p className="px-3 py-2 text-xs text-muted-foreground">无</p>
      )}
    </div>
  )
}

function formatPayload(value?: string | null) {
  if (!value) return ""
  try {
    return JSON.stringify(JSON.parse(value), null, 2)
  } catch {
    return value
  }
}

function requestText(query?: string | null, body?: string | null) {
  const parts: string[] = []
  if (query) parts.push(`?${query}`)
  const formatted = formatPayload(body)
  if (formatted) parts.push(formatted)
  return parts.join("\n\n")
}

function traceClock(value: string | null) {
  const date = parseServerTime(value)
  if (!date) return "—"
  const pad = (part: number) => String(part).padStart(2, "0")
  return `${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
}

function shortPath(value: string) {
  return value.replace(/^\/api\/v1/, "") || "/"
}

function entityText(event: TraceEvent) {
  if (!event.entity_no) return event.entity_type
  return `${event.entity_type} · ${event.entity_no}`
}
