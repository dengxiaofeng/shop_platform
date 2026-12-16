"use client"

import { useEffect, useState } from "react"
import Link from "next/link"
import {
  Activity, ArrowDownToLine, ArrowRight, ArrowUpFromLine, Boxes, ChevronRight,
  ClipboardList, PackageCheck, PackagePlus, RefreshCw, Send,
  TriangleAlert, Truck,
} from "lucide-react"

import { Button } from "@/components/ui/button"
import { FilterSelect } from "@/components/ui/filter-select"
import { api } from "@/lib/api"
import { parseServerTime } from "@/lib/datetime"
import { cn } from "@/lib/utils"

type Metrics = {
  products_total: number
  products_available: number
  listings_total: number
  orders_total: number
  orders_today: number
  sales_today: string
  sales_today_by_currency?: Record<string, string>
  currency: string
  pending_shipment: number
  aftersales: number
  failed_tasks: number
  running_tasks: number
  shelf_events_today: number
}

type DayPoint = {
  date: string
  orders: number
  sales: string
  sales_by_currency?: Record<string, string>
  shelf_up: number
  shelf_down: number
  syncs: number
}

type RecentEvent = {
  id: number
  action: string
  action_label: string
  status: string
  status_label: string
  message: string | null
  entity_type: string
  entity_no: string | null
  created_at: string | null
}

type Channel = {
  code: string
  name: string
  orders_today: number
  pending_shipment: number
  sales_by_currency: Record<string, string>
}

type Summary = { metrics: Metrics; channels?: Channel[]; recent_events: RecentEvent[]; generated_at: string }
type Trends = { days: number; series: DayPoint[] }
type TrendMode = "orders" | "sales"

const eventIcons: Record<string, typeof Activity> = {
  "product.shelf_up": ArrowUpFromLine,
  "product.shelf_down": ArrowDownToLine,
  "order.synced": PackageCheck,
  "order.shipped": Truck,
  "order.sync": RefreshCw,
}

const shortcuts = [
  { title: "采购管理", href: "/products/procurement", icon: PackagePlus },
  { title: "多平台挂售", href: "/publishing", icon: Send },
  { title: "库存总览", href: "/inventory", icon: Boxes },
]

const countFormat = new Intl.NumberFormat("zh-CN")
const compactFormat = new Intl.NumberFormat("zh-CN", { notation: "compact", maximumFractionDigits: 1 })
const clockFormat = new Intl.DateTimeFormat("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" })
const dayFormat = new Intl.DateTimeFormat("zh-CN", { timeZone: "UTC", month: "long", day: "numeric", weekday: "long" })

