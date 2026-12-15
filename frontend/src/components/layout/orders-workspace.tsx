"use client"

import Image from "next/image"
import { useCallback, useEffect, useMemo, useState } from "react"
import { AlertTriangle, History, Loader2, MapPin, Package, RefreshCw, RotateCcw, Search, Store, Truck } from "lucide-react"
import { toast } from "sonner"

import { OrderSubNav, orderViewByPath } from "@/components/layout/order-sub-nav"
import { usePermissions } from "@/components/layout/permissions-context"
import { Button } from "@/components/ui/button"
import { DatePicker } from "@/components/ui/date-picker"
import { FilterSelect, toolbarFieldClass } from "@/components/ui/filter-select"
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import { api } from "@/lib/api"
import { readSession } from "@/lib/session"
import { cn } from "@/lib/utils"

type OrderSummary = {
  total: number
  unpaid: number
  pending_shipment: number
  shipped: number
  completed: number
  aftersales: number
  conflicts: number
  cancelled: number
}

type OrderLine = {
  title?: string
  sku_code?: string | null
  cover?: string | null
  quantity: number
  unit_price: string
  currency: string
}

type OrderRow = {
  id: number
  order_no: string
  external_order_id: string
  platform: string
  platform_code: string
  shop: string
  account_id: number
  buyer_name_masked: string | null
  buyer_contact_masked: string | null
  buyer_remark: string | null
  shipping_address: string | null
  payment_status: string
  fulfillment_status: string
  aftersale_status: string
  amount: string
  currency: string
  paid_at: string | null
  created_at: string | null
  item_count: number
  sku_count: number
  preview: string
  lines?: OrderLine[]
}

type PlatformOption = { id: number; name: string }

type ShipAddressForm = {
  province: string
  city: string
  county: string
  street: string
  name: string
  mobile: string
}

type ShipForm = { carrier: string; tracking_no: string; address: ShipAddressForm }

const emptyShipForm = (): ShipForm => ({
  carrier: "顺丰速运",
  tracking_no: "",
  address: { province: "", city: "", county: "", street: "", name: "", mobile: "" },
})

type PlatformStat = {
  code: string
  name: string
  total: number
  amounts: { currency: string; total: string }[]
}

type OrderList = {
  items: OrderRow[]
  total: number
  page: number
  page_size: number
  amount_total: string
  summary: OrderSummary
  platform_summary?: PlatformStat[]
  filters?: { platforms: PlatformOption[] }
}

// 路由切换（tab 是不同 URL）会重新挂载工作台，列表缓存必须放在模块作用域，
// 组件内 ref 会随卸载丢失，导致每次切换 tab 都重新请求。
const orderListCache = new Map<string, OrderList>()
// 各状态计数与 tab 无关，单独缓存：切换 tab 时 tab 栏沿用上次计数，不会先闪空再出现
let orderSummaryCache: OrderSummary | null = null
// 平台卡片统计同样是全量口径，与筛选/tab 无关，独立缓存避免切页闪烁
let orderPlatformSummaryCache: PlatformStat[] | null = null

type OrderFilters = {
  keyword: string
  createdFrom: string
  createdTo: string
  platformCode: string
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
  shipments: { id: number; carrier: string | null; tracking_no: string | null; external_reference: string | null; status: string; shipped_at: string | null }[]
  refunds: { id: number; amount: string; currency: string; status: string; reason: string | null }[]
  events: OrderEvent[]
}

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

function formatCny(amount: string) {
  const value = Number(amount)
  if (!Number.isFinite(value)) return "—"
  return `¥${value.toLocaleString("zh-CN", { maximumFractionDigits: 0 })}`
}

function formatOrderTime(value: string | null) {
  if (!value) return "—"
  const normalized = value.replace("T", " ").slice(0, 16)
  return normalized.replace(/-/g, ".").replace(" ", " ")
}

