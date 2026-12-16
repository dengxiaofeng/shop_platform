"use client"

import { useCallback, useEffect, useState } from "react"
import { ChevronDown, ChevronRight, RefreshCw } from "lucide-react"

import { Button } from "@/components/ui/button"
import { FilterSelect, toolbarFieldClass } from "@/components/ui/filter-select"
import { api } from "@/lib/api"
import { parseServerTime } from "@/lib/datetime"
import { cn } from "@/lib/utils"

type WebhookRow = {
  id: number
  account_id: number
  shop_name: string | null
  platform_code: string | null
  external_event_id: string
  event_type: string
  status: string
  status_label: string
  error: string | null
  payload: Record<string, unknown> | null
  created_at: string | null
  processed_at: string | null
}

type WebhookSummary = {
  total: number
  processed: number
  ignored: number
  failed: number
  rejected: number
  received: number
}

type WebhookList = {
  items: WebhookRow[]
  total: number
  page: number
  page_size: number
  range: string
  filters: { event_types: string[]; status_labels: Record<string, string> }
  summary: WebhookSummary
}

const RANGE_OPTIONS = [
  { value: "1h", label: "最近 1 小时" },
  { value: "24h", label: "最近 24 小时" },
  { value: "7d", label: "最近 7 天" },
  { value: "30d", label: "最近 30 天" },
]

const STATUS_DOT: Record<string, "neutral" | "success" | "muted" | "warning" | "danger"> = {
  processed: "success",
  ignored: "muted",
  received: "neutral",
  failed: "danger",
  rejected: "warning",
}

const EVENT_TYPE_LABELS: Record<string, string> = {
  "fen95.audit_result": "95分审核结果",
  "fen95.order_create": "95分订单创建",
  "fen95.order_paid": "95分订单支付",
  "fen95.order_cancel": "95分订单取消",
  "fen95.order_refund": "95分订单退款",
  "fen95.platform_ship": "95分平台发货",
  "fen95.seller_ship": "95分卖家发货",
  "fen95.aftersale_return": "95分售后退货",
  "fen95.aftersale_push": "95分售后推送",
  "fen95.aftersale_created": "95分售后创建",
  "fen95.buyer_submit": "95分买家下单",
  "fen95.buyer_paid": "95分买家付款",
  "fen95.buyer_cancel": "95分买家取消",
  "fen95.buyer_refund": "95分买家退款",
  "fen95.buyer_address_changed": "95分买家修改地址",
  "fen95.goods_audit": "95分商品审核",
  "fen95.listing_result": "95分上架结果",
  "fen95.batch_inspect_done": "95分批量查验完成",
  "fen95.callback": "95分回调",
  "fen95.unknown": "95分未知事件",
}

function eventTypeLabel(eventType: string) {
  return EVENT_TYPE_LABELS[eventType] ?? eventType
}

