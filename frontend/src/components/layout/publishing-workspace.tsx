"use client"

import Link from "next/link"
import { useSearchParams } from "next/navigation"
import { useEffect, useMemo, useState } from "react"
import { AlertCircle, Check, ChevronRight, CircleHelp, ExternalLink, Search, Store } from "lucide-react"
import { api } from "@/lib/api"
import { ProductThumbnail } from "@/components/layout/product-workspace"

type Account = { id: number; name: string; status: string; health: string; currency: string; market: string | null }
type Platform = { id: number; code: string; name: string; enabled: boolean; mode: string; automation_enabled: boolean; accounts: Account[] }
type Overview = { platforms: Platform[]; summary: { available_owned: number; image_ready_owned: number; connected_accounts: number; draft_listings: number; active_listings: number } }
type Product = { id: number; sku_id: number | null; title: string; product_no: string; brand: string | null; has_image: boolean; cost_price: string | null; sale_price: string | null; lifecycle_status: string }
type Products = { items: Product[]; total: number }
type Listing = { id: number; product_id: number; product_title: string; product_no: string; platform: string; shop: string; desired_status: string; remote_status: string; price: string; currency: string; external_listing_id: string | null; updated_at: string | null }
type Listings = { items: Listing[]; total: number }
type ProductDetail = {
  id: number
  title: string
  product_no: string
  brand: string | null
  lifecycle_status: string
  images?: { id: number }[]
  skus?: { id: number; sale_price: string; cost_price: string }[]
  attributes?: { fen95_publish?: Record<string, unknown> }
}

const statusLabels: Record<string, string> = { draft: "草稿", publishing: "发布中", active: "已上架", sold: "已售", inactive: "已下架", failed: "失败", unknown: "待核对" }

function Step({ number, title, hint, children }: { number: number; title: string; hint: string; children: React.ReactNode }) {
  return <section className="overflow-hidden rounded-xl border bg-card"><div className="flex items-center gap-3 border-b px-5 py-4"><span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-foreground text-xs font-semibold text-background">{number}</span><div><h2 className="text-sm font-semibold">{title}</h2><p className="mt-0.5 text-xs text-muted-foreground">{hint}</p></div></div><div className="p-5">{children}</div></section>
}