function orderDisplayStatus(order: OrderRow): { label: string; tone: "neutral" | "warn" | "ok" | "danger" } {
  if (order.payment_status === "cancelled" || order.fulfillment_status === "cancelled") {
    return { label: "已取消", tone: "danger" }
  }
  if (order.aftersale_status !== "none") {
    return { label: aftersaleLabel[order.aftersale_status] ?? "售后中", tone: "warn" }
  }
  if (order.payment_status === "unpaid") return { label: "待付款", tone: "neutral" }
  if (order.fulfillment_status === "pending_shipment" || order.fulfillment_status === "unfulfilled") {
    return { label: "待发货", tone: "warn" }
  }
  if (order.fulfillment_status === "shipped") return { label: "待收货", tone: "warn" }
  if (order.fulfillment_status === "completed") return { label: "已完成", tone: "ok" }
  if (order.fulfillment_status === "inventory_conflict") return { label: "库存冲突", tone: "danger" }
  return { label: paymentLabel[order.payment_status] ?? order.payment_status, tone: "neutral" }
}

function paymentInfoText(order: OrderRow) {
  if (order.payment_status === "unpaid") return "未支付"
  if (order.payment_status === "paid") return "已支付"
  if (order.payment_status === "cancelled") return "已取消"
  if (order.payment_status === "refunded") return "已退款"
  if (order.payment_status === "partially_refunded") return "部分退款"
  return paymentLabel[order.payment_status] ?? order.payment_status
}

