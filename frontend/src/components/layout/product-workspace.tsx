"use client"

import Link from "next/link"
import Image from "next/image"
import { useSearchParams } from "next/navigation"
import { useEffect, useState } from "react"
import { Package, Search, X } from "lucide-react"
import { toast } from "sonner"
import { CatalogSubNav } from "@/components/layout/catalog-sub-nav"
import { usePermissions } from "@/components/layout/permissions-context"
import { Button, buttonVariants } from "@/components/ui/button"
import { cn } from "@/lib/utils"
import { productListPages } from "@/config/navigation"
import { api } from "@/lib/api"
import { readSession } from "@/lib/session"

type ProductOrigin = "owned" | "share" | "plums" | "zgyp" | "huimai" | "eco"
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
  created_at: string | null
  can_shelf_up: boolean
  can_shelf_down: boolean
}
type ShelfAction = "up" | "down"
type ShelfResult = { id: number; platform_status: string | null; lifecycle_status: string; can_shelf_up: boolean; can_shelf_down: boolean }
type ProductData = { items: ProductRow[]; total: number; page: number; page_size: number; summary: { total: number; available: number; sold: number; archived: number; unknown: number } }
const statusLabel: Record<string, string> = { available: "可售", sold: "已售", archived: "已归档" }
function productStatusText(item: ProductRow) {
  if (item.platform_status === "offline") return "已下架"
  if (item.platform_status === "selling") return "已上架"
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

export function ProductThumbnail({ id, hasImage, className }: { id: number; hasImage: boolean; className?: string }) {
  const [url, setUrl] = useState("")
  useEffect(() => {
    if (!hasImage) return
    const controller = new AbortController()
    let objectUrl = ""
    const token = readSession()?.access_token
    fetch(`/api/v1/products/${id}/image`, { headers: token ? { Authorization: `Bearer ${token}` } : {}, signal: controller.signal })
      .then((response) => { if (!response.ok) throw new Error("Image unavailable"); return response.blob() })
      .then((blob) => { if (!controller.signal.aborted) { objectUrl = URL.createObjectURL(blob); setUrl(objectUrl) } })
      .catch(() => {})
    return () => { controller.abort(); if (objectUrl) URL.revokeObjectURL(objectUrl) }
  }, [id, hasImage])
  return <span className={cn("flex size-20 shrink-0 items-center justify-center overflow-hidden rounded-lg border bg-white", className)}>{url ? <Image src={url} alt="" width={80} height={80} unoptimized className="size-full object-contain" /> : <Package className="size-6 text-muted-foreground" />}</span>
}

export function ProductWorkspace({ pathname }: { pathname: string }) {
  const permissions = usePermissions()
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
  const showActions = isCatalog && (canEdit || canGoPublish || canShelfDown)
  const title = listPage?.title ?? "全部商品"
  const subtitle = listPage?.description ?? "查看已同步的商品资料与状态。"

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
        setFilterLabel(name ? `分类：${name}` : "")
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
    const path = action === "up" ? `/products/${item.id}/shelf-up` : `/products/${item.id}/shelf-down`
    setActingProductId(item.id)
    try {
      const result = await api<ShelfResult>(path, { method: "POST" })
      if (result.code !== 0 || !result.data) {
        toast.error(result.message || (action === "up" ? "上架失败" : "下架失败"))
        return
      }
      setProducts((current) => {
        if (!current) return current
        const nextItems = current.items
          .map((row) =>
            row.id === item.id
              ? {
                  ...row,
                  platform_status: result.data?.platform_status ?? row.platform_status,
                  lifecycle_status: result.data?.lifecycle_status ?? row.lifecycle_status,
                  can_shelf_up: result.data?.can_shelf_up ?? false,
                  can_shelf_down: result.data?.can_shelf_down ?? false,
                }
              : row,
          )
          .filter((row) => rowMatchesListView(row, listStatus))
        return { ...current, items: nextItems }
      })
      toast.success(action === "up" ? "商品已上架" : "商品已下架")
    } catch {
      toast.error("操作失败，请检查网络连接")
    } finally {
      setActingProductId(null)
    }
  }

  const summary = products?.summary
  const metrics = [
    { label: "商品总数", value: summary?.total },
    { label: "可售商品", value: summary?.available },
    { label: "已售商品", value: summary?.sold },
    { label: "状态待确认", value: summary?.unknown },
  ]

  return <div className="min-w-0 space-y-4">
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">{metrics.map((metric) => <div key={metric.label} className="rounded-lg border bg-card p-4"><p className="text-xs text-muted-foreground">{metric.label}</p><p className="mt-3 text-2xl font-semibold tabular-nums">{metric.value ?? "—"}</p></div>)}</div>
    <section className="min-w-0 w-full max-w-full overflow-hidden rounded-xl border bg-card shadow-xs">
      <div className="border-b p-5"><h1 className="text-xl font-semibold tracking-tight">{title}</h1><p className="mt-1 text-sm text-muted-foreground">{subtitle}</p></div>
      {isCatalog ? <CatalogSubNav pathname={pathname} /> : null}
      <div className="flex flex-wrap items-center gap-2 border-b p-4">
        <div className="relative min-w-48 flex-1 sm:max-w-xs">
          <Search className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
          <input aria-label={`搜索${title}`} value={query} onChange={(event) => { setQuery(event.target.value); setPage(1); setLoading(true) }} placeholder="搜索商品名称、编号或 SKU..." className="h-9 w-full rounded-md border bg-background pr-3 pl-9 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring" />
        </div>
        {filterLabel ? (
          <Link href="/products" className="inline-flex h-9 items-center gap-1 rounded-md border bg-muted/30 px-3 text-sm text-foreground hover:bg-muted/50">
            {filterLabel}
            <X className="size-3.5 text-muted-foreground" aria-hidden />
            <span className="sr-only">清除筛选</span>
          </Link>
        ) : null}
        {isCatalog && <select aria-label="商品来源" value={origin} onChange={(event) => { setOrigin(event.target.value); setPage(1); setLoading(true) }} className="h-9 rounded-md border bg-background px-3 text-sm"><option value="all">全部来源</option><option value="owned">自有采购</option><option value="share">只二</option><option value="plums">红布林</option><option value="zgyp">中古优品</option><option value="huimai">会麦</option><option value="eco">ECO</option></select>}
        {listStatus === "all" ? <select aria-label="商品状态" value={status} onChange={(event) => { setStatus(event.target.value); setPage(1); setLoading(true) }} className="h-9 rounded-md border bg-background px-3 text-sm"><option value="all">全部状态</option><option value="available">可售</option><option value="sold">已售</option></select> : null}
      </div>
      {error ? <p className="p-8 text-center text-sm text-destructive">{error}</p> : loading ? <p className="p-12 text-center text-sm text-muted-foreground">正在加载...</p> : isCatalog ? <>
        <div className="w-full min-w-0 max-w-full overflow-x-auto overscroll-x-contain [scrollbar-width:none] hover:[scrollbar-width:thin] [&::-webkit-scrollbar]:h-0 hover:[&::-webkit-scrollbar]:h-2 [&::-webkit-scrollbar-thumb]:rounded-full [&::-webkit-scrollbar-thumb]:bg-border">
          <table className="w-max min-w-full whitespace-nowrap text-left text-sm">
            <thead className="border-b bg-muted/35 text-xs text-muted-foreground">
              <tr>
                <th className="px-5 py-3 font-medium">商品</th>
                <th className="px-5 py-3 font-medium">SKU</th>
                <th className="px-5 py-3 font-medium">商品分类</th>
                <th className="px-5 py-3 font-medium">品牌</th>
                <th className="px-5 py-3 font-medium">颜色</th>
                <th className="px-5 py-3 font-medium">材质</th>
                <th className="px-5 py-3 font-medium">成色</th>
                <th className="px-5 py-3 font-medium">系列</th>
                <th className="px-5 py-3 font-medium">规格</th>
                <th className="px-5 py-3 font-medium">来源</th>
                <th className="px-5 py-3 font-medium">状态</th>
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
                  <td className="px-5 py-3">{textCell(item.series)}</td>
                  <td className="px-5 py-3">{textCell(item.specification)}</td>
                  <td className="px-5 py-3"><span className="whitespace-nowrap rounded-md border bg-muted/30 px-2 py-1 text-xs">{sourceLabel[item.origin] ?? "其他"}</span></td>
                  <td className="px-5 py-3"><span className="rounded-full border px-2 py-1 text-xs">{productStatusText(item)}</span></td>
                  <td className="px-5 py-3 tabular-nums">{productPrice(item)}</td>
                  <td className="px-5 py-3 text-muted-foreground">{item.created_at?.slice(0, 10) || "—"}</td>
                  {showActions ? (
                    <td className="sticky right-0 bg-card px-5 py-3">
                      <div className="flex flex-nowrap gap-2">
                        {canGoPublish && item.lifecycle_status !== "sold" ? <Link href={`/publishing?product_id=${item.id}`} className={cn(buttonVariants({ variant: "outline", size: "sm" }))}>上架</Link> : null}
                        {canShelfDown ? <Button type="button" size="sm" variant="outline" disabled={!item.can_shelf_down || actingProductId === item.id} onClick={() => handleShelfAction(item, "down")}>下架</Button> : null}
                        {canEdit ? <Button size="sm" variant="ghost" render={<Link href={`/products/${item.id}`} />}>编辑</Button> : null}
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
