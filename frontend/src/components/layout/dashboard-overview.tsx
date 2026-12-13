"use client"

import { useCallback, useEffect, useRef, useState } from "react"
import Link from "next/link"
import {
  ArrowDownToLine,
  ArrowRight,
  ArrowUpFromLine,
  Activity,
  PackageCheck,
  PackagePlus,
  Clock3,
  Boxes,
  CalendarDays,
  RefreshCw,
  Send,
  ShoppingBag,
  TriangleAlert,
  Truck,
  type LucideIcon,
} from "lucide-react"

import { Button } from "@/components/ui/button"
import { api } from "@/lib/api"
import { cn } from "@/lib/utils"

type Metrics = {
  products_total: number
  products_available: number
  listings_total: number
  orders_total: number
  orders_today: number
  sales_today: string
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

type Summary = {
  metrics: Metrics
  sparkline: DayPoint[]
  recent_events: RecentEvent[]
  generated_at: string
}

type Trends = { days: number; series: DayPoint[] }

const eventIcons: Record<string, LucideIcon> = {
  "product.shelf_up": ArrowUpFromLine,
  "product.shelf_down": ArrowDownToLine,
  "order.synced": PackageCheck,
  "order.shipped": Truck,
  "order.refund_requested": Activity,
  "order.sync": RefreshCw,
}

export function DashboardOverview() {
  const [summary, setSummary] = useState<Summary | null>(null)
  const [trends, setTrends] = useState<Trends | null>(null)
  const [days, setDays] = useState(14)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")

  const load = useCallback(() => {
    setLoading(true)
    return Promise.all([
      api<Summary>("/dashboard/summary"),
      api<Trends>(`/dashboard/trends?days=${days}`),
    ])
      .then(([summaryResult, trendsResult]) => {
        if (summaryResult.code !== 0 || !summaryResult.data) {
          setError(summaryResult.message || "无法加载经营数据")
          return
        }
        setSummary(summaryResult.data)
        if (trendsResult.code === 0 && trendsResult.data) setTrends(trendsResult.data)
        setError("")
      })
      .catch(() => setError("无法加载经营数据，请检查服务连接。"))
      .finally(() => setLoading(false))
  }, [days])

  useEffect(() => {
    const timer = window.setTimeout(() => void load(), 0)
    return () => window.clearTimeout(timer)
  }, [load])

  const metrics = summary?.metrics
  const attention = metrics ? metrics.failed_tasks + metrics.pending_shipment + metrics.aftersales : null
  const dateLabel = new Intl.DateTimeFormat("zh-CN", { month: "long", day: "numeric", weekday: "long" }).format(new Date())
  const tasks = [
    { title: "待发货订单", count: metrics?.pending_shipment, detail: "已付款，等待履约", href: "/orders/pending-shipment", icon: Truck, color: "text-amber-700 dark:text-amber-400", bg: "bg-amber-50 dark:bg-amber-500/10" },
    { title: "失败任务", count: metrics?.failed_tasks, detail: "检查异常并重新处理", href: "/tasks/failed", icon: TriangleAlert, color: "text-rose-700 dark:text-rose-400", bg: "bg-rose-50 dark:bg-rose-500/10" },
    { title: "售后订单", count: metrics?.aftersales, detail: "跟进退款及售后", href: "/orders", icon: Activity, color: "text-sky-700 dark:text-sky-400", bg: "bg-sky-50 dark:bg-sky-500/10" },
  ]

  return (
    <div className="mx-auto w-full max-w-[1600px] space-y-6 pb-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <div className="mb-2 flex items-center gap-2 text-xs font-medium text-muted-foreground"><CalendarDays className="size-3.5" />{dateLabel}</div>
          <h1 className="text-2xl font-semibold tracking-tight md:text-3xl">数据总览</h1>
          <p className="mt-1 text-sm text-muted-foreground">掌握今日经营表现与需要跟进的事项</p>
        </div>
        <Button type="button" variant="outline" size="sm" onClick={() => void load()} disabled={loading}>
          <RefreshCw className={cn("size-3.5", loading && "animate-spin")} />刷新数据
        </Button>
      </div>

      {error && <div role="alert" className="rounded-xl border border-destructive/30 bg-destructive/5 px-5 py-4 text-sm text-destructive">{error}</div>}

      <section aria-label="今日经营概况" className="grid overflow-hidden rounded-2xl bg-[#183b36] text-white shadow-sm lg:grid-cols-[1.45fr_1fr_1fr] dark:bg-[#183b36]">
        <div className="relative overflow-hidden px-6 py-7 md:px-8 md:py-8">
          <div className="pointer-events-none absolute -right-12 -top-24 size-64 rounded-full border border-white/10" />
          <div className="pointer-events-none absolute -right-3 -top-12 size-48 rounded-full border border-white/10" />
          <p className="text-sm text-white/65">今日销售额</p>
          <p className="mt-3 text-4xl font-semibold tracking-tight tabular-nums md:text-5xl">{metrics ? formatMoney(metrics.currency, metrics.sales_today) : "—"}</p>
          <p className="mt-5 text-xs text-white/55">已付款订单金额 · {summary ? `更新于 ${eventClock(summary.generated_at)}` : "正在获取数据"}</p>
        </div>
        <Link href="/orders" className="group flex flex-col justify-between border-t border-white/15 px-6 py-7 transition-colors hover:bg-white/5 lg:border-l lg:border-t-0 md:px-7">
          <div className="flex items-start justify-between"><span className="text-sm text-white/65">今日订单</span><PackageCheck className="size-5 text-[#aed2bc]" /></div>
          <div><p className="mt-5 text-4xl font-semibold tabular-nums">{metrics?.orders_today ?? "—"}<span className="ml-1 text-base font-normal text-white/55">单</span></p><p className="mt-2 flex items-center justify-between text-xs text-white/55">累计订单 {metrics?.orders_total ?? "—"}<ArrowRight className="size-4 transition-transform group-hover:translate-x-1" /></p></div>
        </Link>
        <Link href="/orders/pending-shipment" className="group flex flex-col justify-between border-t border-white/15 px-6 py-7 transition-colors hover:bg-white/5 lg:border-l lg:border-t-0 md:px-7">
          <div className="flex items-start justify-between"><span className="text-sm text-white/65">待处理事项</span><Clock3 className="size-5 text-[#aed2bc]" /></div>
          <div><p className="mt-5 text-4xl font-semibold tabular-nums">{attention ?? "—"}<span className="ml-1 text-base font-normal text-white/55">项</span></p><p className="mt-2 flex items-center justify-between text-xs text-white/55">发货、失败任务与售后<ArrowRight className="size-4 transition-transform group-hover:translate-x-1" /></p></div>
        </Link>
      </section>

      <section aria-label="商品与任务指标" className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <MetricCard title="商品总数" value={metrics?.products_total} detail="商品库中的全部商品" icon={ShoppingBag} href="/products" />
        <MetricCard title="可售商品" value={metrics?.products_available} detail="当前可销售的商品" icon={PackageCheck} href="/products" />
        <MetricCard title="平台刊登" value={metrics?.listings_total} detail="已建立的平台商品记录" icon={Boxes} href="/publishing" />
        <MetricCard title="进行中任务" value={metrics?.running_tasks} detail="排队、执行或重试中" icon={RefreshCw} href="/tasks" />
      </section>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1.55fr)_minmax(340px,1fr)]">
        <section className="min-w-0 rounded-2xl border bg-card p-5 shadow-xs md:p-6">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div><h2 className="text-base font-semibold">经营趋势</h2><p className="mt-1 text-xs text-muted-foreground">订单量与销售额的每日变化</p></div>
            <div aria-label="趋势时间范围" className="flex rounded-lg bg-muted p-1">
              {([7, 14, 30] as const).map((value) => <button key={value} type="button" aria-pressed={days === value} onClick={() => setDays(value)} className={cn("rounded-md px-2.5 py-1 text-xs transition-colors", days === value ? "bg-card font-medium text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground")}>{value}天</button>)}
            </div>
          </div>
          <div className="mt-6">{loading && !trends ? <div className="flex h-72 items-center justify-center text-sm text-muted-foreground">正在加载趋势…</div> : <TrendChart series={trends?.series ?? []} />}</div>
        </section>

        <section className="rounded-2xl border bg-card p-5 shadow-xs md:p-6">
          <div className="flex items-start justify-between"><div><h2 className="text-base font-semibold">待处理事项</h2><p className="mt-1 text-xs text-muted-foreground">优先处理影响履约的工作</p></div><span className="rounded-full bg-muted px-2.5 py-1 text-xs tabular-nums text-muted-foreground">共 {attention ?? "—"} 项</span></div>
          <div className="mt-5 space-y-2">
            {tasks.map((task) => { const Icon = task.icon; return <Link key={task.title} href={task.href} className="group flex items-center gap-3 rounded-xl border border-transparent bg-muted/45 px-3.5 py-3 transition-colors hover:border-border hover:bg-muted"><span className={cn("flex size-10 shrink-0 items-center justify-center rounded-lg", task.bg, task.color)}><Icon className="size-4.5" /></span><span className="min-w-0 flex-1"><span className="block text-sm font-medium">{task.title}</span><span className="mt-0.5 block text-xs text-muted-foreground">{task.detail}</span></span><span className="text-lg font-semibold tabular-nums">{task.count ?? "—"}</span><ArrowRight className="size-3.5 text-muted-foreground transition-transform group-hover:translate-x-0.5" /></Link> })}
          </div>
          <p className="mt-5 border-t pt-4 text-xs text-muted-foreground">今日上下架 {metrics?.shelf_events_today ?? "—"} 次</p>
        </section>
      </div>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1.55fr)_minmax(340px,1fr)]">
        <section className="min-w-0 overflow-hidden rounded-2xl border bg-card shadow-xs">
          <div className="flex items-center justify-between border-b px-5 py-4 md:px-6"><div><h2 className="text-base font-semibold">最近动态</h2><p className="mt-1 text-xs text-muted-foreground">最近的业务操作与同步记录</p></div><Link href="/system/traces" className="text-xs font-medium text-muted-foreground hover:text-foreground">查看全部 <ArrowRight className="inline size-3" /></Link></div>
          {loading && !summary ? <p className="p-8 text-center text-sm text-muted-foreground">正在加载动态…</p> : !summary?.recent_events.length ? <p className="p-8 text-center text-sm text-muted-foreground">暂无业务动态</p> : <ol className="divide-y divide-border/70">{summary.recent_events.map((event) => { const Icon = eventIcons[event.action] ?? Activity; return <li key={event.id} className="flex items-start gap-3 px-5 py-3.5 md:px-6"><span className={cn("mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-lg bg-muted text-muted-foreground", event.status === "failed" && "bg-destructive/10 text-destructive")}><Icon className="size-4" /></span><div className="min-w-0 flex-1"><p className="truncate text-sm font-medium">{event.action_label}{event.status === "failed" && <span className="ml-2 text-xs text-destructive">{event.status_label}</span>}</p><p className="mt-0.5 truncate text-xs text-muted-foreground">{event.message || event.entity_no || event.entity_type}</p></div><time dateTime={event.created_at || undefined} className="shrink-0 pt-1 text-xs tabular-nums text-muted-foreground">{eventClock(event.created_at)}</time></li> })}</ol>}
        </section>
        <section className="self-start rounded-2xl border bg-card p-5 shadow-xs md:p-6"><h2 className="text-base font-semibold">快捷入口</h2><p className="mt-1 text-xs text-muted-foreground">继续日常运营流程</p><div className="mt-5 divide-y">{[{ title: "采购建档", detail: "录入并整理新商品", icon: PackagePlus, href: "/products/procurement" }, { title: "发布商品", detail: "选择店铺并校验内容", icon: Send, href: "/publishing" }, { title: "订单发货", detail: "处理已付款订单", icon: Truck, href: "/orders/pending-shipment" }].map((item) => { const Icon = item.icon; return <Link key={item.href} href={item.href} className="group flex items-center gap-3 py-4 first:pt-0 last:pb-0"><span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-muted"><Icon className="size-4" /></span><span className="min-w-0 flex-1"><span className="block text-sm font-medium">{item.title}</span><span className="mt-0.5 block text-xs text-muted-foreground">{item.detail}</span></span><ArrowRight className="size-4 text-muted-foreground transition-transform group-hover:translate-x-1" /></Link> })}</div></section>
      </div>
    </div>
  )
}

function MetricCard({ title, value, detail, icon: Icon, href }: { title: string; value?: number; detail: string; icon: LucideIcon; href: string }) {
  return <Link href={href} className="group rounded-2xl border bg-card p-5 shadow-xs transition-colors hover:border-[#80aa95] hover:bg-accent/30 focus-visible:outline-2 focus-visible:outline-ring"><div className="flex items-start justify-between"><p className="text-sm text-muted-foreground">{title}</p><span className="flex size-8 items-center justify-center rounded-lg bg-[#eaf3ec] text-[#35745c] dark:bg-emerald-500/10 dark:text-emerald-300"><Icon className="size-4" /></span></div><p className="mt-2 text-3xl font-semibold tabular-nums">{value ?? "—"}</p><div className="mt-3 flex items-center justify-between gap-2 text-xs text-muted-foreground"><span>{detail}</span><ArrowRight className="size-3.5 shrink-0 transition-transform group-hover:translate-x-0.5" /></div></Link>
}

function TrendChart({ series }: { series: DayPoint[] }) {
  const chartRef = useRef<HTMLDivElement>(null)
  const [chartWidth, setChartWidth] = useState(640)

  useEffect(() => {
    const element = chartRef.current
    if (!element) return
    const observer = new ResizeObserver(([entry]) => {
      const nextWidth = Math.round(entry.contentRect.width)
      if (nextWidth > 0) setChartWidth(nextWidth)
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [series.length])

  if (!series.length) {
    return (
      <div className="flex h-72 items-center justify-center rounded-lg border border-dashed bg-muted/30 px-4 text-center">
        <div>
          <p className="text-sm font-medium">暂无趋势数据</p>
          <p className="mt-1 text-xs text-muted-foreground">有订单或上下架动作后会在这里显示。</p>
        </div>
      </div>
    )
  }
  const width = chartWidth
  const height = 256
  const padding = { top: 18, right: 18, bottom: 32, left: 38 }
  const innerWidth = width - padding.left - padding.right
  const innerHeight = height - padding.top - padding.bottom
  const maxOrders = Math.max(1, ...series.map((point) => point.orders))
  const maxSales = Math.max(1, ...series.map((point) => Number(point.sales)))
  const step = innerWidth / series.length
  const barWidth = Math.min(Math.max(step * 0.42, 4), 28)
  const orderY = (value: number) => padding.top + innerHeight - (value / maxOrders) * innerHeight
  const salesY = (value: number) => padding.top + innerHeight - (value / maxSales) * innerHeight
  const linePath = series
    .map((point, index) => `${index === 0 ? "M" : "L"}${padding.left + step * index + step / 2},${salesY(Number(point.sales))}`)
    .join(" ")
  const gridValues = [0, 0.5, 1]
  const hasData = series.some((point) => point.orders > 0 || Number(point.sales) > 0)

  return (
    <div>
      <div className="flex items-center gap-4 text-xs text-muted-foreground">
        <span className="inline-flex items-center gap-1.5"><span className="size-2.5 rounded-sm bg-foreground/25" aria-hidden />订单数</span>
        <span className="inline-flex items-center gap-1.5"><span className="h-0.5 w-4 rounded bg-foreground" aria-hidden />销售额</span>
      </div>
      <div ref={chartRef} className="relative mt-2 min-w-0">
        <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label={`近 ${series.length} 天订单与销售额趋势`} className="block h-64 w-full">
          {gridValues.map((ratio) => {
            const y = padding.top + innerHeight - ratio * innerHeight
            return (
              <g key={ratio}>
                <line x1={padding.left} y1={y} x2={width - padding.right} y2={y} stroke="currentColor" strokeOpacity={0.12} strokeDasharray={ratio === 0 ? "0" : "3 4"} />
                <text x={padding.left - 6} y={y + 3.5} textAnchor="end" className="fill-muted-foreground font-mono text-[9px]">
                  {Math.round(maxOrders * ratio)}
                </text>
              </g>
            )
          })}
          {series.map((point, index) => {
            const x = padding.left + step * index + step / 2
            const y = orderY(point.orders)
            return (
              <g key={point.date}>
                <rect
                  x={x - barWidth / 2}
                  y={y}
                  width={barWidth}
                  height={padding.top + innerHeight - y}
                  rx={2}
                  className="fill-primary/20"
                >
                  <title>{`${point.date}：${point.orders} 单 · ¥${point.sales} · 上架 ${point.shelf_up} / 下架 ${point.shelf_down}`}</title>
                </rect>
                {index % (width < 520 ? 3 : 2) === 0 ? (
                  <text x={x} y={height - 10} textAnchor="middle" className="fill-muted-foreground font-mono text-[9px]">
                    {point.date.slice(5)}
                  </text>
                ) : null}
              </g>
            )
          })}
          <path d={linePath} fill="none" className="stroke-primary" strokeWidth={2} strokeLinejoin="round" />
          {series.map((point, index) => {
            const x = padding.left + step * index + step / 2
            const y = salesY(Number(point.sales))
            return (
              <circle key={`dot-${point.date}`} cx={x} cy={y} r={2.5} className="fill-background stroke-primary" strokeWidth={1.6}>
                <title>{`${point.date}：销售额 ¥${point.sales}`}</title>
              </circle>
            )
          })}
        </svg>
        {!hasData ? (
          <div className="pointer-events-none absolute inset-0 flex items-center justify-center">
            <p className="rounded-md bg-background/90 px-3 py-1.5 text-xs text-muted-foreground">所选时段暂无订单数据</p>
          </div>
        ) : null}
      </div>
    </div>
  )
}

function formatMoney(currency: string, value: string) {
  const amount = Number(value || 0)
  const symbol = currency === "CNY" ? "¥" : `${currency} `
  return `${symbol}${amount.toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

function eventClock(value: string | null) {
  if (!value) return "—"
  return value.slice(5, 16).replace("T", " ")
}
