"use client"

import Link from "next/link"
import { useCallback, useEffect, useMemo, useState } from "react"
import { AlertTriangle, History, Loader2, Package, RefreshCw, ShoppingBag, Truck } from "lucide-react"
import { toast } from "sonner"

import { OrderSubNav, orderViewByPath } from "@/components/layout/order-sub-nav"
import { usePermissions } from "@/components/layout/permissions-context"
import { Button } from "@/components/ui/button"
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import { findPage } from "@/config/navigation"
import { api } from "@/lib/api"
import { cn } from "@/lib/utils"

type OrderSummary = {
  total: number
  unpaid: number
  pending_shipment: number
  shipped: number
  completed: number
  aftersales: number
  conflicts: number
}

type OrderLine = { title?: string; quantity: number; unit_price: string; currency: string }

type OrderRow = {
  id: number
  order_no: string
  external_order_id: string
  platform: string
  shop: string
  account_id: number
  buyer_name_masked: string | null
  payment_status: string
  fulfillment_status: string
  aftersale_status: string
  amount: string
  currency: string
  paid_at: string | null
  created_at: string | null
  item_count: number
  preview: string
  lines?: OrderLine[]
}

type PlatformOption = { id: number; name: string }

type OrderList = {
  items: OrderRow[]
  total: number
  page: number
  page_size: number
  summary: OrderSummary
  filters?: { platforms: PlatformOption[] }
}

type OrderEvent = {
  id: number
  action: string
  action_label: string
  status: string
  status_label: string
  message: string | null
  entity_no: string | null
  created_at: string | null
}

type OrderDetail = OrderRow & {
  items: { id: number; title: string | null; quantity: number; unit_price: string; currency: string }[]
  shipments: { id: number; carrier: string | null; tracking_no: string | null; status: string; shipped_at: string | null }[]
  refunds: { id: number; amount: string; currency: string; status: string; reason: string | null }[]
  events: OrderEvent[]
}

const orderStatusOptions: { value: string; label: string }[] = [
  { value: "", label: "全部状态" },
  { value: "payment:unpaid", label: "待付款" },
  { value: "payment:paid", label: "已付款" },
  { value: "payment:cancelled", label: "已取消" },
  { value: "fulfillment:pending_shipment", label: "待发货" },
  { value: "fulfillment:shipped", label: "已发货" },
  { value: "fulfillment:completed", label: "已完成" },
  { value: "fulfillment:inventory_conflict", label: "库存冲突" },
  { value: "aftersale:active", label: "售后中" },
]

const paymentLabel: Record<string, string> = {
  unpaid: "待付款",
  paid: "已付款",
  partially_refunded: "部分退款",
  refunded: "已退款",
  cancelled: "已取消",
}

const fulfillmentLabel: Record<string, string> = {
  unfulfilled: "未履约",
  pending_shipment: "待发货",
  shipped: "已发货",
  completed: "已完成",
  cancelled: "已取消",
  inventory_conflict: "库存冲突",
}

const aftersaleLabel: Record<string, string> = {
  none: "无售后",
  requested: "售后申请中",
  returning: "退货中",
  refunding: "退款中",
  completed: "售后完成",
  rejected: "已驳回",
}

function StatusPill({ tone, children }: { tone: "neutral" | "warn" | "ok" | "danger"; children: React.ReactNode }) {
  return (
    <span
      className={cn(
        "inline-flex rounded-full border px-2 py-0.5 text-xs font-medium",
        tone === "ok" && "border-emerald-200/80 bg-emerald-50 text-emerald-900 dark:border-emerald-900/40 dark:bg-emerald-950/40 dark:text-emerald-100",
        tone === "warn" && "border-amber-200/80 bg-amber-50 text-amber-900 dark:border-amber-900/40 dark:bg-amber-950/35 dark:text-amber-100",
        tone === "danger" && "border-red-200/80 bg-red-50 text-red-900 dark:border-red-900/40 dark:bg-red-950/35 dark:text-red-100",
        tone === "neutral" && "border-border bg-muted/40 text-muted-foreground",
      )}
    >
      {children}
    </span>
  )
}

function paymentTone(status: string): "neutral" | "warn" | "ok" | "danger" {
  if (status === "unpaid") return "warn"
  if (status === "paid") return "ok"
  if (status === "cancelled") return "danger"
  return "neutral"
}

