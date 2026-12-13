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
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")

  const load = useCallback(() => {
    setLoading(true)
    return Promise.all([
      api<Summary>("/dashboard/summary"),
      api<Trends>("/dashboard/trends?days=14"),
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
  }, [])

  useEffect(() => {
    const timer = window.setTimeout(() => void load(), 0)
    return () => window.clearTimeout(timer)
  }, [load])

  const metrics = summary?.metrics

  return (
    <div className="space-y-7">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-3xl font-bold tracking-tight">工作台</h1>
          <p className="mt-1.5 text-sm text-muted-foreground">查看经营概况，处理今天的运营事项。</p>
        </div>
        <Button type="button" variant="outline" size="sm" onClick={() => void load()} disabled={loading}>
          <RefreshCw className={cn("size-3.5", loading && "animate-spin")} />
          刷新数据
        </Button>
      </div>

      {error ? (
        <div className="rounded-xl border border-destructive/30 bg-destructive/5 p-6 text-sm text-destructive">
          {error}
        </div>
      ) : null}

      <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4" aria-label="经营指标">
        <MetricCard
          title="商品总数"
          value={metrics ? String(metrics.products_total) : "—"}
          detail={metrics ? `可售 ${metrics.products_available} · 刊登 ${metrics.listings_total}` : "商品库中的全部商品"}
          icon={ShoppingBag}
          href="/products"
        />
        <MetricCard
          title="今日订单"
          value={metrics ? String(metrics.orders_today) : "—"}
          detail={metrics ? `累计订单 ${metrics.orders_total}` : "今天的订单数"}
          icon={PackageCheck}
          href="/orders"
        />
        <MetricCard
          title="今日销售额"
          value={metrics ? formatMoney(metrics.currency, metrics.sales_today) : "—"}
          detail={metrics ? `待发货 ${metrics.pending_shipment} 单` : "已付款订单金额"}
          icon={Activity}
          href="/orders/pending-shipment"
        />
        <MetricCard
          title="需要处理"
          value={metrics ? String(metrics.failed_tasks + metrics.pending_shipment + metrics.aftersales) : "—"}
          detail={metrics ? `失败任务 ${metrics.failed_tasks} · 待发货 ${metrics.pending_shipment} · 售后 ${metrics.aftersales}` : "失败任务与待办"}
          icon={TriangleAlert}
          href="/tasks/failed"
          tone={metrics && metrics.failed_tasks > 0 ? "warn" : undefined}
        />
      </section>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1.7fr)_minmax(300px,1fr)]">
        <section className="min-w-0 rounded-xl border bg-card p-6 shadow-xs">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <h2 className="text-lg font-semibold">经营趋势</h2>
              <p className="mt-1 text-sm text-muted-foreground">
                近 {trends?.days ?? 14} 天订单与销售额
                {metrics && metrics.shelf_events_today > 0 ? ` · 今日上下架 ${metrics.shelf_events_today} 次` : ""}
              </p>
            </div>
          </div>
          <div className="mt-6">
            {loading && !trends ? (
              <div className="flex h-72 items-center justify-center rounded-lg border border-dashed bg-muted/30 text-sm text-muted-foreground">
                正在加载趋势…
              </div>
            ) : (
              <TrendChart series={trends?.series ?? []} />
            )}
          </div>
        </section>

        <section className="self-start rounded-xl border bg-card p-6 shadow-xs">
          <h2 className="text-lg font-semibold">快捷处理</h2>
          <p className="mt-1 text-sm text-muted-foreground">常用运营流程</p>
          <div className="mt-5 divide-y">
            {[
              { title: "采购建档", detail: "在采购管理中上传商品图并新建商品", icon: PackagePlus, href: "/products/procurement" },
              { title: "订单发货", detail: "处理已付款的待发货订单", icon: ShoppingBag, href: "/orders/pending-shipment" },
              { title: "发布商品", detail: "选择店铺并校验发布内容", icon: Send, href: "/publishing" },
            ].map((item) => {
              const Icon = item.icon
              return (
                <Link key={item.href} href={item.href} className="flex items-center gap-3 py-4 first:pt-0 last:pb-0 hover:text-primary focus-visible:outline-2 focus-visible:outline-ring">
                  <span className="flex size-9 shrink-0 items-center justify-center rounded-md bg-muted"><Icon className="size-4" /></span>
                  <span className="min-w-0 flex-1">
                    <span className="block text-sm font-medium">{item.title}</span>
                    <span className="mt-0.5 block text-xs text-muted-foreground">{item.detail}</span>
                  </span>
                  <ArrowRight className="size-4 text-muted-foreground" />
                </Link>
              )
            })}
          </div>
        </section>
      </div>

      <section className="rounded-xl border bg-card shadow-xs">
        <div className="flex items-center justify-between border-b px-6 py-4">
          <div>
            <h2 className="text-lg font-semibold">最近动态</h2>
            <p className="mt-0.5 text-sm text-muted-foreground">上架、下架、订单同步与发货的链路记录</p>
          </div>
          <Link href="/system/traces" className="text-sm font-medium underline-offset-4 hover:underline">
            接口追踪
          </Link>
        </div>
        {loading && !summary ? (
          <p className="p-8 text-center text-sm text-muted-foreground">正在加载动态…</p>
        ) : !summary?.recent_events.length ? (
          <p className="p-8 text-center text-sm text-muted-foreground">还没有业务动态。上下架商品或同步订单后会记录在这里。</p>
        ) : (
          <ol className="divide-y">
            {summary.recent_events.map((event) => {
              const Icon = eventIcons[event.action] ?? Activity
              return (
                <li key={event.id} className="flex items-center gap-3 px-6 py-3.5 text-sm">
                  <span className={cn("flex size-8 shrink-0 items-center justify-center rounded-md bg-muted", event.status === "failed" && "bg-destructive/10 text-destructive")}>
                    <Icon className="size-4" />
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="truncate">
                      <span className="font-medium">{event.action_label}</span>
                      {event.message ? <span className="text-muted-foreground"> · {event.message}</span> : null}
                    </p>
                    <p className="mt-0.5 text-xs text-muted-foreground">
                      {event.entity_no ? `${event.entity_type} · ${event.entity_no}` : event.entity_type}
                      {event.status === "failed" ? ` · ${event.status_label}` : ""}
                    </p>
                  </div>
                  <time dateTime={event.created_at || undefined} className="shrink-0 font-mono text-xs tabular-nums text-muted-foreground">
                    {eventClock(event.created_at)}
                  </time>
                </li>
              )
            })}
          </ol>
        )}
      </section>
    </div>
  )
}

function MetricCard({ title, value, detail, icon: Icon, href, tone }: { title: string; value: string; detail: string; icon: LucideIcon; href: string; tone?: "warn" }) {
  return (
    <Link href={href} className="rounded-xl border bg-card p-5 shadow-xs transition-colors hover:bg-accent focus-visible:outline-2 focus-visible:outline-ring">
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-medium">{title}</h2>
        <Icon className={cn("size-4 text-muted-foreground", tone === "warn" && "text-amber-600")} />
      </div>
      <p className={cn("mt-5 text-2xl font-semibold tabular-nums", tone === "warn" && "text-amber-600")}>{value}</p>
      <p className="mt-1 truncate text-xs text-muted-foreground">{detail}</p>
    </Link>
  )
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
            <p className="rounded-md bg-background/90 px-3 py-1.5 text-xs text-muted-foreground">近 14 天暂无订单数据</p>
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