export function WebhooksPanel() {
  const [range, setRange] = useState("7d")
  const [status, setStatus] = useState("all")
  const [eventType, setEventType] = useState("")
  const [keyword, setKeyword] = useState("")
  const [page, setPage] = useState(1)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")
  const [data, setData] = useState<WebhookList | null>(null)
  const [expandedId, setExpandedId] = useState<number | null>(null)

  const load = useCallback(() => {
    setLoading(true)
    const params = new URLSearchParams({ range, page: String(page), page_size: "20", status })
    if (eventType) params.set("event_type", eventType)
    if (keyword.trim()) params.set("q", keyword.trim())
    return api<WebhookList>(`/system/webhooks?${params}`)
      .then((result) => {
        if (result.code !== 0 || !result.data) {
          setError(result.message || "无法加载 Webhook 回调记录")
          return
        }
        setData(result.data)
        setError("")
        setExpandedId(null)
      })
      .catch(() => setError("无法加载 Webhook 回调记录，请检查服务连接。"))
      .finally(() => setLoading(false))
  }, [eventType, keyword, page, range, status])

  useEffect(() => {
    const timer = window.setTimeout(() => void load(), keyword ? 300 : 0)
    return () => window.clearTimeout(timer)
  }, [load, keyword])

  const summary = data?.summary
  const statusLabels = data?.filters?.status_labels ?? {
    received: "已接收",
    processed: "已处理",
    ignored: "已忽略",
    failed: "处理失败",
    rejected: "验签/参数拒绝",
  }
  const eventTypes = data?.filters?.event_types ?? []
  const filtered = Boolean(status !== "all" || eventType || keyword.trim())

  return (
    <div className="space-y-4">
      <section className="rounded-xl border bg-card p-5 shadow-xs">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="text-lg font-semibold tracking-tight">Webhook 回调</h1>
            <p className="mt-1 text-sm text-muted-foreground">
              95分等平台回调事件的接收、验签与处理结果；验签或参数被拒绝的回调也会保留原始报文。
            </p>
          </div>
          <Button type="button" variant="outline" size="sm" onClick={() => void load()} disabled={loading}>
            <RefreshCw className={cn("size-3.5", loading && "animate-spin")} />
            刷新
          </Button>
        </div>
        <dl className="mt-5 grid grid-cols-2 gap-4 sm:grid-cols-4">
          <Metric label="回调总数" value={summary ? String(summary.total) : "—"} detail="追踪窗口内" />
          <Metric
            label="已处理"
            value={summary ? String(summary.processed + summary.ignored) : "—"}
            detail={summary ? `${summary.processed} 已处理 · ${summary.ignored} 已忽略` : "—"}
          />
          <Metric
            label="验签/参数拒绝"
            value={summary ? String(summary.rejected) : "—"}
            tone={summary && summary.rejected > 0 ? "warn" : undefined}
            detail="签名或字段校验未通过"
          />
          <Metric
            label="处理失败/未完成"
            value={summary ? String(summary.failed + summary.received) : "—"}
            tone={summary && summary.failed > 0 ? "danger" : undefined}
            detail={summary ? `${summary.failed} 失败 · ${summary.received} 待处理` : "—"}
          />
        </dl>
      </section>

      <section className="overflow-hidden rounded-xl border bg-card shadow-xs">
        <div className="grid gap-3 border-b p-4 sm:grid-cols-2 lg:grid-cols-4">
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
          <FilterField label="处理状态">
            <FilterSelect
              label="处理状态"
              value={status}
              onValueChange={(value) => { setStatus(value); setPage(1) }}
              className="w-full"
              options={[
                { value: "all", label: "全部状态", dot: "neutral" as const },
                ...Object.entries(statusLabels).map(([value, label]) => ({
                  value,
                  label,
                  dot: STATUS_DOT[value] ?? ("neutral" as const),
                })),
              ]}
            />
          </FilterField>
          <FilterField label="事件类型">
            <FilterSelect
              label="事件类型"
              value={eventType}
              onValueChange={(value) => { setEventType(value); setPage(1) }}
              className="w-full"
              options={[{ value: "", label: "全部事件" }, ...eventTypes.map((item) => ({ value: item, label: eventTypeLabel(item) }))]}
            />
          </FilterField>
          <FilterField label="关键词">
            <input
              aria-label="搜索回调"
              value={keyword}
              onChange={(event) => { setKeyword(event.target.value); setPage(1) }}
              placeholder="请求编号、事件、错误或报文"
              className={cn(toolbarFieldClass, "w-full px-3")}
            />
          </FilterField>
        </div>

        {error ? <p className="p-8 text-center text-sm text-destructive">{error}</p> : loading && !data ? (
          <p className="p-12 text-center text-sm text-muted-foreground">正在加载…</p>
        ) : !data?.items.length ? (
          <div className="px-6 py-16 text-center">
            <p className="text-sm font-medium">{filtered ? "没有符合条件的回调" : "还没有回调记录"}</p>
            <p className="mx-auto mt-2 max-w-sm text-sm leading-6 text-muted-foreground">
              {filtered ? "调整状态、事件或关键词后再查。" : "平台回调到达时会自动记录在这里，包括验签失败被拒绝的请求。"}
            </p>
          </div>
        ) : (
          <div>
            <div className="hidden border-b bg-muted/30 px-5 py-2 text-xs text-muted-foreground sm:grid sm:grid-cols-[7rem_minmax(0,1fr)_10rem_7.5rem_3rem_2.5rem] sm:gap-3">
              <span>时间</span>
              <span>事件 / 请求编号</span>
              <span>店铺</span>
              <span>状态</span>
              <span className="text-right">次数</span>
              <span />
            </div>
            <ol>
              {data.items.map((row) => {
                const open = expandedId === row.id
                return (
                  <li key={row.id} className="border-b last:border-b-0">
                    <button
                      type="button"
                      onClick={() => setExpandedId(open ? null : row.id)}
                      className="grid w-full grid-cols-[minmax(0,1fr)_2.5rem] items-center gap-3 px-5 py-3 text-left hover:bg-muted/40 sm:grid-cols-[7rem_minmax(0,1fr)_10rem_7.5rem_3rem_2.5rem]"
                    >
                      <time dateTime={row.created_at || undefined} className="hidden font-mono text-xs tabular-nums text-muted-foreground sm:block">
                        {webhookClock(row.created_at)}
                      </time>
                      <span className="flex min-w-0 flex-col gap-0.5">
                        <span className="min-w-0 truncate text-sm">{eventTypeLabel(row.event_type)}</span>
                        <span className="min-w-0 truncate font-mono text-[11px] text-muted-foreground">
                          {row.external_event_id}
                        </span>
                        {row.error ? <span className="truncate text-xs text-destructive">{row.error}</span> : null}
                      </span>
                      <span className="hidden min-w-0 truncate text-xs text-muted-foreground sm:block">
                        {row.shop_name || `店铺 #${row.account_id}`}
                        {row.platform_code ? ` · ${row.platform_code}` : ""}
                      </span>
                      <span className="hidden sm:block"><WebhookStatusBadge status={row.status} label={row.status_label} /></span>
                      <span className="hidden text-right font-mono text-xs tabular-nums text-muted-foreground sm:block">
                        #{row.id}
                      </span>
                      <span className="flex items-center justify-end gap-1.5 text-xs text-muted-foreground">
                        <span className="sm:hidden"><WebhookStatusBadge status={row.status} label={row.status_label} /></span>
                        {open ? <ChevronDown className="size-4" /> : <ChevronRight className="size-4" />}
                      </span>
                    </button>
                    {open ? (
                      <div className="border-t bg-muted/20 px-5 py-4">
                        <div className="flex flex-wrap gap-x-6 gap-y-1 text-xs text-muted-foreground">
                          <span>接收时间 <span className="font-mono text-foreground">{webhookClock(row.created_at)}</span></span>
                          <span>处理时间 <span className="font-mono text-foreground">{webhookClock(row.processed_at)}</span></span>
                          <span>事件 <span className="text-foreground">{eventTypeLabel(row.event_type)}</span></span>
                          <span>店铺 <span className="text-foreground">{row.shop_name || `#${row.account_id}`}</span></span>
                        </div>
                        {row.error ? (
                          <div className="mt-3 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
                            {row.error}
                          </div>
                        ) : null}
                        <div className="mt-3">
                          <div className="min-w-0 overflow-hidden rounded-lg border bg-background/70">
                            <p className="border-b px-3 py-1.5 text-[11px] font-medium text-muted-foreground">回调报文</p>
                            {row.payload ? (
                              <pre className="max-h-72 overflow-auto whitespace-pre-wrap break-all px-3 py-2 font-mono text-[11px] leading-5">
                                {JSON.stringify(row.payload, null, 2)}
                              </pre>
                            ) : (
                              <p className="px-3 py-2 text-xs text-muted-foreground">无</p>
                            )}
                          </div>
                        </div>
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

function WebhookStatusBadge({ status, label }: { status: string; label: string }) {
  const tone: Record<string, string> = {
    processed: "bg-emerald-100 text-emerald-900 dark:bg-emerald-900/40 dark:text-emerald-100",
    ignored: "bg-muted text-muted-foreground",
    received: "bg-muted text-foreground",
    failed: "bg-red-100 text-red-900 dark:bg-red-900/40 dark:text-red-100",
    rejected: "bg-amber-100 text-amber-900 dark:bg-amber-900/40 dark:text-amber-100",
  }
  return (
    <span className={cn("inline-flex justify-center rounded px-1.5 py-0.5 text-[11px] font-medium", tone[status] || "bg-muted text-foreground")}>
      {label}
    </span>
  )
}

function webhookClock(value: string | null) {
  const date = parseServerTime(value)
  if (!date) return "—"
  const pad = (part: number) => String(part).padStart(2, "0")
  return `${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
}