function fulfillmentTone(status: string): "neutral" | "warn" | "ok" | "danger" {
  if (status === "inventory_conflict") return "danger"
  if (status === "pending_shipment" || status === "unfulfilled") return "warn"
  if (status === "shipped" || status === "completed") return "ok"
  return "neutral"
}

function formatMoney(currency: string, amount: string) {
  return `${currency} ${Number(amount).toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

export function OrdersWorkspace({ pathname }: { pathname: string }) {
  const permissions = usePermissions()
  const pageMeta = findPage(pathname)
  const view = orderViewByPath[pathname] ?? "all"
  const title = pageMeta?.item.title ?? "订单"

  const [platformId, setPlatformId] = useState("all")
  const [orderNo, setOrderNo] = useState("")
  const [orderStatus, setOrderStatus] = useState("")
  const [createdFrom, setCreatedFrom] = useState("")
  const [createdTo, setCreatedTo] = useState("")
  const [platforms, setPlatforms] = useState<PlatformOption[]>([])
  const [page, setPage] = useState(1)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")
  const [data, setData] = useState<OrderList | null>(null)
  const [detailId, setDetailId] = useState<number | null>(null)
  const [detail, setDetail] = useState<OrderDetail | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [syncing, setSyncing] = useState(false)
  const [actionPanel, setActionPanel] = useState<"ship" | "refund" | null>(null)
  const [shipForm, setShipForm] = useState({ carrier: "", tracking_no: "" })
  const [refundForm, setRefundForm] = useState({ amount: "", reason: "" })
  const [submitting, setSubmitting] = useState(false)

  const canShip = permissions.includes("order.ship")
  const canRefund = permissions.includes("order.refund")

  const load = useCallback(() => {
    setLoading(true)
    const params = new URLSearchParams({ page: String(page), view })
    if (orderNo.trim()) params.set("order_no", orderNo.trim())
    if (platformId !== "all") params.set("platform_id", platformId)
    if (orderStatus) params.set("order_status", orderStatus)
    if (createdFrom) params.set("created_from", createdFrom)
    if (createdTo) params.set("created_to", createdTo)
    return api<OrderList>(`/orders?${params}`)
      .then((result) => {
        if (result.code !== 0) {
          setError(result.message)
          return
        }
        const payload = result.data as OrderList
        setData(payload)
        if (payload.filters?.platforms?.length) setPlatforms(payload.filters.platforms)
        setError("")
      })
      .catch(() => setError("无法加载订单，请检查服务连接。"))
      .finally(() => setLoading(false))
  }, [createdFrom, createdTo, orderNo, orderStatus, page, platformId, view])

  useEffect(() => {
    let cancelled = false
    const timer = window.setTimeout(() => {
      load().then(() => {
        if (cancelled) return
      })
    }, orderNo ? 300 : 0)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [load, orderNo])

  const loadDetail = useCallback((id: number) => {
    setDetailLoading(true)
    return api<OrderDetail>(`/orders/${id}`)
      .then((result) => {
        if (result.code !== 0) {
          toast.error(result.message)
          return
        }
        setDetail(result.data as OrderDetail)
      })
      .catch(() => toast.error("无法加载订单详情"))
      .finally(() => setDetailLoading(false))
  }, [])

  useEffect(() => {
    if (detailId == null) return
    const timer = window.setTimeout(() => void loadDetail(detailId), 0)
    return () => window.clearTimeout(timer)
  }, [detailId, loadDetail])

  const summary = data?.summary
  const statCards = useMemo(
    () => [
      { label: "订单总数", value: summary?.total, href: "/orders" },
      { label: "待付款", value: summary?.unpaid, href: "/orders/unpaid" },
      { label: "待发货", value: summary?.pending_shipment, href: "/orders/pending-shipment" },
      { label: "已发货", value: summary?.shipped, href: "/orders/shipped" },
      { label: "已完成", value: summary?.completed, href: "/orders/completed" },
      { label: "售后中", value: summary?.aftersales, href: "/orders/aftersales" },
    ],
    [summary],
  )

  async function handleSync() {
    setSyncing(true)
    try {
      const platforms = ["wechat_mp", "fen95"]
      let anyOk = false
      for (const platform_code of platforms) {
        const result = await api("/orders/sync", {
          method: "POST",
          body: JSON.stringify({ platform_code }),
        })
        if (result.code === 0) anyOk = true
      }
      if (!anyOk) {
        toast.message("未找到可同步的已连接店铺")
        return
      }
      toast.success("已触发订单同步")
      await load()
    } catch {
      toast.error("同步请求失败")
    } finally {
      setSyncing(false)
    }
  }

  async function handleShip(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (detailId == null) return
    setSubmitting(true)
    try {
      const result = await api(`/orders/${detailId}/ship`, { method: "POST", body: JSON.stringify(shipForm) })
      if (result.code !== 0) {
        toast.error(result.message)
        return
      }
      toast.success("已登记发货")
      setActionPanel(null)
      setShipForm({ carrier: "", tracking_no: "" })
      await loadDetail(detailId)
      await load()
    } catch {
      toast.error("发货请求失败")
    } finally {
      setSubmitting(false)
    }
  }

  async function handleRefund(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (detailId == null) return
    setSubmitting(true)
    try {
      const result = await api(`/orders/${detailId}/refund`, {
        method: "POST",
        body: JSON.stringify({ amount: refundForm.amount || undefined, reason: refundForm.reason || undefined }),
      })
      if (result.code !== 0) {
        toast.error(result.message)
        return
      }
      toast.success("已提交售后申请")
      setActionPanel(null)
      setRefundForm({ amount: "", reason: "" })
      await loadDetail(detailId)
      await load()
    } catch {
      toast.error("售后请求失败")
    } finally {
      setSubmitting(false)
    }
  }

  return (
  <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
        {statCards.map((card) => (
          <Link
            key={card.href}
            href={card.href}
            className={cn(
              "rounded-lg border bg-card p-4 shadow-xs transition-colors hover:bg-muted/30",
              pathname === card.href && "border-foreground/25 ring-1 ring-foreground/10",
            )}
          >
            <p className="text-xs text-muted-foreground">{card.label}</p>
            <p className="mt-3 text-2xl font-semibold tabular-nums">
              {loading && data == null ? "—" : (card.value ?? 0)}
            </p>
          </Link>
        ))}
      </div>

      <section className="overflow-hidden rounded-xl border bg-card shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b p-5">
          <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
          <Button type="button" variant="outline" className="gap-2" disabled={syncing} onClick={handleSync}>
            {syncing ? <Loader2 className="size-4 animate-spin" /> : <RefreshCw className="size-4" />}
            同步平台订单
          </Button>
        </div>

        <OrderSubNav pathname={pathname} />

        <div className="grid gap-3 border-b p-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
          <label className="space-y-1.5 text-xs text-muted-foreground">
            平台
            <select
              aria-label="平台"
              value={platformId}
              onChange={(event) => {
                setPlatformId(event.target.value)
                setPage(1)
              }}
              className="h-9 w-full rounded-md border bg-background px-3 text-sm text-foreground"
            >
              <option value="all">全部平台</option>
              {platforms.map((platform) => (
                <option key={platform.id} value={platform.id}>
                  {platform.name}
                </option>
              ))}
            </select>
          </label>
          <label className="space-y-1.5 text-xs text-muted-foreground sm:col-span-2 lg:col-span-1">
            订单号
            <input
              aria-label="订单号"
              value={orderNo}
              onChange={(event) => {
                setOrderNo(event.target.value)
                setPage(1)
              }}
              placeholder="内部单号或平台单号"
              className="h-9 w-full rounded-md border bg-background px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
            />
          </label>
          <label className="space-y-1.5 text-xs text-muted-foreground">
            订单状态
            <select
              aria-label="订单状态"
              value={orderStatus}
              onChange={(event) => {
                setOrderStatus(event.target.value)
                setPage(1)
              }}
              className="h-9 w-full rounded-md border bg-background px-3 text-sm text-foreground"
            >
              {orderStatusOptions.map((option) => (
                <option key={option.value || "all"} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>
          <label className="space-y-1.5 text-xs text-muted-foreground">
            开始日期
            <input
              type="date"
              aria-label="开始日期"
              value={createdFrom}
              onChange={(event) => {
                setCreatedFrom(event.target.value)
                setPage(1)
              }}
              className="h-9 w-full rounded-md border bg-background px-3 text-sm"
            />
          </label>
          <label className="space-y-1.5 text-xs text-muted-foreground">
            结束日期
            <input
              type="date"
              aria-label="结束日期"
              value={createdTo}
              onChange={(event) => {
                setCreatedTo(event.target.value)
                setPage(1)
              }}
              className="h-9 w-full rounded-md border bg-background px-3 text-sm"
            />
          </label>
          <div className="flex items-end">
            <Button
              type="button"
              variant="ghost"
              className="h-9 w-full text-sm"
              onClick={() => {
                setPlatformId("all")
                setOrderNo("")
                setOrderStatus("")
                setCreatedFrom("")
                setCreatedTo("")
                setPage(1)
              }}
            >
              重置条件
            </Button>
          </div>
        </div>

        {error ? (
          <p className="p-8 text-center text-sm text-destructive">{error}</p>
        ) : loading ? (
          <p className="flex items-center justify-center gap-2 p-12 text-sm text-muted-foreground">
            <Loader2 className="size-4 animate-spin" />
            正在加载…
          </p>
        ) : (
          <>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[980px] text-left text-sm">
                <thead className="border-b bg-muted/35 text-xs text-muted-foreground">
                  <tr>
                    <th className="px-5 py-3 font-medium">订单</th>
                    <th className="px-5 py-3 font-medium">平台 / 店铺</th>
                    <th className="px-5 py-3 font-medium">买家</th>
                    <th className="px-5 py-3 font-medium">支付</th>
                    <th className="px-5 py-3 font-medium">履约</th>
                    <th className="px-5 py-3 font-medium">售后</th>
                    <th className="px-5 py-3 text-right font-medium">金额</th>
                    <th className="px-5 py-3 font-medium">下单时间</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {data?.items.map((order) => (
                    <tr key={order.id} className="cursor-pointer hover:bg-muted/25" onClick={() => setDetailId(order.id)}>
                      <td className="px-5 py-3">
                        <span className="flex items-start gap-2">
                          <ShoppingBag className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
                          <span className="min-w-0">
                            <span className="block font-mono text-xs text-muted-foreground">{order.order_no}</span>
                            <span className="mt-1 block font-medium">{order.preview}</span>
                          </span>
                        </span>
                      </td>
                      <td className="px-5 py-3">
                        <span className="block">{order.platform}</span>
                        <span className="mt-0.5 block text-xs text-muted-foreground">{order.shop}</span>
                      </td>
                      <td className="px-5 py-3 text-muted-foreground">{order.buyer_name_masked || "—"}</td>
                      <td className="px-5 py-3">
                        <StatusPill tone={paymentTone(order.payment_status)}>{paymentLabel[order.payment_status] ?? order.payment_status}</StatusPill>
                      </td>
                      <td className="px-5 py-3">
                        <StatusPill tone={fulfillmentTone(order.fulfillment_status)}>{fulfillmentLabel[order.fulfillment_status] ?? order.fulfillment_status}</StatusPill>
                      </td>
                      <td className="px-5 py-3">
                        {order.aftersale_status === "none" ? (
                          <span className="text-muted-foreground">—</span>
                        ) : (
                          <StatusPill tone="warn">{aftersaleLabel[order.aftersale_status] ?? order.aftersale_status}</StatusPill>
                        )}
                      </td>
                      <td className="px-5 py-3 text-right font-medium tabular-nums">{formatMoney(order.currency, order.amount)}</td>
                      <td className="px-5 py-3 text-muted-foreground">{order.created_at?.slice(0, 16).replace("T", " ") || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {!data?.items.length ? (
              <div className="flex min-h-52 flex-col items-center justify-center px-6 text-center">
                <Package className="size-7 text-muted-foreground" />
                <p className="mt-3 text-sm font-medium">暂无订单</p>
                <p className="mt-1 max-w-sm text-xs leading-relaxed text-muted-foreground">
                  连接店铺后可从平台同步订单。本地尚无数据时，可在后端执行 <code className="rounded bg-muted px-1 py-0.5 font-mono">flask seed-demo-orders</code> 写入演示数据。
                </p>
              </div>
            ) : null}
            {(data?.total ?? 0) > 20 ? (
              <div className="flex items-center justify-end gap-3 border-t px-5 py-3 text-sm">
                <span className="text-muted-foreground">共 {data?.total} 单</span>
                <button
                  type="button"
                  disabled={page <= 1}
                  onClick={() => setPage(page - 1)}
                  className="rounded border px-3 py-1 disabled:opacity-40"
                >
                  上一页
                </button>
                <span>{page}</span>
                <button
                  type="button"
                  disabled={page * 20 >= (data?.total ?? 0)}
                  onClick={() => setPage(page + 1)}
                  className="rounded border px-3 py-1 disabled:opacity-40"
                >
                  下一页
                </button>
              </div>
            ) : null}
          </>
        )}
      </section>

      <Sheet open={detailId != null} onOpenChange={(open) => {
        if (!open) {
          setDetailId(null)
          setDetail(null)
          setActionPanel(null)
          setShipForm({ carrier: "", tracking_no: "" })
          setRefundForm({ amount: "", reason: "" })
        }
      }}>
        <SheetContent side="right" className="flex w-full flex-col gap-0 sm:max-w-lg">
          <SheetHeader className="border-b pb-4">
            <SheetTitle>订单详情</SheetTitle>
            <SheetDescription className="font-mono text-xs">{detail?.order_no || "—"}</SheetDescription>
          </SheetHeader>
          {detailLoading ? (
            <p className="flex flex-1 items-center justify-center gap-2 p-8 text-sm text-muted-foreground">
              <Loader2 className="size-4 animate-spin" />
              加载中…
            </p>
          ) : detail ? (
            <div className="flex flex-1 flex-col gap-5 overflow-y-auto p-4">
              <div className="space-y-2 rounded-lg border p-4 text-sm">
                <p className="text-xs font-medium text-muted-foreground uppercase">状态</p>
                <div className="flex flex-wrap gap-2">
                  <StatusPill tone={paymentTone(detail.payment_status)}>{paymentLabel[detail.payment_status]}</StatusPill>
                  <StatusPill tone={fulfillmentTone(detail.fulfillment_status)}>{fulfillmentLabel[detail.fulfillment_status]}</StatusPill>
                  {detail.aftersale_status !== "none" ? (
                    <StatusPill tone="warn">{aftersaleLabel[detail.aftersale_status]}</StatusPill>
                  ) : null}
                </div>
                <p className="pt-2 text-2xl font-semibold tabular-nums">{formatMoney(detail.currency, detail.amount)}</p>
                <p className="text-xs text-muted-foreground">
                  {detail.platform} · {detail.shop}
                  {detail.paid_at ? ` · 付款 ${detail.paid_at.slice(0, 16).replace("T", " ")}` : ""}
                </p>
              </div>

              <div className="space-y-3">
                <p className="text-xs font-medium text-muted-foreground uppercase">商品明细</p>
                {detail.items.map((line) => (
                  <div key={line.id} className="flex items-start justify-between gap-3 rounded-lg border px-3 py-3 text-sm">
                    <div className="min-w-0">
                      <p className="font-medium">{line.title || "—"}</p>
                      <p className="mt-1 text-xs text-muted-foreground">× {line.quantity}</p>
                    </div>
                    <p className="shrink-0 tabular-nums">{formatMoney(line.currency, line.unit_price)}</p>
                  </div>
                ))}
              </div>

              {detail.shipments.length ? (
                <div className="space-y-2">
                  <p className="flex items-center gap-2 text-xs font-medium text-muted-foreground uppercase">
                    <Truck className="size-3.5" />
                    物流
                  </p>
                  {detail.shipments.map((shipment) => (
                    <div key={shipment.id} className="rounded-lg border px-3 py-3 text-sm">
                      <p>{shipment.carrier || "承运商待填写"}</p>
                      <p className="mt-1 font-mono text-xs text-muted-foreground">{shipment.tracking_no || "暂无运单号"}</p>
                    </div>
                  ))}
                </div>
              ) : null}

              <div className="space-y-3">
                <p className="flex items-center gap-2 text-xs font-medium text-muted-foreground uppercase">
                  <History className="size-3.5" />
                  处理轨迹
                </p>
                {detail.events?.length ? (
                  <ol className="space-y-3 border-l pl-4">
                    {detail.events.map((event) => (
                      <li key={event.id} className="relative text-sm">
                        <span className={cn("absolute -left-[21px] top-1.5 size-2 rounded-full", event.status === "failed" ? "bg-destructive" : "bg-foreground/50")} aria-hidden />
                        <p className="font-medium">{event.action_label}</p>
                        {event.message ? <p className="mt-0.5 text-xs text-muted-foreground">{event.message}</p> : null}
                        <p className="mt-0.5 font-mono text-[11px] text-muted-foreground">
                          {event.created_at?.slice(5, 16).replace("T", " ") || "—"}
                        </p>
                      </li>
                    ))}
                  </ol>
                ) : (
                  <p className="text-xs text-muted-foreground">暂无处理记录，订单同步、发货和售后会记录在这里。</p>
                )}
              </div>

              {detail.fulfillment_status === "inventory_conflict" ? (
                <div className="flex gap-2 rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive">
                  <AlertTriangle className="mt-0.5 size-4 shrink-0" />
                  该订单未能锁定库存，请先处理库存后再发货。
                </div>
              ) : null}

              <div className="mt-auto space-y-3 border-t pt-4">
                {actionPanel === "ship" ? (
                  <form onSubmit={handleShip} className="space-y-2 rounded-lg border p-3">
                    <p className="text-xs font-medium text-muted-foreground">登记发货信息</p>
                    <input
                      aria-label="承运商"
                      value={shipForm.carrier}
                      onChange={(event) => setShipForm({ ...shipForm, carrier: event.target.value })}
                      placeholder="承运商，如 顺丰速运"
                      required
                      className="h-9 w-full rounded-md border bg-background px-3 text-sm"
                    />
                    <input
                      aria-label="运单号"
                      value={shipForm.tracking_no}
                      onChange={(event) => setShipForm({ ...shipForm, tracking_no: event.target.value })}
                      placeholder="运单号"
                      required
                      className="h-9 w-full rounded-md border bg-background px-3 font-mono text-sm"
                    />
                    <div className="flex gap-2">
                      <Button type="submit" size="sm" className="flex-1" disabled={submitting}>
                        {submitting ? <Loader2 className="size-3.5 animate-spin" /> : null}
                        确认发货
                      </Button>
                      <Button type="button" size="sm" variant="ghost" disabled={submitting} onClick={() => setActionPanel(null)}>
                        取消
                      </Button>
                    </div>
                  </form>
                ) : actionPanel === "refund" ? (
                  <form onSubmit={handleRefund} className="space-y-2 rounded-lg border p-3">
                    <p className="text-xs font-medium text-muted-foreground">登记售后申请</p>
                    <input
                      aria-label="退款金额"
                      value={refundForm.amount}
                      onChange={(event) => setRefundForm({ ...refundForm, amount: event.target.value })}
                      placeholder={`退款金额，默认 ${formatMoney(detail.currency, detail.amount)}`}
                      inputMode="decimal"
                      className="h-9 w-full rounded-md border bg-background px-3 font-mono text-sm"
                    />
                    <textarea
                      aria-label="售后原因"
                      value={refundForm.reason}
                      onChange={(event) => setRefundForm({ ...refundForm, reason: event.target.value })}
                      placeholder="售后原因（可选）"
                      rows={2}
                      className="w-full rounded-md border bg-background px-3 py-2 text-sm"
                    />
                    <div className="flex gap-2">
                      <Button type="submit" size="sm" className="flex-1" disabled={submitting}>
                        {submitting ? <Loader2 className="size-3.5 animate-spin" /> : null}
                        提交售后
                      </Button>
                      <Button type="button" size="sm" variant="ghost" disabled={submitting} onClick={() => setActionPanel(null)}>
                        取消
                      </Button>
                    </div>
                  </form>
                ) : (
                  <div className="flex gap-2">
                    {canShip ? (
                      <Button
                        type="button"
                        className="flex-1"
                        disabled={detail.fulfillment_status !== "pending_shipment" && detail.fulfillment_status !== "unfulfilled"}
                        onClick={() => setActionPanel("ship")}
                      >
                        发货
                      </Button>
                    ) : null}
                    {canRefund ? (
                      <Button
                        type="button"
                        variant="outline"
                        className="flex-1"
                        disabled={!["none", "closed", "rejected"].includes(detail.aftersale_status)}
                        onClick={() => setActionPanel("refund")}
                      >
                        处理售后
                      </Button>
                    ) : null}
                  </div>
                )}
              </div>
            </div>
          ) : null}
        </SheetContent>
      </Sheet>
  </div>
  )
}