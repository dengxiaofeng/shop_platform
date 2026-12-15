"use client"

import Link from "next/link"
import Image from "next/image"
import { useSearchParams } from "next/navigation"
import { useEffect, useState } from "react"
import { useRouter } from "next/navigation"
import { ChevronDown, Package, Search, X } from "lucide-react"
import { toast } from "sonner"
import { CatalogSubNav } from "@/components/layout/catalog-sub-nav"
import { useConfirm } from "@/components/layout/confirm-provider"
import { usePermissions } from "@/components/layout/permissions-context"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { FilterSelect, toolbarFieldClass } from "@/components/ui/filter-select"
import { cn } from "@/lib/utils"
import { productListPages } from "@/config/navigation"
import { api } from "@/lib/api"
import { listingSyncHint } from "@/lib/listing-sync"
import { publishingBatchHref } from "@/lib/publishing-nav"
import { readSession } from "@/lib/session"

type ProductOrigin = "owned" | "share" | "plums" | "zgyp" | "huimai" | "eco"
type ChannelListingStatus = "none" | "active" | "sold" | "pending" | "failed" | "inactive"
type ChannelListing = {
  code: string
  name: string
  status: ChannelListingStatus
  listing_ids?: number[]
  can_unpublish?: boolean
  needs_sync?: boolean
  sync_fields?: string[]
}
type ProductRow = {
  id: number
  has_image: boolean
  product_no: string
  title: string
  brand: string | null
  category: string | null
  series: string | null
  color: string | null
  material: string | null
  specification: string | null
  condition: string | null
  lifecycle_status: string
  review_status?: string
  origin: ProductOrigin
  platform_status: string | null
  sku_code: string | null
  source_sku: string | null
  cost_price: string | null
  sale_price: string | null
  currency: string | null
  on_hand?: number
  reserved?: number
  available?: number
  created_at: string | null
  can_shelf_up: boolean
  can_shelf_down: boolean
  channel_listings?: ChannelListing[]
  sku_id?: number | null
}
type ShelfAction = "up" | "down"
type ShelfResult = {
  id: number
  platform_status: string | null
  lifecycle_status: string
  can_shelf_up: boolean
  can_shelf_down: boolean
  channel_listings?: ChannelListing[]
  unpublish?: { platform?: string; ok: boolean; error?: string }[]
}
type ProductData = { items: ProductRow[]; total: number; page: number; page_size: number; summary: { total: number; available: number; sold: number; archived: number; unknown: number; listed: number } }
const statusLabel: Record<string, string> = { available: "可售", sold: "已售", archived: "已归档" }
function productStatusText(item: ProductRow) {
  if (item.platform_status === "offline") return "已下架"
  if (item.platform_status === "selling") return "已挂售"
  if (item.review_status === "pending_review") return "待审核"
  if (item.review_status === "draft") return "草稿"
  if (item.platform_status === "unknown") return "待确认"
  return statusLabel[item.lifecycle_status] ?? item.lifecycle_status
}