function LineCover({ src, title }: { src: string | null | undefined; title: string }) {
  const [url, setUrl] = useState("")
  useEffect(() => {
    if (!src) {
      queueMicrotask(() => setUrl(""))
      return
    }
    if (src.startsWith("https://") || src.startsWith("http://")) {
      queueMicrotask(() => setUrl(src))
      return
    }
    if (!src.startsWith("/")) {
      queueMicrotask(() => setUrl(""))
      return
    }
    // 本地商品图走鉴权接口，带 token 拉取后转 blob URL
    const controller = new AbortController()
    let objectUrl = ""
    const token = readSession()?.access_token
    fetch(src, { headers: token ? { Authorization: `Bearer ${token}` } : {}, signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw new Error("Image unavailable")
        return response.blob()
      })
      .then((blob) => {
        if (!controller.signal.aborted) {
          objectUrl = URL.createObjectURL(blob)
          setUrl(objectUrl)
        }
      })
      .catch(() => setUrl(""))
    return () => {
      controller.abort()
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [src])
  if (url) {
    return <Image src={url} alt={title} width={72} height={72} unoptimized className="size-full object-cover" />
  }
  return <Package className="size-7 text-muted-foreground" />
}

function emptyFilters(): OrderFilters {
  return { keyword: "", createdFrom: "", createdTo: "", platformCode: "" }
}

function datePresetRange(preset: "today" | "7d" | "30d" | "month"): Pick<OrderFilters, "createdFrom" | "createdTo"> {
  const end = new Date()
  const start = new Date(end)
  if (preset === "today") {
    // same day
  } else if (preset === "7d") {
    start.setDate(end.getDate() - 6)
  } else if (preset === "30d") {
    start.setDate(end.getDate() - 29)
  } else {
    start.setDate(1)
  }
  const toIso = (date: Date) => `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`
  return { createdFrom: toIso(start), createdTo: toIso(end) }
}

export function OrdersWorkspace({ pathname }: { pathname: string }) {
  const permissions = usePermissions()
  const view = orderViewByPath[pathname] ?? "all"

  const [filters, setFilters] = useState<OrderFilters>(emptyFilters)
  const [applied, setApplied] = useState<OrderFilters>(emptyFilters)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(20)
  // 初始渲染优先使用同范围缓存，切回已访问的 tab 时不再先闪一次加载态
  const initialCacheKey = JSON.stringify({ view, page: 1, pageSize: 20, q: "", from: "", to: "", platform: "" })
  const [loading, setLoading] = useState(() => !orderListCache.has(initialCacheKey))
  const [error, setError] = useState("")
  const [data, setData] = useState<OrderList | null>(() => orderListCache.get(initialCacheKey) ?? null)
  const [detailId, setDetailId] = useState<number | null>(null)
  const [detail, setDetail] = useState<OrderDetail | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [syncing, setSyncing] = useState(false)
  const [actionPanel, setActionPanel] = useState<"ship" | "refund" | null>(null)
  const [shipForm, setShipForm] = useState<ShipForm>(emptyShipForm)
  const [refundForm, setRefundForm] = useState({ amount: "", reason: "" })
  const [submitting, setSubmitting] = useState(false)

  const canShip = permissions.includes("order.ship")
  const canRefund = permissions.includes("order.refund")
  const canShipPlatform = useCallback(
    (order: Pick<OrderRow, "platform_code" | "payment_status" | "fulfillment_status">) =>
      canShip &&
      (order.platform_code === "fen95" || order.platform_code === "ebay") &&
      order.payment_status === "paid" &&
      (order.fulfillment_status === "pending_shipment" || order.fulfillment_status === "unfulfilled"),
    [canShip],
  )

  const cacheKey = useMemo(
    () =>
      JSON.stringify({
        view,
        page,
        pageSize,
        q: applied.keyword.trim(),
        from: applied.createdFrom,
        to: applied.createdTo,
        platform: applied.platformCode,
      }),
    [applied, page, pageSize, view],
  )

  const load = useCallback(
    ({ force = false }: { force?: boolean } = {}) => {
      if (!force) {
        const cached = orderListCache.get(cacheKey)
        if (cached) {
          setData(cached)
          setError("")
          setLoading(false)
          return Promise.resolve()
        }
      }
      setLoading(true)
      const params = new URLSearchParams({ page: String(page), view, page_size: String(pageSize) })
      if (applied.keyword.trim()) params.set("q", applied.keyword.trim())
      if (applied.createdFrom) params.set("created_from", applied.createdFrom)
      if (applied.createdTo) params.set("created_to", applied.createdTo)
      if (applied.platformCode) params.set("platform_code", applied.platformCode)
      return api<OrderList>(`/orders?${params}`)
        .then((result) => {
          if (result.code !== 0) {
            setError(result.message)
            return
          }
          const next = result.data as OrderList
          orderListCache.set(cacheKey, next)
          orderSummaryCache = next.summary
          if (next.platform_summary) orderPlatformSummaryCache = next.platform_summary
          setData(next)
          setError("")
        })
        .catch(() => setError("无法加载订单，请检查服务连接。"))
        .finally(() => setLoading(false))
    },
    [applied, cacheKey, page, pageSize, view],
  )

  const reloadAfterMutation = useCallback(() => {
    // 订单状态变化会影响所有范围与 tab 计数，清空缓存后强制刷新当前范围
    orderListCache.clear()
    orderSummaryCache = null
    orderPlatformSummaryCache = null
    return load({ force: true })
  }, [load])

  useEffect(() => {
    const timer = window.setTimeout(() => void load(), 0)
    return () => window.clearTimeout(timer)
  }, [load])

  useEffect(() => {
    if (!data) return
    const pages = Math.max(1, Math.ceil(data.total / (data.page_size || pageSize)))
    if (page > pages) queueMicrotask(() => setPage(pages))
  }, [data, page, pageSize])

  function applyFilters() {
    if (filters.createdFrom && filters.createdTo && filters.createdFrom > filters.createdTo) {
      toast.error("开始日期不能晚于结束日期")
      return
    }
    setApplied({ ...filters })
    setPage(1)
  }

  function resetFilters() {
    const next = emptyFilters()
    setFilters(next)
    setApplied(next)
    setPage(1)
  }

  // 顶部平台卡片：点选平台直接应用筛选，再次点击取消
  function togglePlatform(code: string) {
    const next = { ...filters, platformCode: filters.platformCode === code ? "" : code }
    setFilters(next)
    setApplied(next)
    setPage(1)
  }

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

  const summary = data?.summary ?? orderSummaryCache
  const platformStats = data?.platform_summary ?? orderPlatformSummaryCache ?? []
  const listTotalPages = useMemo(() => {
    const total = data?.total ?? 0
    const size = data?.page_size ?? pageSize
    return total > 0 ? Math.max(1, Math.ceil(total / size)) : 1
  }, [data, pageSize])

  async function handleSync() {
    setSyncing(true)
    try {
      const platforms = ["wechat_mp", "fen95", "ebay"]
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
      await reloadAfterMutation()
    } catch {
      toast.error("同步请求失败")
    } finally {
      setSyncing(false)
    }
  }

  async function handleShip(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (detailId == null) return
    const hasAddress = Object.values(shipForm.address).some((value) => value.trim())
    const payload = {
      carrier: detail?.platform_code === "fen95" ? "顺丰速运" : shipForm.carrier.trim(),
      tracking_no: shipForm.tracking_no.trim(),
      ...(hasAddress ? { address: shipForm.address } : {}),
    }
    setSubmitting(true)
    try {
      const result = await api(`/orders/${detailId}/ship`, { method: "POST", body: JSON.stringify(payload) })
      if (result.code !== 0) {
        toast.error(result.message)
        return
      }
      toast.success(detail?.platform_code === "fen95" ? "已发货到 95 分平台" : "已发货到 eBay")
      setActionPanel(null)
      setShipForm(emptyShipForm())
      await loadDetail(detailId)
      await reloadAfterMutation()
    } catch {
      toast.error("发货请求失败")
    } finally {
      setSubmitting(false)
    }
  }

  async function handleLock() {
    if (detailId == null) return
    setSubmitting(true)
    try {
      const result = await api<{ locked: boolean; fulfillment_status: string }>(`/orders/${detailId}/lock`, { method: "POST" })
      if (result.code !== 0) {
        toast.error(result.message)
        return
      }
      if (result.data?.locked) toast.success("已锁定库存")
      else toast.error(result.message || "可售库存仍不足")
      await loadDetail(detailId)
      await reloadAfterMutation()
    } catch {
      toast.error("锁定库存失败")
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
      await reloadAfterMutation()
    } catch {
      toast.error("售后请求失败")
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="min-w-0 space-y-4">
      <section className="min-w-0 overflow-hidden rounded-xl border bg-card shadow-xs">
        <div className={cn("flex flex-wrap items-center gap-3 border-b px-5 py-4", platformStats.length ? "justify-between" : "justify-end")}>
          {platformStats.length > 0 && (
            <div className="flex flex-wrap gap-3">
              {platformStats.map((item) => (
                <button
                  key={item.code}
                  type="button"
                  onClick={() => togglePlatform(item.code)}
                  className={cn(
                    "min-w-36 rounded-lg border bg-background px-4 py-2.5 text-left transition-colors hover:border-foreground/30",
                    filters.platformCode === item.code && "border-primary bg-primary/5",
                  )}
                >
                  <span className="flex items-center justify-between gap-6 text-xs text-muted-foreground">
                    <span>{item.name}</span>
                    <span className="tabular-nums">{item.total} 笔</span>
                  </span>
                  <span className="mt-1 block text-sm font-semibold tabular-nums">
                    {item.amounts.length ? item.amounts.map((row) => formatMoney(row.currency, row.total)).join(" · ") : "—"}
                  </span>
                </button>
              ))}
            </div>
          )}
          <Button type="button" variant="outline" className="gap-2" disabled={syncing} onClick={handleSync}>
            {syncing ? <Loader2 className="size-4 animate-spin" /> : <RefreshCw className="size-4" />}
            同步平台订单
          </Button>
        </div>

        <OrderSubNav pathname={pathname} summary={summary} />

        <div className="space-y-3 border-b bg-muted/15 px-5 py-4">
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-[minmax(0,1.2fr)_minmax(0,1.6fr)_minmax(10rem,0.65fr)_auto] xl:items-start">
            <label className="space-y-1.5 text-sm">
              <span className="text-muted-foreground">关键词</span>
              <input
                aria-label="关键词"
                value={filters.keyword}
                onChange={(event) => setFilters((current) => ({ ...current, keyword: event.target.value }))}
                onKeyDown={(event) => {
                  if (event.key === "Enter") applyFilters()
                }}
                placeholder="订单号 / 买家 / 手机 / SKU"
                className={cn(toolbarFieldClass, "w-full px-3")}
              />
            </label>
            <div className="space-y-1.5 text-sm md:col-span-2 xl:col-span-1">
              <span className="text-muted-foreground">下单时间</span>
              <div className="grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-center gap-2">
                <DatePicker ariaLabel="下单开始日期" value={filters.createdFrom} onValueChange={(value) => setFilters((current) => ({ ...current, createdFrom: value }))} placeholder="开始日期" />
                <span className="text-muted-foreground">至</span>
                <DatePicker ariaLabel="下单结束日期" value={filters.createdTo} onValueChange={(value) => setFilters((current) => ({ ...current, createdTo: value }))} placeholder="结束日期" />
              </div>
            </div>
            <div className="space-y-1.5 text-sm">
              <span className="text-muted-foreground">平台</span>
              <FilterSelect
                label="平台"
                value={filters.platformCode}
                onValueChange={(value) => setFilters((current) => ({ ...current, platformCode: value }))}
                className="w-full"
                options={[
                  { value: "", label: "全部平台" },
                  { value: "fen95", label: "95分" },
                  { value: "ebay", label: "eBay" },
                  { value: "wechat_mp", label: "微信" },
                ]}
              />
            </div>
            <div className="flex gap-2 xl:pt-[1.625rem]">
              <Button type="button" className="gap-1.5" onClick={applyFilters}>
                <Search className="size-4" />
                搜索
              </Button>
              <Button type="button" variant="outline" className="gap-1.5" onClick={resetFilters}>
                <RotateCcw className="size-4" />
                重置
              </Button>
            </div>
          </div>
          <div className="flex flex-wrap gap-2 text-xs">
            {([
              ["today", "今日"],
              ["7d", "近7天"],
              ["30d", "近30天"],
              ["month", "本月"],
            ] as const).map(([preset, label]) => (
              <button
                key={preset}
                type="button"
                onClick={() => {
                  const next = { ...filters, ...datePresetRange(preset) }
                  setFilters(next)
                  setApplied(next)
                  setPage(1)
                }}
                className="rounded-md border bg-background px-2.5 py-1 text-muted-foreground transition-colors hover:border-foreground/20 hover:text-foreground"
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 border-b px-5 py-3 text-sm">
          <p className="text-muted-foreground">
            当前筛选 <span className="font-medium text-foreground tabular-nums">{data?.total ?? 0}</span> 笔，合计{" "}
            <span className="font-semibold text-foreground tabular-nums">{formatCny(data?.amount_total ?? "0")}</span>
          </p>
        </div>

        {error ? (
          <p className="p-8 text-center text-sm text-destructive">{error}</p>
        ) : loading && !data ? (
          <p className="flex items-center justify-center gap-2 p-12 text-sm text-muted-foreground">
            <Loader2 className="size-4 animate-spin" />
            正在加载…
          </p>
        ) : (
          <>
            <div className="space-y-4 p-5">
              {data?.items.map((order) => {
                const status = orderDisplayStatus(order)
                const lines = order.lines?.length ? order.lines : [{ title: order.preview, quantity: order.item_count || 1, unit_price: order.amount, currency: order.currency }]
                const buyerLine = [order.buyer_name_masked, order.buyer_contact_masked].filter(Boolean).join(" / ")
                return (
                  <article key={order.id} className="overflow-hidden rounded-lg border bg-background">
                    <div className="flex flex-wrap items-center justify-between gap-3 border-b bg-muted/30 px-4 py-2.5 text-sm">
                      <div className="flex min-w-0 flex-wrap items-center gap-x-4 gap-y-1 text-muted-foreground">
                        <span className="font-mono text-xs text-foreground">{order.order_no}</span>
                        <span className="inline-flex items-center gap-1 rounded-full border bg-background px-2 py-0.5 text-xs font-medium text-foreground">
                          <Store className="size-3 text-muted-foreground" />
                          {[order.platform, order.shop].filter(Boolean).join(" · ")}
                        </span>
                        <span>{formatOrderTime(order.created_at)}</span>
                        <span>
                          {order.item_count} 件商品 · {order.sku_count} 个 SKU
                        </span>
                      </div>
                      <div className="flex items-center gap-3">
                        <span className="text-base font-semibold tabular-nums text-foreground">{formatCny(order.amount)}</span>
                        <StatusPill tone={status.tone}>{status.label}</StatusPill>
                      </div>
                    </div>
                    <div className="grid gap-4 p-4 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,0.9fr)_minmax(0,0.7fr)]">
                      <div className="space-y-3">
                        {lines.map((line, index) => (
                          <div key={`${order.id}-${index}`} className="flex gap-3">
                            <span className="flex size-[4.5rem] shrink-0 items-center justify-center overflow-hidden rounded-md border bg-white">
                              <LineCover src={line.cover} title={line.title || order.preview} />
                            </span>
                            <div className="min-w-0 flex-1">
                              <p className="line-clamp-2 text-sm font-medium leading-5">{line.title || "—"}</p>
                              {line.sku_code ? <p className="mt-1 font-mono text-xs text-muted-foreground">@{line.sku_code}</p> : null}
                              <p className="mt-1 text-xs text-muted-foreground">× {line.quantity}</p>
                            </div>
                            <p className="shrink-0 text-sm font-medium tabular-nums">{formatCny(line.unit_price)}</p>
                          </div>
                        ))}
                      </div>
                      <dl className="space-y-2 text-sm">
                        <div className="grid grid-cols-[3rem_minmax(0,1fr)] gap-2">
                          <dt className="text-muted-foreground">买家</dt>
                          <dd className="min-w-0">{buyerLine || "—"}</dd>
                        </div>
                        <div className="grid grid-cols-[3rem_minmax(0,1fr)] gap-2">
                          <dt className="text-muted-foreground">收货</dt>
                          <dd className={cn("min-w-0 break-words leading-5", !order.shipping_address && "text-muted-foreground")}>
                            {order.shipping_address || "暂无收货地址"}
                          </dd>
                        </div>
                        <div className="grid grid-cols-[3rem_minmax(0,1fr)] gap-2">
                          <dt className="text-muted-foreground">支付</dt>
                          <dd className={cn(order.payment_status === "unpaid" && "text-amber-600 dark:text-amber-400")}>{paymentInfoText(order)}</dd>
                        </div>
                        {order.buyer_remark ? (
                          <div className="grid grid-cols-[3rem_minmax(0,1fr)] gap-2">
                            <dt className="text-muted-foreground">备注</dt>
                            <dd className="min-w-0 text-muted-foreground">{order.buyer_remark}</dd>
                          </div>
                        ) : null}
                      </dl>
                      <div className="flex flex-col items-stretch gap-2 border-t pt-3 text-sm lg:border-t-0 lg:border-l lg:pt-0 lg:pl-4">
                        <p className="text-right text-muted-foreground">
                          实付（{order.item_count} 件） <span className="text-base font-semibold text-foreground tabular-nums">{formatCny(order.amount)}</span>
                        </p>
                        <button type="button" className="text-right text-primary hover:underline" onClick={() => setDetailId(order.id)}>
                          查看详情
                        </button>
                        {canShipPlatform(order) ? (
                          <Button
                            type="button"
                            className="mt-1"
                            onClick={() => {
                              setShipForm({ ...emptyShipForm(), carrier: order.platform_code === "ebay" ? "" : "顺丰速运" })
                              setDetailId(order.id)
                              setActionPanel("ship")
                            }}
                          >
                            发货
                          </Button>
                        ) : null}
                      </div>
                    </div>
                  </article>
                )
              })}
            </div>
            {!data?.items.length ? (
              <div className="flex min-h-52 flex-col items-center justify-center px-6 pb-8 text-center">
                <Package className="size-7 text-muted-foreground" />
                <p className="mt-3 text-sm font-medium">暂无订单</p>
                <p className="mt-1 max-w-sm text-xs leading-relaxed text-muted-foreground">
                  连接店铺后可从平台同步订单。本地尚无数据时，可在后端执行 <code className="rounded bg-muted px-1 py-0.5 font-mono">flask seed-demo-orders</code> 写入演示数据。
                </p>
              </div>
            ) : null}
            {(data?.total ?? 0) > 0 ? (
              <div className="flex flex-wrap items-center justify-between gap-3 border-t px-5 py-3 text-sm">
                <span className="text-muted-foreground">共 {data?.total} 条</span>
                <div className="flex flex-wrap items-center gap-3">
                  <button type="button" disabled={page <= 1 || loading} onClick={() => setPage(page - 1)} className="rounded border px-3 py-1 disabled:opacity-40">
                    上一页
                  </button>
                  <span className="tabular-nums">
                    {page} / {listTotalPages}
                  </span>
                  <button type="button" disabled={page >= listTotalPages || loading} onClick={() => setPage(page + 1)} className="rounded border px-3 py-1 disabled:opacity-40">
                    下一页
                  </button>
                  <FilterSelect
                    label="每页条数"
                    value={String(pageSize)}
                    highlight={false}
                    onValueChange={(value) => {
                      setPageSize(Number(value))
                      setPage(1)
                    }}
                    className="h-8 min-w-24 px-2.5"
                    options={[10, 20, 50].map((size) => ({ value: String(size), label: `${size} 条/页` }))}
                  />
                </div>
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
          setShipForm(emptyShipForm())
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

              <div className="space-y-2">
                <p className="flex items-center gap-2 text-xs font-medium text-muted-foreground uppercase">
                  <MapPin className="size-3.5" />
                  收货信息
                </p>
                <div className="space-y-1.5 rounded-lg border px-3 py-3 text-sm">
                  <div className="grid grid-cols-[4rem_minmax(0,1fr)] gap-2">
                    <span className="text-muted-foreground">收货人</span>
                    <span className="min-w-0 break-words">
                      {[detail.buyer_name_masked, detail.buyer_contact_masked].filter(Boolean).join(" / ") || "—"}
                    </span>
                  </div>
                  <div className="grid grid-cols-[4rem_minmax(0,1fr)] gap-2">
                    <span className="text-muted-foreground">收货地址</span>
                    <span className={cn("min-w-0 whitespace-pre-line break-words leading-5", !detail.shipping_address && "text-muted-foreground")}>
                      {detail.shipping_address || "平台暂未返回收货地址"}
                    </span>
                  </div>
                </div>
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
                      {shipment.external_reference ? <p className="mt-1 font-mono text-xs text-muted-foreground">平台履约 ID：{shipment.external_reference}</p> : null}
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
                <div className="space-y-3 rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive">
                  <div className="flex gap-2">
                    <AlertTriangle className="mt-0.5 size-4 shrink-0" />
                    该订单未能锁定库存。入库或盘点后重新锁定，再发货。
                  </div>
                  {canShip ? (
                    <Button type="button" size="sm" variant="outline" disabled={submitting} onClick={() => void handleLock()}>
                      重新锁定
                    </Button>
                  ) : null}
                </div>
              ) : null}

              <div className="mt-auto space-y-3 border-t pt-4">
                {actionPanel === "ship" ? (
                  <form onSubmit={handleShip} className="space-y-2 rounded-lg border p-3">
                    <p className="text-xs font-medium text-muted-foreground">{detail.platform_code === "ebay" ? "eBay 发货到平台" : "95分发货到平台"}</p>
                    {detail.platform_code === "fen95" ? <p className="text-[11px] leading-4 text-muted-foreground">仅支持顺丰速运；买家付款 30 分钟后再发货，退回默认使用 95分 App 默认地址。</p> : <p className="text-[11px] leading-4 text-muted-foreground">当前订单的全部商品将作为一个包裹提交到 eBay，请填写 eBay 承运商代码及运单号。</p>}
                    <input
                      aria-label="承运商"
                      value={detail.platform_code === "fen95" ? "顺丰速运" : shipForm.carrier}
                      onChange={detail.platform_code === "ebay" ? (event) => setShipForm({ ...shipForm, carrier: event.target.value }) : undefined}
                      readOnly={detail.platform_code === "fen95"}
                      required
                      placeholder={detail.platform_code === "ebay" ? "承运商代码，如 USPS" : undefined}
                      className="h-9 w-full rounded-md border bg-background px-3 text-sm"
                    />
                    <input
                      aria-label="运单号"
                      value={shipForm.tracking_no}
                      onChange={(event) => setShipForm({ ...shipForm, tracking_no: event.target.value })}
                      placeholder={detail.platform_code === "ebay" ? "运单号" : "顺丰运单号，如 SF1234567890"}
                      required
                      className="h-9 w-full rounded-md border bg-background px-3 font-mono text-sm"
                    />
                    {detail.platform_code === "fen95" ? <details className="rounded-md border bg-muted/20 px-2.5 py-2 text-xs">
                      <summary className="cursor-pointer select-none text-muted-foreground">
                        退回地址（可选，不填用 95分默认地址）
                      </summary>
                      <div className="mt-2 grid grid-cols-2 gap-2">
                        {(
                          [
                            ["province", "省", "如 浙江省"],
                            ["city", "市", "如 杭州市"],
                            ["county", "区/县", "如 西湖区"],
                            ["name", "收件人", "姓名"],
                            ["mobile", "手机号", "联系电话"],
                          ] as const
                        ).map(([key, label, placeholder]) => (
                          <input
                            key={key}
                            aria-label={label}
                            value={shipForm.address[key]}
                            onChange={(event) =>
                              setShipForm({ ...shipForm, address: { ...shipForm.address, [key]: event.target.value } })
                            }
                            placeholder={`${label}：${placeholder}`}
                            className="h-8 min-w-0 rounded-md border bg-background px-2 text-xs"
                          />
                        ))}
                        <input
                          aria-label="详细地址"
                          value={shipForm.address.street}
                          onChange={(event) =>
                            setShipForm({ ...shipForm, address: { ...shipForm.address, street: event.target.value } })
                          }
                          placeholder="详细地址（街道、门牌号）"
                          className="col-span-2 h-8 rounded-md border bg-background px-2 text-xs"
                        />
                      </div>
                    </details> : null}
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
                    {canShipPlatform(detail) ? (
                      <Button
                        type="button"
                        className="flex-1"
                        disabled={detail.fulfillment_status !== "pending_shipment" && detail.fulfillment_status !== "unfulfilled"}
                        onClick={() => {
                          setShipForm({ ...emptyShipForm(), carrier: detail.platform_code === "ebay" ? "" : "顺丰速运" })
                          setActionPanel("ship")
                        }}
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