export function DashboardOverview() {
  const [summary, setSummary] = useState<Summary | null>(null)
  const [trends, setTrends] = useState<Trends | null>(null)
  const [days, setDays] = useState(14)
  const [mode, setMode] = useState<TrendMode>("orders")
  const [currency, setCurrency] = useState("CNY")
  const [refresh, setRefresh] = useState(0)
  const [summaryLoading, setSummaryLoading] = useState(true)
  const [trendLoading, setTrendLoading] = useState(true)
  const [summaryError, setSummaryError] = useState("")
  const [trendError, setTrendError] = useState("")

  useEffect(() => {
    const controller = new AbortController()
    void api<Summary>("/dashboard/summary", { signal: controller.signal })
      .then((result) => {
        if (controller.signal.aborted) return
        if (result.code !== 0 || !result.data) {
          setSummaryError(result.message || "无法加载经营数据")
          return
        }
        setSummary(result.data)
        setSummaryError("")
      })
      .catch(() => {
        if (!controller.signal.aborted) setSummaryError("无法加载经营数据，请检查服务连接。")
      })
      .finally(() => {
        if (!controller.signal.aborted) setSummaryLoading(false)
      })
    return () => controller.abort()
  }, [refresh])

  useEffect(() => {
    const controller = new AbortController()
    void api<Trends>(`/dashboard/trends?days=${days}`, { signal: controller.signal })
      .then((result) => {
        if (controller.signal.aborted) return
        if (result.code !== 0 || !result.data) {
          setTrendError(result.message || "无法加载经营趋势")
          return
        }
        setTrends(result.data)
        setTrendError("")
      })
      .catch(() => {
        if (!controller.signal.aborted) setTrendError("无法加载经营趋势，请重试。")
      })
      .finally(() => {
        if (!controller.signal.aborted) setTrendLoading(false)
      })
    return () => controller.abort()
  }, [days, refresh])

  function refreshData() {
    setSummaryLoading(true)
    setTrendLoading(true)
    setRefresh((current) => current + 1)
  }

  const metrics = summary?.metrics
  const sales = metrics ? { [metrics.currency]: metrics.sales_today, ...metrics.sales_today_by_currency } : {}
  const series = trends?.days === days ? trends.series : []
  const currencies = [...new Set([...Object.keys(sales), ...series.flatMap((point) => Object.keys(point.sales_by_currency ?? {}))])]
  const selectedCurrency = currencies.includes(currency) ? currency : currencies[0] ?? currency
  const tasks = [
    { title: "待发货", count: metrics?.pending_shipment, href: "/orders/pending-shipment", icon: Truck, alert: false },
    { title: "售后订单", count: metrics?.aftersales, href: "/orders/aftersales", icon: Activity, alert: false },
    { title: "失败任务", count: metrics?.failed_tasks, href: "/tasks/failed", icon: TriangleAlert, alert: true },
  ]
  const inventory = [
    { title: "平台刊登记录", count: metrics?.listings_total },
    { title: "今日上下架", count: metrics?.shelf_events_today },
  ]

  return (
    <div className="w-full min-w-0 pb-8">
      <header className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">数据总览</h1>
          <p suppressHydrationWarning className="mt-1 text-xs text-muted-foreground">
            {dayFormat.format(parseServerTime(summary?.generated_at) ?? new Date())} <span aria-hidden>·</span> UTC
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          {summary && <span className="font-mono text-xs text-muted-foreground">更新于 {eventClock(summary.generated_at)}</span>}
          <Button type="button" variant="outline" size="sm" disabled={summaryLoading || trendLoading} onClick={refreshData}>
            <RefreshCw className={cn("size-3.5", (summaryLoading || trendLoading) && "motion-safe:animate-spin")} />刷新
          </Button>
        </div>
      </header>

      {summaryError && <p role="alert" className="mb-4 rounded-lg border border-destructive/25 bg-destructive/5 px-4 py-3 text-sm text-destructive">{summaryError}</p>}

      <section aria-labelledby="dashboard-today" className="overflow-hidden rounded-xl border bg-card">
        <div className="flex items-center justify-between gap-3 border-b px-5 py-3">
          <h2 id="dashboard-today" className="text-sm font-semibold">今日经营</h2>
          <Link href="/orders" className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground hover:underline">订单管理 <ArrowRight className="size-3.5" aria-hidden /></Link>
        </div>
        <div className="grid sm:grid-cols-[minmax(0,2fr)_minmax(0,1fr)_minmax(0,1fr)]">
          <div className="min-w-0 border-b px-5 py-4 sm:border-r sm:border-b-0">
            <p className="text-xs text-muted-foreground">已付款金额</p>
            <dl className="mt-2 flex flex-wrap gap-x-6 gap-y-2">
              {Object.entries(sales).map(([code, amount]) => (
                <div key={code} className="min-w-0">
                  <dt className="font-mono text-xs text-muted-foreground">{code}</dt>
                  <dd className="wrap-anywhere text-2xl font-semibold tracking-tight tabular-nums">{formatMoney(code, amount)}</dd>
                </div>
              ))}
              {!metrics && <div><dt className="sr-only">金额</dt><dd className="text-2xl">—</dd></div>}
            </dl>
          </div>
          <div className="col-span-1 grid grid-cols-2 divide-x sm:col-span-2">
            <div className="px-5 py-4">
              <p className="text-xs text-muted-foreground">新增订单</p>
              <p className="mt-2 text-2xl font-semibold tabular-nums">{formatCount(metrics?.orders_today)}</p>
              <p className="mt-1 text-xs text-muted-foreground">累计 {formatCount(metrics?.orders_total)} 单</p>
            </div>
            <div className="px-5 py-4">
              <p className="text-xs text-muted-foreground">可售商品</p>
              <p className="mt-2 text-2xl font-semibold tabular-nums">{formatCount(metrics?.products_available)}</p>
              <p className="mt-1 text-xs text-muted-foreground">商品总数 {formatCount(metrics?.products_total)}</p>
            </div>
          </div>
        </div>
      </section>

      <div className="mt-4 grid items-start gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(270px,0.43fr)]">
        <section aria-labelledby="dashboard-channels" className="min-w-0 overflow-hidden rounded-xl border bg-card">
          <div className="flex flex-wrap items-baseline justify-between gap-1 px-5 py-3">
            <h2 id="dashboard-channels" className="text-sm font-semibold">渠道经营</h2>
            <p className="text-xs text-muted-foreground">今日订单、实付与当前待发货</p>
          </div>
          {summary?.channels?.length ? (
            <table className="w-full table-fixed border-t text-left text-xs sm:text-sm">
              <thead className="border-b bg-muted/45 text-xs text-muted-foreground">
                <tr>
                  <th scope="col" className="w-[25%] px-3 py-2 font-medium sm:px-5">平台</th>
                  <th scope="col" className="w-[20%] px-1 py-2 text-right font-medium">新增订单</th>
                  <th scope="col" className="px-2 py-2 text-right font-medium">实付金额</th>
                  <th scope="col" className="w-[23%] px-3 py-2 text-right font-medium sm:px-5">待发货</th>
                </tr>
              </thead>
              <tbody className="divide-y">
                {summary.channels.map((channel) => (
                  <tr key={channel.code}>
                    <th scope="row" className="wrap-anywhere px-3 py-3 font-medium sm:px-5">{channel.name}</th>
                    <td className="px-1 py-3 text-right tabular-nums">{formatCount(channel.orders_today)}</td>
                    <td className="wrap-anywhere px-2 py-3 text-right tabular-nums">
                      {Object.keys(channel.sales_by_currency).length ? Object.entries(channel.sales_by_currency).map(([code, amount]) => (
                        <div key={code} className="flex flex-wrap justify-end gap-x-1.5">
                          <span className="text-[10px] text-muted-foreground">{code}</span> {formatMoney(code, amount)}
                        </div>
                      )) : <span className="text-muted-foreground">—</span>}
                    </td>
                    <td className="px-3 py-3 text-right tabular-nums sm:px-5">{formatCount(channel.pending_shipment)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : <p className="border-t px-5 py-6 text-sm text-muted-foreground">{summaryLoading ? "正在加载渠道数据…" : summary?.channels ? "暂无渠道成交或待发货订单" : "渠道数据暂不可用"}</p>}
        </section>

        <section aria-labelledby="dashboard-tasks" className="min-w-0 overflow-hidden rounded-xl border bg-card">
          <div className="flex flex-wrap items-baseline justify-between gap-1 border-b px-5 py-3">
            <h2 id="dashboard-tasks" className="text-sm font-semibold">履约与异常</h2>
            <span className="text-xs text-muted-foreground">进行中任务 {formatCount(metrics?.running_tasks)}</span>
          </div>
          <ul className="divide-y">
            {tasks.map(({ title, count, href, icon: Icon, alert }) => (
              <li key={href}>
                <Link href={href} className="group flex items-center gap-2.5 px-5 py-3 text-sm hover:bg-muted/50">
                  <Icon className="size-4 shrink-0 text-muted-foreground" aria-hidden />
                  <span className="flex-1 group-hover:underline">{title}</span>
                  <span className={cn("font-semibold tabular-nums", alert && Boolean(count) && "text-destructive")}>{formatCount(count)}</span>
                  <ChevronRight className="size-3.5 text-muted-foreground" aria-hidden />
                </Link>
              </li>
            ))}
          </ul>
        </section>

        <section aria-labelledby="dashboard-trends" className="min-w-0 rounded-xl border bg-card p-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 id="dashboard-trends" className="text-sm font-semibold">经营趋势</h2>
              <p className="mt-1 text-xs text-muted-foreground">{mode === "orders" ? "按订单入库日期统计" : "按付款日期和原币统计"}</p>
            </div>
            <ChoiceGroup label="趋势日期范围" options={[7, 14, 30]} value={days} renderLabel={(value) => `${value} 天`} onChange={(value) => {
              if (value === days) return
              setTrendError("")
              setTrendLoading(true)
              setDays(value)
            }} />
          </div>
          <div className="mt-5 flex flex-wrap items-center gap-2">
            <ChoiceGroup<TrendMode> label="趋势指标" options={["orders", "sales"]} value={mode} renderLabel={(value) => value === "orders" ? "订单量" : "已付款金额"} onChange={setMode} />
            {mode === "sales" && currencies.length > 1 && (
              <FilterSelect label="销售币种" className="h-8 min-w-24" highlight={false} value={selectedCurrency} onValueChange={setCurrency} options={currencies.map((code) => ({ value: code, label: code }))} />
            )}
          </div>
          {trendError && (
            <div role="alert" className="mt-4 flex flex-wrap items-center justify-between gap-2 text-sm text-destructive">
              <span>{trendError}</span><Button type="button" variant="secondary" size="sm" onClick={refreshData}>重试</Button>
            </div>
          )}
          {trendLoading && !series.length ? (
            <p role="status" className="grid min-h-64 place-items-center text-sm text-muted-foreground">正在加载趋势…</p>
          ) : series.length > 0 ? (
            <TrendChart key={`${days}:${mode}:${selectedCurrency}`} series={series} mode={mode} currency={selectedCurrency} />
          ) : !trendError && <p className="grid min-h-64 place-items-center text-sm text-muted-foreground">暂无趋势数据</p>}
        </section>

        <div className="min-w-0 space-y-4">
          <section aria-labelledby="dashboard-inventory" className="overflow-hidden rounded-xl border bg-card">
            <h2 id="dashboard-inventory" className="border-b px-5 py-3 text-sm font-semibold">挂售概况</h2>
            <dl className="divide-y">
              {inventory.map(({ title, count }) => (
                <div key={title} className="flex items-center justify-between gap-3 px-5 py-3 text-sm">
                  <dt className="text-muted-foreground">{title}</dt>
                  <dd className="font-semibold tabular-nums">{formatCount(count)}</dd>
                </div>
              ))}
            </dl>
          </section>
          <nav aria-label="快捷入口" className="divide-y overflow-hidden rounded-xl border bg-card">
            {shortcuts.map(({ title, href, icon: Icon }) => (
              <Link key={href} href={href} className="group flex items-center gap-2.5 px-5 py-3 text-sm hover:bg-muted/50 hover:underline">
                <Icon className="size-4 text-muted-foreground" aria-hidden />{title}
                <ArrowRight className="ml-auto size-4 text-muted-foreground" aria-hidden />
              </Link>
            ))}
          </nav>
        </div>
      </div>

      <div className="mt-5">
        <section aria-labelledby="dashboard-events" className="min-w-0">
          <h2 id="dashboard-events" className="mb-3 text-sm font-semibold">最近业务动态</h2>
          {summary?.recent_events.length ? (
            <div className="overflow-hidden rounded-xl border bg-card">
              <table className="w-full table-fixed text-left">
                <thead className="bg-muted/50 text-xs font-medium text-muted-foreground">
                  <tr><th scope="col" className="w-24 px-3 py-2 font-medium sm:w-32 sm:px-4">时间</th><th scope="col" className="px-2 py-2 font-medium">业务动作</th><th scope="col" className="w-20 px-3 py-2 text-right font-medium sm:w-24 sm:px-4">状态</th></tr>
                </thead>
                <tbody className="divide-y">
                  {summary.recent_events.map((event) => {
                    const Icon = eventIcons[event.action] ?? ClipboardList
                    return (
                      <tr key={event.id} className="align-top">
                        <td className="px-3 py-3 font-mono text-[11px] text-muted-foreground sm:px-4 sm:text-xs">
                          <time dateTime={parseServerTime(event.created_at)?.toISOString()}>{eventClock(event.created_at)}</time>
                        </td>
                        <td className="px-2 py-3">
                          <p className="flex items-start gap-2 text-sm font-medium"><Icon className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden />{event.action_label}</p>
                          <p className="mt-1 wrap-anywhere pl-6 text-xs text-muted-foreground">{event.message || event.entity_no || event.entity_type}</p>
                        </td>
                        <td className={cn("px-3 py-3 text-right text-xs text-muted-foreground sm:px-4", event.status === "failed" && "text-destructive")}>{event.status_label}</td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          ) : <p className="rounded-xl border px-4 py-6 text-sm text-muted-foreground">{summaryLoading ? "正在加载动态…" : summaryError ? "业务动态暂不可用" : "暂无业务动态"}</p>}
        </section>

      </div>
    </div>
  )
}

function ChoiceGroup<T extends string | number>({ label, options, value, renderLabel, onChange }: {
  label: string
  options: readonly T[]
  value: T
  renderLabel: (option: T) => string
  onChange: (option: T) => void
}) {
  return (
    <div role="group" aria-label={label} className="inline-flex max-w-full rounded-lg border border-border bg-muted/50 p-0.5">
      {options.map((option) => (
        <button key={option} type="button" aria-pressed={value === option} onClick={() => onChange(option)} className={cn("rounded-md px-2.5 py-1.5 text-xs font-medium focus-visible:outline-2 focus-visible:outline-ring", value === option ? "bg-card text-foreground shadow-xs" : "text-muted-foreground hover:text-foreground")}>
          {renderLabel(option)}
        </button>
      ))}
    </div>
  )
}

function TrendChart({ series, mode, currency }: { series: DayPoint[]; mode: TrendMode; currency: string }) {
  const [activeIndex, setActiveIndex] = useState(series.length - 1)
  const values = series.map((point) => mode === "orders" ? point.orders : Number(point.sales_by_currency?.[currency] ?? (currency === "CNY" && !point.sales_by_currency ? point.sales : 0)))
  const max = Math.max(0, ...values)
  const magnitude = 10 ** Math.floor(Math.log10(Math.max(max / 4, 1)))
  const step = [1, 2, 5, 10].map((factor) => factor * magnitude).find((value) => value * 4 >= max) ?? magnitude
  const active = series[activeIndex]
  const formatValue = (value: number) => mode === "orders" ? `${formatCount(value)} 单` : formatMoney(currency, value)

  return (
    <figure className="mt-4">
      <div className="flex gap-2 sm:gap-4">
        <div className="flex h-40 w-8 shrink-0 flex-col justify-between text-right font-mono text-[10px] tabular-nums text-muted-foreground sm:w-11" aria-hidden>
          {[4, 3, 2, 1, 0].map((tick) => <span key={tick}>{compactFormat.format(tick * step)}</span>)}
        </div>
        <div className="relative min-w-0 flex-1">
          <div className="pointer-events-none absolute inset-x-0 top-2 flex h-36 flex-col justify-between" aria-hidden>
            {Array.from({ length: 5 }, (_, index) => <div key={index} className={index === 4 ? "border-t border-foreground/25" : "border-t border-border"} />)}
          </div>
          {!max && <p className="pointer-events-none absolute inset-x-0 top-20 text-center text-xs text-muted-foreground">所选时段暂无{mode === "orders" ? "新增订单" : "已付款金额"}</p>}
          <div className="relative flex h-40 gap-px py-2 sm:gap-0.5">
            {series.map((point, index) => (
              <button
                key={point.date}
                type="button"
                aria-label={`${point.date}，${formatValue(values[index])}`}
                aria-pressed={activeIndex === index}
                onClick={() => setActiveIndex(index)}
                onFocus={() => setActiveIndex(index)}
                onPointerEnter={(event) => {
                  if (event.pointerType === "mouse") setActiveIndex(index)
                }}
                className={cn("relative flex min-w-0 flex-1 items-end justify-center focus-visible:z-10 focus-visible:outline-2 focus-visible:outline-ring", activeIndex === index && "bg-muted/70")}
              >
                {activeIndex === index && <span aria-hidden className="pointer-events-none absolute inset-y-0 left-1/2 border-l border-dashed border-foreground/30" />}
                <span aria-hidden className={cn("relative w-3/4 max-w-9 rounded-t-sm bg-chart-2", activeIndex === index && "bg-primary")} style={{ height: `${values[index] / (step * 4) * 100}%` }} />
              </button>
            ))}
          </div>
          <div className="flex justify-between font-mono text-[10px] tabular-nums text-muted-foreground" aria-hidden>
            {[series[0], series[Math.floor(series.length / 2)], series[series.length - 1]].map((point) => <span key={point.date}>{point.date.slice(5)}</span>)}
          </div>
        </div>
      </div>
      <figcaption className="mt-5 grid gap-y-3 rounded-xl border border-border bg-muted/35 px-4 py-3 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center sm:gap-x-4">
        <div className="min-w-0">
          <time dateTime={active.date} className="block font-mono text-[11px] text-muted-foreground">{active.date}</time>
          <strong className="mt-0.5 block wrap-anywhere font-mono text-lg tabular-nums">{formatValue(values[activeIndex])}</strong>
        </div>
        <dl className="grid grid-cols-3 gap-3 border-t border-border pt-2.5 sm:border-t-0 sm:border-l sm:pt-0 sm:pl-4">
          {[
            { label: "上架", value: active.shelf_up },
            { label: "下架", value: active.shelf_down },
            { label: "同步", value: active.syncs },
          ].map(({ label, value }) => (
            <div key={label}>
              <dt className="text-[11px] text-muted-foreground">{label}</dt>
              <dd className="mt-0.5 font-mono text-sm font-medium tabular-nums">{formatCount(value)}</dd>
            </div>
          ))}
        </dl>
      </figcaption>
    </figure>
  )
}

function formatCount(value: number | undefined) {
  return value === undefined ? "—" : countFormat.format(value)
}

function formatMoney(currency: string, value: string | number) {
  if (!/^[A-Z]{3}$/i.test(currency)) return `${currency} ${countFormat.format(Number(value))}`
  return new Intl.NumberFormat("zh-CN", { style: "currency", currency, currencyDisplay: "narrowSymbol" }).format(Number(value))
}

function eventClock(value: string | null) {
  const date = parseServerTime(value)
  return date ? clockFormat.format(date) : "—"
}
