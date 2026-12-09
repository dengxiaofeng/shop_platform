"use client"

import Image from "next/image"
import Link from "next/link"
import { useEffect, useState } from "react"
import { ArrowLeft, ExternalLink, Package, X } from "lucide-react"
import { api } from "@/lib/api"
import { readSession } from "@/lib/session"
import { usePermissions } from "@/components/layout/permissions-context"

type SourceImage = { url: string; label: string }
type ProductDetail = {
  id: number; product_no: string; title: string; brand: string | null; category: string | null;
  series: string | null; color: string | null; material: string | null; specification: string | null;
  condition: string | null; description: string | null; defects: unknown; accessories: unknown;
  origin: string; platform_status: string | null; lifecycle_status: string;
  source_sku: string | null; platform_item_id: string | null; store: string | null;
  release_date: string | null; sold_at: string | null; market_price: string | number | null;
  settlement_price: string | number | null; source_url: string | null; details: unknown;
  maintenance: unknown; inspection_details: unknown; inspected_at: string | null;
  skus: { code: string; cost_price: string; sale_price: string; currency: string }[];
  stock?: { on_hand: number; reserved: number; available: number };
  images: { id: number }[]; detail_images: SourceImage[]; flaw_images: SourceImage[];
  created_at: string | null;
}
const sourceNames: Record<string, string> = { owned: "自有采购", share: "只二", plums: "红布林", zgyp: "中古优品", huimai: "会麦", eco: "ECO" }
const statusNames: Record<string, string> = { available: "可售", sold: "已售", archived: "已归档" }

function asText(value: unknown): string {
  if (value == null || value === "") return "—"
  if (typeof value === "string") {
    if (value.startsWith("[") || value.startsWith("{")) {
      try { return asText(JSON.parse(value)) } catch { return value }
    }
    return value
  }
  if (typeof value === "number" || typeof value === "boolean") return String(value)
  if (Array.isArray(value)) return value.map(asText).filter((item) => item !== "—").join("、") || "—"
  if (typeof value === "object") return Object.entries(value).map(([key, item]) => `${key}：${asText(item)}`).join("；") || "—"
  return "—"
}