export function PublishingWorkspace({ pathname }: { pathname: string }) {
  const searchParams = useSearchParams()
  const presetProductId = Number(searchParams.get("product_id") || "") || null
  const isRecords = pathname === "/publishing/records"
  const [overview, setOverview] = useState<Overview | null>(null)
  const [products, setProducts] = useState<Products | null>(null)
  const [pinnedProduct, setPinnedProduct] = useState<Product | null>(null)
  const [listings, setListings] = useState<Listings | null>(null)
  const [query, setQuery] = useState("")
  const [selectedProducts, setSelectedProducts] = useState<number[]>([])
  const [selectedAccounts, setSelectedAccounts] = useState<number[]>([])
  const [prices, setPrices] = useState<Record<string, string>>({})
  const [loading, setLoading] = useState(true)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState("")

  useEffect(() => {
    let cancelled = false
    const requests = isRecords
      ? [api<Listings>("/platform-products")]
      : [api<Overview>("/publishing/overview"), api<Products>(`/products?status=available&origin=owned&q=${encodeURIComponent(query)}`)]
    Promise.all(requests).then((results) => {
      if (cancelled) return
      const failure = results.find((result) => result.code !== 0)
      if (failure) { setError(failure.message); return }
      if (isRecords) setListings(results[0].data as Listings)
      else { setOverview(results[0].data as Overview); setProducts(results[1].data as Products) }
      setError("")
    }).catch(() => { if (!cancelled) setError("无法加载刊登数据，请检查服务连接。") })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [isRecords, query])

  useEffect(() => {
    if (isRecords || !presetProductId) return
    let cancelled = false
    api<ProductDetail>(`/products/${presetProductId}`)
      .then((result) => {
        if (cancelled || result.code !== 0 || !result.data) return
        const detail = result.data
        const sku = detail.skus?.[0]
        const row: Product = {
          id: detail.id,
          sku_id: sku?.id ?? null,
          title: detail.title,
          product_no: detail.product_no,
          brand: detail.brand,
          has_image: Boolean(detail.images?.length),
          cost_price: sku?.cost_price ?? null,
          sale_price: sku?.sale_price ?? null,
          lifecycle_status: detail.lifecycle_status,
        }
        setPinnedProduct(row)
        setSelectedProducts([presetProductId])
      })
      .catch(() => {})
    return () => {
      cancelled = true
    }
  }, [isRecords, presetProductId])

  const productItems = useMemo(() => {
    const items = products?.items ?? []
    if (!pinnedProduct) return items
    if (items.some((product) => product.id === pinnedProduct.id)) return items
    return [pinnedProduct, ...items]
  }, [pinnedProduct, products?.items])

  const accountMap = useMemo(() => new Map((overview?.platforms || []).flatMap((platform) => platform.accounts.map((account) => [account.id, { account, platform }] as const))), [overview])
  const chosen = productItems.filter((product) => selectedProducts.includes(product.id))
  const missingImages = chosen.filter((product) => !product.has_image).length
  const missingPrices = chosen.flatMap((product) => selectedAccounts.filter((accountId) => Number(prices[`${product.id}:${accountId}`] || 0) <= 0)).length
  const blockers = [
    selectedProducts.length === 0 ? "选择至少一件商品" : null,
    selectedAccounts.length === 0 ? "连接并选择至少一个店铺" : null,
    missingImages ? `${missingImages} 件商品缺少主图` : null,
    missingPrices ? `${missingPrices} 个商品与店铺组合尚未设置售价` : null,
    chosen.some((product) => !product.sku_id) ? "部分商品缺少 SKU，无法上架" : null,
  ].filter(Boolean)

  const remoteReadyAccounts = useMemo(
    () =>
      selectedAccounts.filter((accountId) => {
        const target = accountMap.get(accountId)
        return target?.platform.code === "fen95" || target?.platform.code === "wechat_mp"
      }),
    [accountMap, selectedAccounts],
  )
  const canSubmitRemote = remoteReadyAccounts.length > 0 && blockers.length === 0

  async function submitPublishing() {
    if (!canSubmitRemote) return
    setSubmitting(true)
    setError("")
    const items = chosen.flatMap((product) =>
      remoteReadyAccounts.map((accountId) => ({
        account_id: accountId,
        sku_id: product.sku_id,
        price: prices[`${product.id}:${accountId}`],
      })),
    )
    try {
      const result = await api<{ results?: { ok: boolean; error?: string }[] }>("/publishing/tasks", {
        method: "POST",
        body: JSON.stringify({ items }),
      })
      if (result.code !== 0) {
        setError(result.message || "上架失败")
        return
      }
      const failed = (result.data?.results || []).filter((row) => !row.ok)
      if (failed.length) {
        setError(`部分上架失败：${failed[0]?.error || "请检查 95 分类目/图片配置"}`)
        return
      }
      setSelectedProducts([])
      setSelectedAccounts([])
      setPrices({})
    } catch {
      setError("无法提交上架任务")
    } finally {
      setSubmitting(false)
    }
  }

  return <div className="space-y-5">
    <div className="flex flex-wrap items-end justify-between gap-3"><div><p className="text-xs font-medium text-muted-foreground">渠道与刊登</p><h1 className="mt-1 text-2xl font-semibold tracking-tight">{isRecords ? "发布记录" : "多平台上架"}</h1><p className="mt-2 text-sm text-muted-foreground">{isRecords ? "按店铺查看刊登状态和远端结果。" : "从自有商品选择货品，为不同店铺分别配置售价和刊登内容。"}</p></div><Link href={isRecords ? "/publishing" : "/publishing/records"} className="inline-flex items-center gap-1.5 rounded-md border px-3 py-2 text-sm hover:bg-muted">{isRecords ? "返回上架工作台" : "查看发布记录"}<ChevronRight className="size-4" /></Link></div>
    {error && <div className="rounded-lg border border-destructive/30 bg-destructive/5 p-4 text-sm text-destructive">{error}</div>}
    {loading ? <p className="rounded-xl border bg-card p-10 text-center text-sm text-muted-foreground">正在加载...</p> : isRecords ? <section className="overflow-hidden rounded-xl border bg-card"><div className="border-b px-5 py-4"><h2 className="text-sm font-semibold">全部刊登</h2><p className="mt-1 text-xs text-muted-foreground">期望状态和平台实际状态分别显示，便于核对。</p></div>{listings?.items.length ? <div className="overflow-x-auto"><table className="w-full min-w-[780px] text-left text-sm"><thead className="border-b bg-muted/30 text-xs text-muted-foreground"><tr>{["商品", "平台 / 店铺", "期望状态", "平台状态", "价格", "平台刊登 ID"].map((name) => <th key={name} className="px-5 py-3 font-medium">{name}</th>)}</tr></thead><tbody className="divide-y">{listings.items.map((item) => <tr key={item.id}><td className="px-5 py-3"><Link href={`/products/${item.product_id}`} className="font-medium hover:underline">{item.product_title}</Link><p className="text-xs text-muted-foreground">{item.product_no}</p></td><td className="px-5 py-3">{item.platform}<p className="text-xs text-muted-foreground">{item.shop}</p></td><td className="px-5 py-3">{statusLabels[item.desired_status] || item.desired_status}</td><td className="px-5 py-3">{statusLabels[item.remote_status] || item.remote_status}</td><td className="px-5 py-3 tabular-nums">{item.currency} {Number(item.price).toFixed(2)}</td><td className="px-5 py-3 text-muted-foreground">{item.external_listing_id || "—"}</td></tr>)}</tbody></table></div> : <div className="flex min-h-56 flex-col items-center justify-center text-center"><Store className="size-7 text-muted-foreground" /><p className="mt-3 text-sm font-medium">暂无发布记录</p><p className="mt-1 text-xs text-muted-foreground">完成店铺接入后，可以在上架工作台准备刊登。</p></div>}</section> : <>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">{[{ label: "可选自有商品", value: overview?.summary.available_owned }, { label: "有主图商品", value: overview?.summary.image_ready_owned }, { label: "已连接店铺", value: overview?.summary.connected_accounts }, { label: "已上架刊登", value: overview?.summary.active_listings }].map((item) => <div key={item.label} className="rounded-xl border bg-card p-4"><p className="text-xs text-muted-foreground">{item.label}</p><p className="mt-3 text-2xl font-semibold tabular-nums">{item.value ?? "—"}</p></div>)}</div>
      <div className="grid gap-5 xl:grid-cols-[minmax(0,1.25fr)_minmax(350px,0.75fr)]"><div className="space-y-5">
        <Step number={1} title="选择商品" hint="一次可以选择多件商品；只有自有且可售的商品进入上架准备。"><div className="relative max-w-md"><Search className="absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" /><input value={query} onChange={(event) => { setQuery(event.target.value); setSelectedProducts([]); setPrices({}); setLoading(true) }} placeholder="搜索商品名称或编号" aria-label="搜索待上架商品" className="h-9 w-full rounded-md border bg-background pl-9 pr-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring" /></div><div className="mt-4 divide-y rounded-lg border">{productItems.length ? productItems.map((product) => <label key={product.id} className="flex cursor-pointer items-center gap-3 px-3 py-3 hover:bg-muted/40"><input type="checkbox" checked={selectedProducts.includes(product.id)} onChange={(event) => setSelectedProducts((current) => event.target.checked ? [...current, product.id] : current.filter((id) => id !== product.id))} className="size-4 accent-foreground" /><ProductThumbnail id={product.id} hasImage={product.has_image} /><span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium">{product.title}</span><span className="mt-1 block text-xs text-muted-foreground">{product.product_no} · {product.brand || "未标品牌"}</span></span><span className={`shrink-0 rounded-md border px-2 py-1 text-xs ${product.has_image ? "text-emerald-700 dark:text-emerald-400" : "text-amber-700 dark:text-amber-400"}`}>{product.has_image ? "图片齐全" : "缺少主图"}</span></label>) : <p className="p-8 text-center text-sm text-muted-foreground">暂无符合条件的自有可售商品</p>}</div><p className="mt-3 text-xs text-muted-foreground">已选择 {selectedProducts.length} 件。只二、红布林等来源商品是采集资料，不会自动作为自有库存上架。</p></Step>
        <Step number={2} title="选择目标店铺" hint="一个商品可同时准备多个平台的刊登；每个店铺独立设置价格。"><div className="grid gap-3 sm:grid-cols-2">{overview?.platforms.map((platform) => <div key={platform.id} className="rounded-lg border p-4"><div className="flex items-center justify-between gap-2"><p className="font-medium">{platform.name}</p><span className="rounded border px-2 py-0.5 text-[11px] text-muted-foreground">{platform.mode === "manual" ? "人工模式" : "接口模式"}</span></div><p className="mt-1 text-xs text-muted-foreground">{platform.accounts.length} 个店铺</p><div className="mt-3 space-y-2">{platform.accounts.length ? platform.accounts.map((account) => <label key={account.id} className="flex items-center gap-2 rounded-md border px-3 py-2 text-sm"><input type="checkbox" disabled={account.status !== "enabled"} checked={selectedAccounts.includes(account.id)} onChange={(event) => setSelectedAccounts((current) => event.target.checked ? [...current, account.id] : current.filter((id) => id !== account.id))} className="size-4 accent-foreground" /><span className="flex-1">{account.name}</span><span className="text-xs text-muted-foreground">{account.status === "enabled" ? "已连接" : "未启用"}</span></label>) : <p className="rounded-md bg-muted/50 px-3 py-3 text-xs text-muted-foreground">尚未连接店铺</p>}</div></div>)}</div><Link href="/platforms" className="mt-4 inline-flex items-center gap-1.5 text-sm font-medium underline underline-offset-4">查看店铺接入状态<ExternalLink className="size-3.5" /></Link></Step>
        <Step number={3} title="配置各店铺刊登内容" hint="默认采用商品名称；售价按店铺单独设置，刊登前再核对分类与成色映射。">{chosen.length && selectedAccounts.length ? <div className="space-y-4">{chosen.map((product) => <div key={product.id} className="rounded-lg border p-4"><p className="text-sm font-medium">{product.title}</p><div className="mt-3 grid gap-3 sm:grid-cols-2">{selectedAccounts.map((accountId) => { const target = accountMap.get(accountId); return <label key={accountId} className="text-xs text-muted-foreground">{target?.platform.name} · {target?.account.name} 售价<input type="number" min="0.01" step="0.01" value={prices[`${product.id}:${accountId}`] || ""} onChange={(event) => setPrices((current) => ({ ...current, [`${product.id}:${accountId}`]: event.target.value }))} placeholder="输入售价" className="mt-1 h-9 w-full rounded-md border bg-background px-3 text-sm text-foreground" /></label> })}</div></div>)}</div> : <div className="flex min-h-32 items-center justify-center rounded-lg border border-dashed text-sm text-muted-foreground">选择商品和目标店铺后，设置各店铺售价</div>}</Step>
      </div><div className="space-y-5"><section className="rounded-xl border bg-card p-5 xl:sticky xl:top-5"><div className="flex items-center gap-2"><CircleHelp className="size-4 text-muted-foreground" /><h2 className="text-sm font-semibold">上架前核对</h2></div><p className="mt-2 text-xs text-muted-foreground">{selectedProducts.length} 件商品 × {selectedAccounts.length} 个店铺，共 {selectedProducts.length * selectedAccounts.length} 条刊登计划</p><div className="mt-5 space-y-3">{blockers.length ? blockers.map((blocker) => <div key={blocker} className="flex gap-2 text-sm text-amber-700 dark:text-amber-400"><AlertCircle className="mt-0.5 size-4 shrink-0" />{blocker}</div>) : <div className="flex gap-2 text-sm text-emerald-700 dark:text-emerald-400"><Check className="size-4" />商品、图片、店铺与售价已填写</div>}</div><div className="mt-5 border-t pt-5"><p className="text-xs leading-5 text-muted-foreground">95分 / 小程序支持远端上架。95分需在商品 attributes.fen95_publish 中配置 brand_id、类目与 https 图片。</p><button type="button" disabled={!canSubmitRemote || submitting} onClick={() => void submitPublishing()} className="mt-4 h-10 w-full rounded-md bg-primary text-sm font-medium text-primary-foreground disabled:opacity-50">{submitting ? "提交中…" : "创建上架任务"}</button></div></section></div></div>
    </>}
  </div>
}