function rowMatchesListView(item: ProductRow, listStatus: string) {
  if (listStatus === "archived") return item.lifecycle_status === "archived" || item.platform_status === "offline"
  if (listStatus === "selling") return item.platform_status === "selling"
  if (listStatus === "offline") return item.platform_status === "offline"
  if (listStatus === "draft") return item.review_status === "draft"
  if (listStatus === "pending_review") return item.review_status === "pending_review"
  return item.lifecycle_status !== "archived" && item.platform_status !== "offline"
}
const sourceLabel: Record<ProductOrigin, string> = { owned: "自有采购", share: "只二", plums: "红布林", zgyp: "中古优品", huimai: "会麦", eco: "ECO" }
const productPrice = (item: ProductRow) => {
  const amount = item.origin === "owned" ? item.cost_price : item.sale_price
  return amount == null || (item.origin !== "owned" && Number(amount) === 0) ? "—" : `${item.currency || "CNY"} ${Number(amount).toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

function textCell(value: string | null | undefined) {
  const text = value?.trim()
  if (!text) return <span className="text-muted-foreground">—</span>
  return <span className="whitespace-nowrap">{text}</span>
}

function skuText(item: ProductRow) {
  return item.source_sku?.trim() || item.sku_code?.trim() || ""
}

const CHANNEL_SHORT_LABELS: Record<string, string> = {
  wechat_mp: "小程序",
  fen95: "95分",
  ebay: "eBay",
}

// 挂售可选平台；红布林暂不开放挂售
const PUBLISH_PLATFORM_OPTIONS = [
  { code: "wechat_mp", label: "微信小程序" },
  { code: "fen95", label: "95分" },
  { code: "ebay", label: "eBay" },
] as const

const channelStatusClass: Record<ChannelListingStatus, string> = {
  none: "border-dashed border-border/70 bg-transparent text-muted-foreground",
  active: "border-emerald-200/80 bg-emerald-50 text-emerald-800 dark:border-emerald-900/50 dark:bg-emerald-950/40 dark:text-emerald-200",
  sold: "border-sky-200/80 bg-sky-50 text-sky-800 dark:border-sky-900/50 dark:bg-sky-950/40 dark:text-sky-200",
  pending: "border-amber-200/80 bg-amber-50 text-amber-900 dark:border-amber-900/50 dark:bg-amber-950/40 dark:text-amber-100",
  failed: "border-destructive/30 bg-destructive/10 text-destructive",
  inactive: "border-muted bg-muted/40 text-muted-foreground",
}

const channelStatusTitle: Record<ChannelListingStatus, string> = {
  none: "未挂售",
  active: "挂售中",
  sold: "已售出",
  pending: "处理中",
  failed: "挂售失败",
  inactive: "已下架",
}

function publishMenuStatusHint(status: ChannelListingStatus | undefined) {
  if (!status || status === "none") return null
  const short = channelStatusTitle[status]
  return (
    <span className={cn("text-xs", status === "active" ? "text-emerald-600 dark:text-emerald-400" : "text-muted-foreground")}>
      {short}
    </span>
  )
}

function productHasUnpublishOptions(item: ProductRow) {
  return (
    item.can_shelf_down ||
    Boolean(
      item.channel_listings?.some(
        (row) => row.can_unpublish && PUBLISH_PLATFORM_OPTIONS.some((platform) => platform.code === row.code),
      ),
    )
  )
}

/** 仍挂在渠道上（在售/挂售中）的平台名：删除前必须先下架 */
function productListedChannels(item: ProductRow) {
  return (item.channel_listings ?? [])
    .filter((row) => row.status === "active" || row.status === "pending")
    .map((row) => row.name || CHANNEL_SHORT_LABELS[row.code] || row.code)
}

function ProductUnpublishMenu({
  item,
  acting,
  onUnpublish,
}: {
  item: ProductRow
  acting: boolean
  onUnpublish: (item: ProductRow, platforms: string[] | null) => void
}) {
  const byCode = new Map(item.channel_listings?.map((row) => [row.code, row]) ?? [])
  const channelOptions = PUBLISH_PLATFORM_OPTIONS.filter((platform) => byCode.get(platform.code)?.can_unpublish)
  const onlyLocal = item.can_shelf_down && channelOptions.length === 0

  if (onlyLocal) {
    return (
      <Button
        type="button"
        size="sm"
        variant="outline"
        disabled={acting}
        onClick={() => onUnpublish(item, null)}
      >
        下架
      </Button>
    )
  }

  if (!channelOptions.length && !item.can_shelf_down) {
    return null
  }

  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        render={
          <Button type="button" variant="outline" size="sm" className="gap-1 pr-2" disabled={acting} />
        }
      >
        下架
        <ChevronDown className="size-3.5 opacity-60" />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-52">
        <DropdownMenuLabel>选择下架平台</DropdownMenuLabel>
        <DropdownMenuSeparator />
        {channelOptions.map((platform) => {
          const status = byCode.get(platform.code)?.status
          return (
            <DropdownMenuItem
              key={platform.code}
              closeOnClick
              onClick={() => onUnpublish(item, [platform.code])}
            >
              <span className="flex w-full items-center justify-between gap-3">
                <span>{platform.label}</span>
                {publishMenuStatusHint(status)}
              </span>
            </DropdownMenuItem>
          )
        })}
        {item.can_shelf_down ? (
          <>
            <DropdownMenuSeparator />
            <DropdownMenuItem closeOnClick onClick={() => onUnpublish(item, null)}>
              全部平台下架
            </DropdownMenuItem>
          </>
        ) : null}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

function ProductPublishMenu({ productId, listings }: { productId: number; listings?: ChannelListing[] }) {
  const router = useRouter()
  // 红布林已屏蔽挂售，历史渠道状态不参与展示
  const visibleListings = listings?.filter((row) =>
    PUBLISH_PLATFORM_OPTIONS.some((platform) => platform.code === row.code),
  )
  const byCode = new Map(visibleListings?.map((row) => [row.code, row.status]) ?? [])
  // 存在待同步的渠道（与渠道徽标条件一致）时，按钮文案改为「重新挂售」
  const hasPendingSync =
    visibleListings?.some((row) => row.needs_sync && row.status !== "inactive") ?? false

  return (
    <DropdownMenu>
      <DropdownMenuTrigger render={<Button type="button" variant="outline" size="sm" className="gap-1 pr-2" />}>
        {hasPendingSync ? "重新挂售" : "挂售"}
        <ChevronDown className="size-3.5 opacity-60" />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-52">
        <DropdownMenuLabel>选择挂售平台</DropdownMenuLabel>
        <DropdownMenuSeparator />
        {PUBLISH_PLATFORM_OPTIONS.map((platform) => {
          const status = byCode.get(platform.code) as ChannelListingStatus | undefined
          return (
            <DropdownMenuItem
              key={platform.code}
              closeOnClick
              onClick={() => router.push(publishingBatchHref([productId], platform.code))}
            >
              <span className="flex w-full items-center justify-between gap-3">
                <span>{platform.label}</span>
                {publishMenuStatusHint(status)}
              </span>
            </DropdownMenuItem>
          )
        })}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

function ProductChannelListings({ listings }: { listings?: ChannelListing[] }) {
  // 红布林已屏蔽挂售，渠道标签不再展示
  const visibleListings = listings?.filter((row) =>
    PUBLISH_PLATFORM_OPTIONS.some((platform) => platform.code === row.code),
  )
  const rows = visibleListings?.length
    ? visibleListings
    : (Object.keys(CHANNEL_SHORT_LABELS) as string[]).map((code) => ({
        code,
        name: CHANNEL_SHORT_LABELS[code] ?? code,
        status: "none" as const,
        needs_sync: false,
        sync_fields: [] as string[],
      }))
  return (
    <div className="flex max-w-44 flex-wrap gap-1.5">
      {rows.map((channel) => {
        const status = (channel.status ?? "none") as ChannelListingStatus
        const short = CHANNEL_SHORT_LABELS[channel.code] ?? channel.name
        // 已下架的渠道无需提示待同步：再次挂售会使用最新资料
        const needsSync = Boolean(channel.needs_sync) && status !== "inactive"
        return (
          <span
            key={channel.code}
            title={`${channel.name}：${channelStatusTitle[status]}${needsSync ? `；${listingSyncHint(channel.sync_fields, channel.code)}` : ""}`}
            className={cn(
              "inline-flex items-center rounded-md border px-1.5 py-0.5 text-[11px] font-medium leading-none",
              channelStatusClass[status],
              needsSync && "ring-1 ring-amber-400/70",
            )}
          >
            {short}
            {needsSync ? <span className="ml-1 text-amber-700 dark:text-amber-300">待同步</span> : null}
          </span>
        )
      })}
    </div>
  )
}

export function ProductThumbnail({
  id,
  hasImage,
  imageUrl,
  className,
}: {
  id: number
  hasImage: boolean
  imageUrl?: string | null
  className?: string
}) {
  const [url, setUrl] = useState("")
  useEffect(() => {
    const apiPathIndex = imageUrl?.indexOf("/api/v1/") ?? -1
    const requestPath = apiPathIndex >= 0
      ? imageUrl!.slice(apiPathIndex)
      : imageUrl?.startsWith("/")
        ? imageUrl
        : `/api/v1/products/${id}/image`
    if (imageUrl?.startsWith("https://") && apiPathIndex < 0) {
      setUrl(imageUrl)
      return
    }
    if (!hasImage && !imageUrl) {
      setUrl("")
      return
    }
    const controller = new AbortController()
    let objectUrl = ""
    const token = readSession()?.access_token
    fetch(requestPath, { headers: token ? { Authorization: `Bearer ${token}` } : {}, signal: controller.signal })
      .then((response) => { if (!response.ok) throw new Error("Image unavailable"); return response.blob() })
      .then((blob) => { if (!controller.signal.aborted) { objectUrl = URL.createObjectURL(blob); setUrl(objectUrl) } })
      .catch(() => setUrl(""))
    return () => { controller.abort(); if (objectUrl) URL.revokeObjectURL(objectUrl) }
  }, [id, hasImage, imageUrl])
  const fallbackViaApi = () => {
    const token = readSession()?.access_token
    fetch(`/api/v1/products/${id}/image`, { headers: token ? { Authorization: `Bearer ${token}` } : {} })
      .then((response) => { if (!response.ok) throw new Error("Image unavailable"); return response.blob() })
      .then((blob) => setUrl(URL.createObjectURL(blob)))
      .catch(() => setUrl(""))
  }

  return (
    <span className={cn("flex size-20 shrink-0 items-center justify-center overflow-hidden rounded-lg border bg-white", className)}>
      {url ? (
        <Image
          src={url}
          alt=""
          width={80}
          height={80}
          unoptimized
          className="size-full object-contain"
          onError={imageUrl?.startsWith("https://") ? fallbackViaApi : undefined}
        />
      ) : (
        <Package className="size-6 text-muted-foreground" />
      )}
    </span>
  )
}

export function ProductWorkspace({ pathname }: { pathname: string }) {
  const permissions = usePermissions()
  const confirm = useConfirm()
  const router = useRouter()
  const searchParams = useSearchParams()
  const brandFilterId = searchParams.get("brand_id")
  const categoryFilterId = searchParams.get("category_id")
  const [query, setQuery] = useState("")
  const [status, setStatus] = useState("all")
  const [origin, setOrigin] = useState("all")
  const [page, setPage] = useState(1)
  const [products, setProducts] = useState<ProductData | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")
  const [actingProductId, setActingProductId] = useState<number | null>(null)
  const [filterLabel, setFilterLabel] = useState("")
  const listPage = productListPages[pathname]
  const isCatalog = Boolean(listPage)
  const listStatus = listPage?.listStatus ?? "all"
  const canEdit = permissions.includes("product.update")
  const canGoPublish = permissions.includes("menu.publishing") || permissions.includes("publishing.publish")
  const canShelfDown = permissions.includes("publishing.unpublish")
  const canArchive = permissions.includes("product.archive")
  const showActions = isCatalog && (canEdit || canGoPublish || canShelfDown || canArchive)
  const title = listPage?.title ?? "全部商品"

  useEffect(() => {
    if (!isCatalog) return
    let cancelled = false
    const timer = window.setTimeout(() => {
      const params = new URLSearchParams({
        page: String(page),
        status: listStatus === "all" ? status : listStatus,
        origin,
        q: query,
      })
      if (brandFilterId) params.set("brand_id", brandFilterId)
      if (categoryFilterId) params.set("category_id", categoryFilterId)
      api<ProductData>(`/products?${params}`)
        .then((result) => {
          if (cancelled) return
          if (result.code !== 0) {
            setError(result.message)
            return
          }
          setProducts(result.data as ProductData)
          setError("")
        })
        .catch(() => {
          if (!cancelled) setError("无法加载商品数据，请检查服务连接。")
        })
        .finally(() => {
          if (!cancelled) setLoading(false)
        })
    }, query ? 300 : 0)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [isCatalog, listStatus, page, query, status, origin, brandFilterId, categoryFilterId])

  useEffect(() => {
    let cancelled = false
    async function resolveFilterLabel() {
      if (brandFilterId) {
        const result = await api<{ items: { id: number; name: string }[] }>(`/brands?id=${brandFilterId}&limit=1`)
        if (cancelled) return
        const name = result.data?.items.find((item) => String(item.id) === brandFilterId)?.name
        setFilterLabel(name ? `品牌：${name}` : "")
        return
      }
      if (categoryFilterId) {
        const result = await api<{ items: { id: number; name: string }[] }>(`/categories?id=${categoryFilterId}&limit=1`)
        if (cancelled) return
        const name = result.data?.items.find((item) => String(item.id) === categoryFilterId)?.name
        setFilterLabel(name ? `类目：${name}` : "")
        return
      }
      setFilterLabel("")
    }
    resolveFilterLabel()
    return () => {
      cancelled = true
    }
  }, [brandFilterId, categoryFilterId])

  async function handleShelfAction(item: ProductRow, action: ShelfAction) {
    if (action === "down") {
      await handleUnpublish(item, null)
      return
    }
    setActingProductId(item.id)
    try {
      const result = await api<ShelfResult>(`/products/${item.id}/shelf-up`, { method: "POST" })
      if (result.code !== 0 || !result.data) {
        toast.error(result.message || "挂售失败")
        return
      }
      applyShelfResult(item.id, result.data)
      toast.success("商品已挂售")
    } catch {
      toast.error("操作失败，请检查网络连接")
    } finally {
      setActingProductId(null)
    }
  }

  function applyShelfResult(productId: number, data: ShelfResult) {
    setProducts((current) => {
      if (!current) return current
      const nextItems = current.items
        .map((row) =>
          row.id === productId
            ? {
                ...row,
                platform_status: data.platform_status ?? row.platform_status,
                lifecycle_status: data.lifecycle_status ?? row.lifecycle_status,
                can_shelf_up: data.can_shelf_up ?? false,
                can_shelf_down: data.can_shelf_down ?? false,
                channel_listings: data.channel_listings ?? row.channel_listings,
              }
            : row,
        )
        .filter((row) => rowMatchesListView(row, listStatus))
      return { ...current, items: nextItems }
    })
  }

  async function handleUnpublish(item: ProductRow, platforms: string[] | null) {
    setActingProductId(item.id)
    try {
      const result = await api<ShelfResult>(`/products/${item.id}/shelf-down`, {
        method: "POST",
        body: JSON.stringify(platforms ? { platforms } : {}),
      })
      if (result.code !== 0 || !result.data) {
        toast.error(result.message || "下架失败")
        return
      }
      const failed = result.data.unpublish?.filter((row) => !row.ok) ?? []
      if (failed.length) {
        toast.error(failed.map((row) => row.error || "下架失败").join("；"))
      }
      const succeeded = result.data.unpublish?.filter((row) => row.ok).length ?? 0
      applyShelfResult(item.id, result.data)
      if (!failed.length) {
        toast.success(
          platforms
            ? `已在 ${platforms.map((code) => PUBLISH_PLATFORM_OPTIONS.find((row) => row.code === code)?.label || code).join("、")} 下架`
            : succeeded > 0
              ? "各平台已下架"
              : "商品已下架",
        )
      }
    } catch {
      toast.error("操作失败，请检查网络连接")
    } finally {
      setActingProductId(null)
    }
  }

  async function handleArchiveProduct(item: ProductRow) {
    // 已上架（在售/挂售中）的商品不能直接删除，需先下架
    const listedChannels = productListedChannels(item)
    if (listedChannels.length) {
      toast.error(`商品已在 ${listedChannels.join("、")} 上架，请先下架后再删除`)
      return
    }
    const confirmed = await confirm({
      title: "删除商品",
      description: `确定删除商品「${item.title}」？删除后商品进入已归档；若来自采购管理，关联采购单将同步取消。`,
      confirmText: "删除",
      destructive: true,
    })
    if (!confirmed) return
    setActingProductId(item.id)
    try {
      const result = await api<{ id: number; procurement_orders?: number }>(`/products/${item.id}`, { method: "DELETE" })
      if (result.code !== 0) {
        toast.error(result.message || "删除失败")
        return
      }
      toast.success(result.message || "商品已删除")
      setProducts((current) =>
        current
          ? { ...current, items: current.items.filter((row) => row.id !== item.id), total: Math.max(0, current.total - 1) }
          : current,
      )
    } catch {
      toast.error("删除失败，请检查网络连接")
    } finally {
      setActingProductId(null)
    }
  }

  const summary = products?.summary
  const metrics = [
    { label: "商品总数", value: summary?.total },
    { label: "可售商品", value: summary?.available },
    { label: "上架总数", value: summary?.listed },
    { label: "已售商品", value: summary?.sold },
    { label: "状态待确认", value: summary?.unknown },
  ]

  return <div className="min-w-0 space-y-4">
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">{metrics.map((metric) => <div key={metric.label} className="rounded-lg border bg-card p-4"><p className="text-xs text-muted-foreground">{metric.label}</p><p className="mt-3 text-2xl font-semibold tabular-nums">{metric.value ?? "—"}</p></div>)}</div>
    <section className="min-w-0 w-full max-w-full overflow-hidden rounded-xl border bg-card shadow-xs">
      {isCatalog ? <CatalogSubNav pathname={pathname} /> : null}
      <div className="flex flex-wrap items-center gap-2 border-b p-4">
        <div className="relative min-w-48 flex-1 sm:max-w-xs">
          <Search className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
          <input aria-label={`搜索${title}`} value={query} onChange={(event) => { setQuery(event.target.value); setPage(1); setLoading(true) }} placeholder="搜索商品名称、编号或 SKU..." className={cn(toolbarFieldClass, "w-full pr-3 pl-9")} />
        </div>
        {filterLabel ? (
          <Link href="/products" className="inline-flex h-9 items-center gap-1 rounded-lg border border-input bg-muted/30 px-3 text-sm text-foreground hover:bg-muted/50">
            {filterLabel}
            <X className="size-3.5 text-muted-foreground" aria-hidden />
            <span className="sr-only">清除筛选</span>
          </Link>
        ) : null}
        {isCatalog ? (
          <FilterSelect
            label="商品来源"
            value={origin}
            onValueChange={(value) => { setOrigin(value); setPage(1); setLoading(true) }}
            options={[
              { value: "all", label: "全部来源" },
              { value: "owned", label: "自有采购" },
              { value: "share", label: "只二" },
              { value: "plums", label: "红布林" },
              { value: "zgyp", label: "中古优品" },
              { value: "huimai", label: "会麦" },
              { value: "eco", label: "ECO" },
            ]}
          />
        ) : null}
        {listStatus === "all" ? (
          <FilterSelect
            label="商品状态"
            value={status}
            onValueChange={(value) => { setStatus(value); setPage(1); setLoading(true) }}
            options={[
              { value: "all", label: "全部状态", dot: "neutral" },
              { value: "available", label: "可售", dot: "success" },
              { value: "sold", label: "已售", dot: "muted" },
            ]}
          />
        ) : null}
      </div>
      {error ? <p className="p-8 text-center text-sm text-destructive">{error}</p> : loading ? <p className="p-12 text-center text-sm text-muted-foreground">正在加载...</p> : isCatalog ? <>
        <div className="w-full min-w-0 max-w-full overflow-x-auto overscroll-x-contain [scrollbar-width:none] hover:[scrollbar-width:thin] [&::-webkit-scrollbar]:h-0 hover:[&::-webkit-scrollbar]:h-2 [&::-webkit-scrollbar-thumb]:rounded-full [&::-webkit-scrollbar-thumb]:bg-border">
          <table className="w-max min-w-full whitespace-nowrap text-left text-sm">
            <thead className="border-b bg-muted/35 text-xs text-muted-foreground">
              <tr>
                <th className="px-5 py-3 font-medium">商品</th>
                <th className="px-5 py-3 font-medium">SKU</th>
                <th className="px-5 py-3 font-medium">商品类目</th>
                <th className="px-5 py-3 font-medium">品牌</th>
                <th className="px-5 py-3 font-medium">颜色</th>
                <th className="px-5 py-3 font-medium">材质</th>
                <th className="px-5 py-3 font-medium">成色</th>
                <th className="px-5 py-3 font-medium">规格</th>
                <th className="px-5 py-3 font-medium">来源</th>
                <th className="px-5 py-3 font-medium">渠道挂售</th>
                <th className="px-5 py-3 font-medium">状态</th>
                <th className="px-5 py-3 font-medium">库存</th>
                <th className="px-5 py-3 font-medium">价格</th>
                <th className="px-5 py-3 font-medium">录入时间</th>
                {showActions ? <th className="sticky right-0 bg-muted/35 px-5 py-3 font-medium">操作</th> : null}
              </tr>
            </thead>
            <tbody className="divide-y">
              {products?.items.map((item) => (
                <tr key={item.id}>
                  <td className="px-5 py-3">
                    <Link href={`/products/${item.id}`} aria-label={`查看${item.title}详情`} className="flex items-center gap-4 rounded-sm hover:text-primary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring">
                      <ProductThumbnail id={item.id} hasImage={item.has_image} />
                      <span className="min-w-0">
                        <span className="block font-medium whitespace-nowrap">{item.title}</span>
                        <span className="mt-1 block text-xs text-muted-foreground">{item.product_no}</span>
                      </span>
                    </Link>
                  </td>
                  <td className="px-5 py-3 font-mono text-xs">{textCell(skuText(item))}</td>
                  <td className="px-5 py-3">{textCell(item.category)}</td>
                  <td className="px-5 py-3">{textCell(item.brand)}</td>
                  <td className="px-5 py-3">{textCell(item.color)}</td>
                  <td className="px-5 py-3">{textCell(item.material)}</td>
                  <td className="px-5 py-3">{textCell(item.condition)}</td>
                  <td className="px-5 py-3">{textCell(item.specification)}</td>
                  <td className="px-5 py-3"><span className="whitespace-nowrap rounded-md border bg-muted/30 px-2 py-1 text-xs">{sourceLabel[item.origin] ?? "其他"}</span></td>
                  <td className="px-5 py-3">
                    <ProductChannelListings listings={item.channel_listings} />
                  </td>
                  <td className="px-5 py-3"><span className="rounded-full border px-2 py-1 text-xs">{productStatusText(item)}</span></td>
                  <td className="px-5 py-3">
                    <span className="tabular-nums">{item.available ?? 0}</span>
                    {(item.reserved ?? 0) > 0 ? <span className="mt-1 block text-xs text-muted-foreground">锁定 {item.reserved}</span> : null}
                  </td>
                  <td className="px-5 py-3 tabular-nums">{productPrice(item)}</td>
                  <td className="px-5 py-3 text-muted-foreground">{item.created_at?.slice(0, 10) || "—"}</td>
                  {showActions ? (
                    <td className="sticky right-0 bg-card px-5 py-3">
                      <div className="flex flex-nowrap gap-2">
                        {canGoPublish && item.lifecycle_status !== "sold" ? (
                          <ProductPublishMenu productId={item.id} listings={item.channel_listings} />
                        ) : null}
                        {canShelfDown && productHasUnpublishOptions(item) ? (
                          <ProductUnpublishMenu
                            item={item}
                            acting={actingProductId === item.id}
                            onUnpublish={handleUnpublish}
                          />
                        ) : null}
                        {canEdit ? <Button size="sm" variant="ghost" render={<Link href={`/products/${item.id}`} />}>编辑</Button> : null}
                        {canArchive && item.lifecycle_status !== "sold" && item.lifecycle_status !== "archived" ? (
                          <Button
                            type="button"
                            size="sm"
                            variant="ghost"
                            className="text-destructive hover:text-destructive"
                            disabled={actingProductId === item.id}
                            title={
                              productListedChannels(item).length
                                ? `已在 ${productListedChannels(item).join("、")} 上架，请先下架后再删除`
                                : "删除商品"
                            }
                            onClick={() => void handleArchiveProduct(item)}
                          >
                            删除
                          </Button>
                        ) : null}
                      </div>
                    </td>
                  ) : null}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {!products?.items.length && <div className="flex min-h-48 flex-col items-center justify-center text-center"><Package className="size-6 text-muted-foreground" /><p className="mt-3 text-sm">暂无匹配商品</p></div>}
        {(products?.total ?? 0) > 20 && <div className="flex items-center justify-end gap-3 border-t px-5 py-3 text-sm"><span className="text-muted-foreground">共 {products?.total} 件</span><button disabled={page <= 1} onClick={() => { setPage(page - 1); setLoading(true) }} className="rounded border px-3 py-1 disabled:opacity-40">上一页</button><span>{page}</span><button disabled={page * 20 >= (products?.total ?? 0)} onClick={() => { setPage(page + 1); setLoading(true) }} className="rounded border px-3 py-1 disabled:opacity-40">下一页</button></div>}
      </> : null}
    </section>
  </div>
}