function money(value: string | number | null | undefined, currency = "CNY") {
  if (value == null || Number(value) === 0) return "—"
  return `${currency === "CNY" ? "¥" : `${currency} `}${Number(value).toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

function Field({ label, value }: { label: string; value: unknown }) {
  return <div className="grid grid-cols-[5.5rem_minmax(0,1fr)] gap-3 border-b py-3 text-sm last:border-b-0"><dt className="text-muted-foreground">{label}</dt><dd className="min-w-0 break-words">{asText(value)}</dd></div>
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return <section className="overflow-hidden rounded-xl border bg-card"><h2 className="border-b px-5 py-3.5 text-sm font-semibold">{title}</h2><div className="px-5 py-2">{children}</div></section>
}

export function ProductDetailWorkspace({ productId }: { productId: number }) {
  const permissions = usePermissions()
  const [product, setProduct] = useState<ProductDetail | null>(null)
  const [selectedRemote, setSelectedRemote] = useState("")
  const [localImage, setLocalImage] = useState("")
  const [zoomed, setZoomed] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")

  useEffect(() => {
    let cancelled = false
    api<ProductDetail>(`/products/${productId}`)
      .then((result) => {
        if (cancelled) return
        if (result.code !== 0) { setError(result.message); return }
        setProduct(result.data)
        setError("")
      })
      .catch(() => { if (!cancelled) setError("无法加载商品详情，请检查服务连接。") })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [productId])

  const primaryImageId = product?.images[0]?.id
  useEffect(() => {
    if (!primaryImageId) return
    const controller = new AbortController()
    let objectUrl = ""
    const token = readSession()?.access_token
    fetch(`/api/v1/products/${productId}/images/${primaryImageId}`, { headers: token ? { Authorization: `Bearer ${token}` } : {}, signal: controller.signal })
      .then((response) => { if (!response.ok) throw new Error("Image unavailable"); return response.blob() })
      .then((blob) => { if (!controller.signal.aborted) { objectUrl = URL.createObjectURL(blob); setLocalImage(objectUrl) } })
      .catch(() => {})
    return () => { controller.abort(); if (objectUrl) URL.revokeObjectURL(objectUrl) }
  }, [primaryImageId, productId])

  if (!permissions.includes("menu.products")) return <p className="p-8 text-sm text-muted-foreground">无权查看商品详情。</p>
  if (loading) return <p className="p-12 text-sm text-muted-foreground">正在加载商品详情...</p>
  if (error || !product) return <div className="space-y-4"><Link href="/products" className="text-sm text-muted-foreground hover:text-foreground">← 返回商品库</Link><p className="rounded-xl border p-8 text-sm">{error || "商品不存在"}</p></div>

  const sku = product.skus[0]
  const price = product.origin === "owned" ? sku?.cost_price : sku?.sale_price
  const status = product.platform_status === "unknown" ? "待确认" : product.platform_status === "offline" ? "已下架" : statusNames[product.lifecycle_status] || product.lifecycle_status
  const photo = selectedRemote || localImage
  const attributes = Array.isArray(product.details)
    ? product.details.map((item) => ({ label: item?.name || "属性", value: item?.values || item?.value })).filter((item) => item.value != null)
    : product.details && typeof product.details === "object"
      ? Object.entries(product.details as Record<string, unknown>).map(([label, value]) => ({ label, value })).filter((item) => item.value != null)
      : []
  const flaws = Array.isArray(product.defects) ? product.defects : []
  const maintenance = Array.isArray(product.maintenance) ? product.maintenance : []
  const accessories = Array.isArray(product.accessories) ? product.accessories : []

  return <div className="space-y-4">
    <Link href="/products" className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground"><ArrowLeft className="size-4" />返回商品库</Link>
    <section className="grid gap-5 rounded-xl border bg-card p-4 lg:grid-cols-[minmax(340px,0.82fr)_minmax(0,1.18fr)] lg:gap-6 lg:p-5">
      <div className="min-w-0">
        <button type="button" onClick={() => photo && setZoomed(true)} aria-label="放大商品图片" className="flex aspect-square w-full items-center justify-center overflow-hidden rounded-lg border bg-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring">
          {photo ? <Image src={photo} alt={product.title} width={760} height={760} unoptimized onError={() => selectedRemote && setSelectedRemote("")} className="size-full object-contain" /> : <div className="flex flex-col items-center gap-3 text-muted-foreground"><Package className="size-9" /><span className="text-sm">暂无商品图片</span></div>}
        </button>
        {(localImage || product.detail_images.length > 0) && <div className="mt-2 grid grid-cols-7 gap-2 sm:grid-cols-9 lg:grid-cols-7 xl:grid-cols-9">
          {localImage && <button type="button" onClick={() => setSelectedRemote("")} aria-label="查看商品主图" aria-pressed={!selectedRemote} className={`aspect-square overflow-hidden rounded-md border bg-white ${!selectedRemote ? "border-foreground ring-1 ring-foreground" : "hover:border-foreground/50"}`}><Image src={localImage} alt="主图" width={80} height={80} unoptimized className="size-full object-contain" /></button>}
          {product.detail_images.map((image, index) => <button type="button" key={image.url} onClick={() => setSelectedRemote(image.url)} aria-label={`查看第 ${index + 1} 张详情图`} aria-pressed={selectedRemote === image.url} className={`aspect-square overflow-hidden rounded-md border bg-white ${selectedRemote === image.url ? "border-foreground ring-1 ring-foreground" : "hover:border-foreground/50"}`}><Image src={image.url} alt={image.label || `详情图 ${index + 1}`} width={80} height={80} unoptimized loading="lazy" className="size-full object-contain" /></button>)}
        </div>}
        <p className="mt-2 text-xs text-muted-foreground">共 {product.detail_images.length || product.images.length} 张商品图片</p>
      </div>
      <div className="min-w-0">
        <div className="flex items-start justify-between gap-3"><div><p className="text-sm text-muted-foreground">{product.brand || sourceNames[product.origin]}</p><h1 className="mt-2 text-2xl font-semibold tracking-tight">{product.title}</h1><p className="mt-2 text-xs text-muted-foreground">商品编号 · {product.product_no}</p></div><span className="shrink-0 rounded-full border px-2.5 py-1 text-xs">{status}</span></div>
        <div className="mt-5 grid gap-3 sm:grid-cols-3"><div className="rounded-lg border bg-muted/30 p-4"><p className="text-xs text-muted-foreground">{product.origin === "owned" ? "采购价" : "售价"}</p><p className="mt-2 text-2xl font-semibold tabular-nums">{money(price, sku?.currency)}</p></div><div className="rounded-lg border p-4"><p className="text-xs text-muted-foreground">可售库存</p><p className="mt-2 text-2xl font-semibold tabular-nums">{product.stock?.available ?? 0}</p><p className="mt-1 text-xs text-muted-foreground">在库 {product.stock?.on_hand ?? 0} · 锁定 {product.stock?.reserved ?? 0}</p>{permissions.includes("menu.inventory") ? <Link href={`/inventory?q=${encodeURIComponent(product.product_no)}`} className="mt-2 inline-block text-xs text-muted-foreground hover:text-foreground">查看库存</Link> : null}</div><div className="rounded-lg border bg-emerald-50/60 p-4 dark:bg-emerald-950/20"><p className="text-xs text-muted-foreground">到手价</p><p className="mt-2 text-2xl font-semibold tabular-nums">{money(product.settlement_price)}</p></div></div>
        <p className="mt-3 text-xs text-muted-foreground">参考价 {money(product.market_price)}</p>
        <dl className="mt-4 grid gap-x-5 md:grid-cols-2"><Field label="SKU" value={product.source_sku || sku?.code} /><Field label="平台 ID" value={product.platform_item_id} /><Field label="成色" value={product.condition} /><Field label="分类" value={product.category} /><Field label="系列" value={product.series} /><Field label="来源" value={sourceNames[product.origin]} /><Field label="店铺" value={product.store} /></dl>
        {product.source_url?.startsWith("https://") && <a href={product.source_url} target="_blank" rel="noopener noreferrer" className="mt-4 inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground">查看平台原页面<ExternalLink className="size-3.5" /></a>}
      </div>
    </section>
    <div className="grid gap-4 lg:grid-cols-2">
      <Section title="商品属性"><dl>{attributes.length ? attributes.slice(0, 24).map((item, index) => <Field key={`${item.label}-${index}`} label={item.label} value={item.value} />) : <><Field label="材质" value={product.material} /><Field label="颜色" value={product.color} /><Field label="规格" value={product.specification} /><Field label="系列" value={product.series} /></>}</dl></Section>
      <Section title="成色与瑕疵"><p className="py-2 text-xs font-medium">成色说明</p><p className="pb-3 text-sm leading-6">{asText(product.description)}</p><p className="border-t py-3 text-xs font-medium">瑕疵记录</p>{flaws.length ? <dl>{flaws.map((flaw, index) => <Field key={index} label={flaw?.position || "未标注部位"} value={flaw?.name || flaw} />)}</dl> : <p className="pb-3 text-sm text-muted-foreground">{asText(product.defects) === "—" ? "暂无瑕疵记录" : asText(product.defects)}</p>}</Section>
    </div>
    <Section title="瑕疵图片">{product.flaw_images.length ? <div className="grid grid-cols-3 gap-3 py-3 sm:grid-cols-5 lg:grid-cols-8">{product.flaw_images.map((image) => <a key={image.url} href={image.url} target="_blank" rel="noopener noreferrer" className="group"><span className="block aspect-square overflow-hidden rounded-md border bg-white"><Image src={image.url} alt={image.label || "瑕疵图片"} width={160} height={160} unoptimized loading="lazy" className="size-full object-cover transition-transform group-hover:scale-105" /></span><span className="mt-1 block truncate text-xs text-muted-foreground">{image.label || "瑕疵图片"}</span></a>)}</div> : <p className="py-3 text-sm text-muted-foreground">暂无瑕疵图片记录</p>}</Section>
    <Section title="维修、附件与鉴定"><div className="grid gap-5 py-3 md:grid-cols-3"><div><h3 className="text-xs font-medium">维修 / 处理记录</h3><p className="mt-3 text-sm text-muted-foreground">{maintenance.length ? asText(maintenance) : "暂无维修记录"}</p></div><div><h3 className="text-xs font-medium">随附附件</h3><div className="mt-3 flex flex-wrap gap-1.5">{accessories.length ? accessories.map((item, index) => <span key={index} className="rounded-md border px-2 py-1 text-xs">{asText(item)}</span>) : <span className="text-sm text-muted-foreground">暂无附件记录</span>}</div></div><div><h3 className="text-xs font-medium">鉴定日期</h3><p className="mt-3 text-sm">{product.inspected_at?.slice(0, 10) || "—"}</p>{product.inspection_details != null && <p className="mt-2 text-xs text-muted-foreground">{asText(product.inspection_details)}</p>}</div></div></Section>
    <Section title="记录信息"><dl className="grid gap-x-8 md:grid-cols-3"><Field label="挂售日期" value={product.release_date?.slice(0, 10)} /><Field label="售出日期" value={product.sold_at?.slice(0, 10)} /><Field label="录入日期" value={product.created_at?.slice(0, 10)} /></dl></Section>
    {zoomed && photo && <div role="dialog" aria-modal="true" aria-label="放大商品图片" className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-5" onClick={() => setZoomed(false)}><button type="button" aria-label="关闭大图" onClick={() => setZoomed(false)} className="absolute right-5 top-5 rounded-full bg-white p-2 text-black"><X className="size-5" /></button><Image src={photo} alt={product.title} width={1200} height={1200} unoptimized className="max-h-[90vh] w-auto max-w-full object-contain" /></div>}
  </div>
}
