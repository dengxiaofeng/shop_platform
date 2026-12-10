"use client"

import Image from "next/image"
import Link from "next/link"
import { useCallback, useEffect, useRef, useState } from "react"
import { ArrowLeft, ExternalLink, ImagePlus, Package, Pencil, X } from "lucide-react"
import { toast } from "sonner"
import { api, apiForm } from "@/lib/api"
import { readSession } from "@/lib/session"
import { usePermissions } from "@/components/layout/permissions-context"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { SearchableSelect } from "@/components/ui/searchable-select"

type SourceImage = { url: string; label: string }
type ProductDetail = {
  id: number; product_no: string; title: string; brand: string | null; category: string | null;
  brand_id: number | null; category_id: number | null; condition_grade: string | null;
  series: string | null; article_no: string | null; model_name: string | null;
  color: string | null; material: string | null; specification: string | null;
  condition: string | null; description: string | null; defects: unknown; accessories: unknown;
  origin: string; platform_status: string | null; lifecycle_status: string;
  source_sku: string | null; platform_item_id: string | null; store: string | null;
  release_date: string | null; sold_at: string | null; market_price: string | number | null;
  settlement_price: string | number | null; source_url: string | null; details: unknown;
  maintenance: unknown; inspection_details: unknown; inspected_at: string | null;
  skus: { code: string; cost_price: string; sale_price: string; currency: string }[];
  stock?: { on_hand: number; reserved: number; available: number };
  images: { id: number; is_primary: boolean }[]; detail_images: SourceImage[]; flaw_images: SourceImage[];
  created_at: string | null;
}
type ProductForm = {
  title: string; brandId: string; categoryId: string;
  series: string; articleNo: string; modelName: string;
  color: string; material: string; specification: string;
  conditionGrade: string; description: string; defects: string;
  marketPrice: string; settlementPrice: string; costPrice: string; salePrice: string;
}
const emptyForm: ProductForm = {
  title: "", brandId: "", categoryId: "",
  series: "", articleNo: "", modelName: "",
  color: "", material: "", specification: "",
  conditionGrade: "", description: "", defects: "",
  marketPrice: "", settlementPrice: "", costPrice: "", salePrice: "",
}
type DetailItem =
  | { kind: "existing"; id: number }
  | { kind: "new"; key: string; file: File; url: string }
type PrimaryChoice =
  | { kind: "existing"; id: number }
  | { kind: "new"; file: File; url: string }
const MAX_DETAIL_IMAGES = 11

function detailKey(item: DetailItem) {
  return item.kind === "existing" ? `e-${item.id}` : `n-${item.key}`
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

function inputPrice(value: unknown) {
  if (value == null || value === "") return ""
  return String(value)
}

function defectText(value: unknown) {
  if (typeof value === "string") return value
  const text = asText(value)
  return text === "—" ? "" : text
}

function Field({ label, value }: { label: string; value: unknown }) {
  return <div className="grid grid-cols-[5.5rem_minmax(0,1fr)] gap-3 border-b py-3 text-sm last:border-b-0"><dt className="text-muted-foreground">{label}</dt><dd className="min-w-0 break-words">{asText(value)}</dd></div>
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return <section className="overflow-hidden rounded-xl border bg-card"><h2 className="border-b px-5 py-3.5 text-sm font-semibold">{title}</h2><div className="px-5 py-2">{children}</div></section>
}

function EditThumbnail({ productId, imageId, className }: { productId: number; imageId: number; className?: string }) {
  const [url, setUrl] = useState("")
  useEffect(() => {
    const controller = new AbortController()
    let objectUrl = ""
    const token = readSession()?.access_token
    fetch(`/api/v1/products/${productId}/images/${imageId}`, { headers: token ? { Authorization: `Bearer ${token}` } : {}, signal: controller.signal })
      .then((response) => { if (!response.ok) throw new Error("Image unavailable"); return response.blob() })
      .then((blob) => { if (!controller.signal.aborted) { objectUrl = URL.createObjectURL(blob); setUrl(objectUrl) } })
      .catch(() => setUrl(""))
    return () => { controller.abort(); if (objectUrl) URL.revokeObjectURL(objectUrl) }
  }, [productId, imageId])
  if (!url) return <span className={`flex items-center justify-center text-muted-foreground ${className ?? ""}`}><Package className="size-4" /></span>
  // eslint-disable-next-line @next/next/no-img-element
  return <img src={url} alt="" className={className} draggable={false} />
}

export function ProductDetailWorkspace({ productId }: { productId: number }) {
  const permissions = usePermissions()
  const canUpdate = permissions.includes("product.update")
  const [product, setProduct] = useState<ProductDetail | null>(null)
  const [selectedRemote, setSelectedRemote] = useState("")
  const [selectedLocal, setSelectedLocal] = useState("")
  const [zoomed, setZoomed] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")
  const [editing, setEditing] = useState(false)
  const [saving, setSaving] = useState(false)
  const [form, setForm] = useState<ProductForm>(emptyForm)
  const [primaryChoice, setPrimaryChoice] = useState<PrimaryChoice | null>(null)
  const [detailItems, setDetailItems] = useState<DetailItem[]>([])
  const [removedImageIds, setRemovedImageIds] = useState<number[]>([])
  const originalPrimaryRef = useRef<number | null>(null)

  const loadProduct = useCallback(async (silent = false) => {
    if (!silent) setLoading(true)
    try {
      const result = await api<ProductDetail>(`/products/${productId}`)
      if (result.code !== 0) { setError(result.message); return }
      setProduct(result.data)
      setError("")
    } catch {
      setError("无法加载商品详情，请检查服务连接。")
    } finally {
      setLoading(false)
    }
  }, [productId])

  useEffect(() => { void loadProduct() }, [loadProduct])

  const loadBrandOptions = useCallback(async (query: string) => {
    const suffix = query ? `&q=${encodeURIComponent(query)}` : ""
    const result = await api<{ items: { id: number; name: string }[] }>(`/brands?status=all&limit=50${suffix}`)
    if (result.code !== 0) return []
    return result.data.items.map((item) => ({ value: String(item.id), label: item.name }))
  }, [])

  const loadCategoryOptions = useCallback(async (query: string) => {
    const suffix = query ? `&q=${encodeURIComponent(query)}` : ""
    const result = await api<{ items: { id: number; name: string }[] }>(`/categories?status=all&limit=50${suffix}`)
    if (result.code !== 0) return []
    return result.data.items.map((item) => ({ value: String(item.id), label: item.name }))
  }, [])

  const primaryImageId = product?.images.find((item) => item.is_primary)?.id ?? product?.images[0]?.id
  const localDetailIds = (product?.images ?? []).filter((item) => item.id !== primaryImageId).map((item) => item.id)
  const imageIdsKey = (product?.images ?? []).map((item) => item.id).join(",")
  const [loadedImages, setLoadedImages] = useState<{ key: string; urls: Record<number, string> }>({ key: "", urls: {} })
  useEffect(() => {
    const ids = imageIdsKey ? imageIdsKey.split(",").map((value) => Number(value)) : []
    if (!ids.length) return
    const controller = new AbortController()
    const created: string[] = []
    const token = readSession()?.access_token
    void Promise.all(ids.map(async (id) => {
      try {
        const response = await fetch(`/api/v1/products/${productId}/images/${id}`, { headers: token ? { Authorization: `Bearer ${token}` } : {}, signal: controller.signal })
        if (!response.ok) return null
        const blob = await response.blob()
        const url = URL.createObjectURL(blob)
        created.push(url)
        return [id, url] as const
      } catch {
        return null
      }
    })).then((entries) => {
      if (controller.signal.aborted) return
      const urls: Record<number, string> = {}
      for (const entry of entries) if (entry) urls[entry[0]] = entry[1]
      setLoadedImages({ key: imageIdsKey, urls })
    })
    return () => { controller.abort(); for (const url of created) URL.revokeObjectURL(url) }
  }, [productId, imageIdsKey])
  const imageUrls = loadedImages.key === imageIdsKey ? loadedImages.urls : {}
  const localImage = primaryImageId ? imageUrls[primaryImageId] ?? "" : ""

  function startEdit() {
    if (!product) return
    const sku = product.skus[0]
    setForm({
      title: product.title,
      brandId: product.brand_id ? String(product.brand_id) : "",
      categoryId: product.category_id ? String(product.category_id) : "",
      series: product.series || "",
      articleNo: product.article_no || "",
      modelName: product.model_name || "",
      color: product.color || "",
      material: product.material || "",
      specification: product.specification || "",
      conditionGrade: product.condition_grade || "",
      description: product.description || "",
      defects: defectText(product.defects),
      marketPrice: inputPrice(product.market_price),
      settlementPrice: inputPrice(product.settlement_price),
      costPrice: sku ? inputPrice(sku.cost_price) : "",
      salePrice: sku ? inputPrice(sku.sale_price) : "",
    })
    const primary = product.images.find((item) => item.is_primary) ?? product.images[0] ?? null
    originalPrimaryRef.current = primary?.id ?? null
    setPrimaryChoice(primary ? { kind: "existing", id: primary.id } : null)
    setDetailItems(product.images.filter((item) => item.id !== primary?.id).map((item) => ({ kind: "existing", id: item.id })))
    setRemovedImageIds([])
    setEditing(true)
  }

  function resetImageEdit() {
    if (primaryChoice?.kind === "new") URL.revokeObjectURL(primaryChoice.url)
    for (const item of detailItems) {
      if (item.kind === "new") URL.revokeObjectURL(item.url)
    }
    setPrimaryChoice(null)
    setDetailItems([])
    setRemovedImageIds([])
  }

  function cancelEdit() {
    resetImageEdit()
    setEditing(false)
  }

  function choosePrimaryImage(file: File | null) {
    if (!file) return
    if (!file.type.startsWith("image/")) {
      toast.error("请上传 JPG、PNG 或 WebP 图片")
      return
    }
    // 换主图时原主图退回细节图首位，避免图片丢失
    setDetailItems((items) => primaryChoice?.kind === "existing"
      ? [{ kind: "existing", id: primaryChoice.id }, ...items]
      : items)
    if (primaryChoice?.kind === "new") URL.revokeObjectURL(primaryChoice.url)
    setPrimaryChoice({ kind: "new", file, url: URL.createObjectURL(file) })
  }

  function clearNewPrimary() {
    if (primaryChoice?.kind !== "new") return
    URL.revokeObjectURL(primaryChoice.url)
    const originalPrimary = originalPrimaryRef.current
    setDetailItems((items) => items.filter((item) => !(item.kind === "existing" && item.id === originalPrimary)))
    setPrimaryChoice(originalPrimary ? { kind: "existing", id: originalPrimary } : null)
  }

  function promoteToPrimary(target: DetailItem) {
    if (target.kind === "existing") {
      if (primaryChoice?.kind === "new") URL.revokeObjectURL(primaryChoice.url)
      setDetailItems((items) => {
        const next = items.filter((item) => detailKey(item) !== detailKey(target))
        if (primaryChoice?.kind === "existing" && primaryChoice.id !== target.id) {
          return [{ kind: "existing", id: primaryChoice.id }, ...next]
        }
        return next
      })
      setPrimaryChoice({ kind: "existing", id: target.id })
      return
    }
    setDetailItems((items) => {
      const next = items.filter((item) => detailKey(item) !== detailKey(target))
      if (primaryChoice?.kind === "existing") return [{ kind: "existing", id: primaryChoice.id }, ...next]
      return next
    })
    if (primaryChoice?.kind === "new") URL.revokeObjectURL(primaryChoice.url)
    setPrimaryChoice({ kind: "new", file: target.file, url: target.url })
  }

  function addDetailImages(files: FileList | File[]) {
    const all = Array.from(files)
    const accepted = all.filter((file) => file.type.startsWith("image/"))
    if (!accepted.length) {
      toast.error("请上传 JPG、PNG 或 WebP 图片")
      return
    }
    if (accepted.length < all.length) toast.error("部分文件不是图片，已跳过")
    setDetailItems((current) => {
      const room = MAX_DETAIL_IMAGES - current.length
      if (room <= 0) {
        toast.error(`细节图最多 ${MAX_DETAIL_IMAGES} 张`)
        return current
      }
      const next = accepted.slice(0, room)
      if (next.length < accepted.length) toast.error(`细节图最多 ${MAX_DETAIL_IMAGES} 张`)
      return [
        ...current,
        ...next.map((file) => ({
          kind: "new" as const,
          key: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
          file,
          url: URL.createObjectURL(file),
        })),
      ]
    })
  }

  function removeDetailItem(target: DetailItem) {
    if (target.kind === "new") {
      URL.revokeObjectURL(target.url)
    } else {
      setRemovedImageIds((ids) => (ids.includes(target.id) ? ids : [...ids, target.id]))
    }
    setDetailItems((items) => items.filter((item) => detailKey(item) !== detailKey(target)))
  }

  function reorderDetailItems(dragKey: string, targetKey: string) {
    if (dragKey === targetKey) return
    setDetailItems((items) => {
      const from = items.findIndex((item) => detailKey(item) === dragKey)
      const to = items.findIndex((item) => detailKey(item) === targetKey)
      if (from < 0 || to < 0) return items
      const next = [...items]
      const [moved] = next.splice(from, 1)
      next.splice(to, 0, moved)
      return next
    })
  }

  async function saveEdit() {
    if (!product) return
    if (!form.title.trim()) { toast.error("商品标题不能为空"); return }
    setSaving(true)
    try {
      const fields: Record<string, unknown> = {
        title: form.title.trim(),
        brand_id: form.brandId || null,
        category_id: form.categoryId || null,
        series: form.series.trim(),
        article_no: form.articleNo.trim(),
        model_name: form.modelName.trim(),
        color: form.color.trim(),
        material: form.material.trim(),
        specification: form.specification.trim(),
        condition_grade: form.conditionGrade.trim(),
        description: form.description,
        defects: form.defects.trim(),
        market_price: form.marketPrice.trim(),
        settlement_price: form.settlementPrice.trim(),
        cost_price: form.costPrice.trim(),
        sale_price: form.salePrice.trim(),
      }
      const imageOps = {
        remove_image_ids: removedImageIds,
        promote_image_id: primaryChoice?.kind === "existing" && primaryChoice.id !== originalPrimaryRef.current ? primaryChoice.id : null,
        image_order: detailItems.filter((item): item is { kind: "existing"; id: number } => item.kind === "existing").map((item) => item.id),
      }
      const hasUploads = primaryChoice?.kind === "new" || detailItems.some((item) => item.kind === "new")
      const result = hasUploads
        ? await (async () => {
            const formData = new FormData()
            formData.append("payload", JSON.stringify({ ...fields, ...imageOps }))
            if (primaryChoice?.kind === "new") formData.append("image", primaryChoice.file)
            for (const item of detailItems) {
              if (item.kind === "new") formData.append("images", item.file)
            }
            return apiForm<{ id: number; title: string }>(`/products/${productId}`, formData, { method: "PUT" })
          })()
        : await api<{ id: number; title: string }>(`/products/${productId}`, {
            method: "PUT",
            body: JSON.stringify({ ...fields, ...imageOps }),
          })
      if (result.code !== 0) { toast.error(result.message || "保存失败"); return }
      toast.success("商品资料已更新")
      resetImageEdit()
      setEditing(false)
      await loadProduct(true)
    } catch {
      toast.error("保存失败，请检查网络连接")
    } finally {
      setSaving(false)
    }
  }

  if (!permissions.includes("menu.products")) return <p className="p-8 text-sm text-muted-foreground">无权查看商品详情。</p>
  if (loading) return <p className="p-12 text-sm text-muted-foreground">正在加载商品详情...</p>
  if (error || !product) return <div className="space-y-4"><Link href="/products" className="text-sm text-muted-foreground hover:text-foreground">← 返回商品库</Link><p className="rounded-xl border p-8 text-sm">{error || "商品不存在"}</p></div>

  const sku = product.skus[0]
  const price = product.origin === "owned" ? sku?.cost_price : sku?.sale_price
  const status = product.platform_status === "unknown" ? "待确认" : product.platform_status === "offline" ? "已下架" : statusNames[product.lifecycle_status] || product.lifecycle_status
  const photo = editing && primaryChoice?.kind === "new" ? primaryChoice.url : selectedLocal || selectedRemote || localImage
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
        {(localImage || localDetailIds.length > 0 || product.detail_images.length > 0) && <div className="mt-2 grid grid-cols-7 gap-2 sm:grid-cols-9 lg:grid-cols-7 xl:grid-cols-9">
          {localImage && <button type="button" onClick={() => { setSelectedRemote(""); setSelectedLocal("") }} aria-label="查看商品主图" aria-pressed={!selectedRemote && !selectedLocal} className={`aspect-square overflow-hidden rounded-md border bg-white ${!selectedRemote && !selectedLocal ? "border-foreground ring-1 ring-foreground" : "hover:border-foreground/50"}`}><Image src={localImage} alt="主图" width={80} height={80} unoptimized className="size-full object-contain" /></button>}
          {localDetailIds.map((id, index) => imageUrls[id] ? <button type="button" key={`local-${id}`} onClick={() => { setSelectedLocal(imageUrls[id]); setSelectedRemote("") }} aria-label={`查看商品细节图 ${index + 1}`} aria-pressed={selectedLocal === imageUrls[id]} className={`aspect-square overflow-hidden rounded-md border bg-white ${selectedLocal === imageUrls[id] ? "border-foreground ring-1 ring-foreground" : "hover:border-foreground/50"}`}><Image src={imageUrls[id]} alt={`细节图 ${index + 1}`} width={80} height={80} unoptimized loading="lazy" className="size-full object-contain" /></button> : null)}
          {product.detail_images.map((image, index) => <button type="button" key={image.url} onClick={() => { setSelectedRemote(image.url); setSelectedLocal("") }} aria-label={`查看第 ${index + 1} 张详情图`} aria-pressed={selectedRemote === image.url} className={`aspect-square overflow-hidden rounded-md border bg-white ${selectedRemote === image.url ? "border-foreground ring-1 ring-foreground" : "hover:border-foreground/50"}`}><Image src={image.url} alt={image.label || `详情图 ${index + 1}`} width={80} height={80} unoptimized loading="lazy" className="size-full object-contain" /></button>)}
        </div>}
        <p className="mt-2 text-xs text-muted-foreground">共 {product.images.length || product.detail_images.length} 张商品图片</p>
      </div>
      <div className="min-w-0">
        <div className="flex items-start justify-between gap-3">
          <div><p className="text-sm text-muted-foreground">{product.brand || sourceNames[product.origin]}</p><h1 className="mt-2 text-2xl font-semibold tracking-tight">{product.title}</h1><p className="mt-2 text-xs text-muted-foreground">商品编号 · {product.product_no}</p></div>
          <div className="flex shrink-0 items-center gap-2">
            <span className="rounded-full border px-2.5 py-1 text-xs">{status}</span>
            {canUpdate && !editing ? (
              <Button type="button" size="sm" variant="outline" onClick={startEdit}>
                <Pencil className="size-3.5" />编辑
              </Button>
            ) : null}
          </div>
        </div>
        <div className="mt-5 grid gap-3 sm:grid-cols-3"><div className="rounded-lg border bg-muted/30 p-4"><p className="text-xs text-muted-foreground">{product.origin === "owned" ? "采购价" : "售价"}</p><p className="mt-2 text-2xl font-semibold tabular-nums">{money(price, sku?.currency)}</p></div><div className="rounded-lg border p-4"><p className="text-xs text-muted-foreground">可售库存</p><p className="mt-2 text-2xl font-semibold tabular-nums">{product.stock?.available ?? 0}</p><p className="mt-1 text-xs text-muted-foreground">在库 {product.stock?.on_hand ?? 0} · 锁定 {product.stock?.reserved ?? 0}</p>{permissions.includes("menu.inventory") ? <Link href={`/inventory?q=${encodeURIComponent(product.product_no)}`} className="mt-2 inline-block text-xs text-muted-foreground hover:text-foreground">查看库存</Link> : null}</div><div className="rounded-lg border bg-emerald-50/60 p-4 dark:bg-emerald-950/20"><p className="text-xs text-muted-foreground">到手价</p><p className="mt-2 text-2xl font-semibold tabular-nums">{money(product.settlement_price)}</p></div></div>
        {editing ? (
          <div className="mt-5 space-y-4">
            <div className="space-y-2">
              <Label className="text-xs text-muted-foreground">商品主图</Label>
              <div className="flex items-center gap-3">
                <label className="flex size-20 cursor-pointer items-center justify-center overflow-hidden rounded-lg border border-dashed bg-muted/20 hover:bg-muted/40">
                  {primaryChoice?.kind === "new" ? (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src={primaryChoice.url} alt="" className="size-full object-cover" />
                  ) : primaryChoice?.kind === "existing" ? (
                    <EditThumbnail productId={productId} imageId={primaryChoice.id} className="size-full object-cover" />
                  ) : (
                    <ImagePlus className="size-5 text-muted-foreground" />
                  )}
                  <input type="file" accept="image/jpeg,image/png,image/webp" className="sr-only" onChange={(event) => { choosePrimaryImage(event.target.files?.[0] ?? null); event.target.value = "" }} />
                </label>
                <div className="space-y-1 text-xs text-muted-foreground">
                  <p>点击图片更换主图，将作为商品首图与平台主图。</p>
                  {primaryChoice?.kind === "new" ? <button type="button" className="underline" onClick={clearNewPrimary}>撤销更换</button> : null}
                </div>
              </div>
            </div>
            <div className="space-y-2">
              <Label className="text-xs text-muted-foreground">商品细节图</Label>
              <div className="flex flex-wrap items-center gap-2">
                {detailItems.map((item) => (
                  <div
                    key={detailKey(item)}
                    draggable
                    onDragStart={(event) => {
                      event.dataTransfer.setData("text/plain", detailKey(item))
                      event.dataTransfer.effectAllowed = "move"
                    }}
                    onDragOver={(event) => {
                      event.preventDefault()
                      event.dataTransfer.dropEffect = "move"
                    }}
                    onDrop={(event) => {
                      event.preventDefault()
                      const key = event.dataTransfer.getData("text/plain")
                      if (key) reorderDetailItems(key, detailKey(item))
                    }}
                    className="group relative size-20 cursor-grab overflow-hidden rounded-lg border active:cursor-grabbing"
                    title="拖动可排序，悬停可设为主图或删除"
                  >
                    {item.kind === "new" ? (
                      // eslint-disable-next-line @next/next/no-img-element
                      <img src={item.url} alt="" className="size-full object-cover" draggable={false} />
                    ) : (
                      <EditThumbnail productId={productId} imageId={item.id} className="size-full object-cover" />
                    )}
                    <button
                      type="button"
                      aria-label="移除细节图"
                      className="absolute right-0.5 top-0.5 flex size-4 items-center justify-center rounded-full bg-black/60 text-[10px] leading-none text-white"
                      onClick={() => removeDetailItem(item)}
                    >
                      ×
                    </button>
                    <button
                      type="button"
                      className="absolute inset-x-0 bottom-0 bg-black/60 py-0.5 text-[10px] leading-tight text-white opacity-0 transition group-hover:opacity-100"
                      onClick={() => promoteToPrimary(item)}
                    >
                      设为主图
                    </button>
                  </div>
                ))}
                <label className="flex size-20 cursor-pointer items-center justify-center rounded-lg border border-dashed bg-muted/20 hover:bg-muted/40">
                  <ImagePlus className="size-5 text-muted-foreground" />
                  <input
                    type="file"
                    accept="image/jpeg,image/png,image/webp"
                    multiple
                    className="sr-only"
                    onChange={(event) => {
                      if (event.target.files) addDetailImages(event.target.files)
                      event.target.value = ""
                    }}
                  />
                </label>
              </div>
              <p className="text-xs text-muted-foreground">最多 {MAX_DETAIL_IMAGES} 张；拖动缩略图可排序或设为主图，新上传图片追加在现有图片之后。</p>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="sm:col-span-2">
                <Label htmlFor="product-title" className="text-xs text-muted-foreground">标题</Label>
                <Input id="product-title" className="mt-1" value={form.title} onChange={(event) => setForm((current) => ({ ...current, title: event.target.value }))} />
              </div>
              <div>
                <Label className="text-xs text-muted-foreground">品牌</Label>
                <SearchableSelect className="mt-1" value={form.brandId} selectedLabel={product.brand ?? ""} placeholder="选择品牌" loadOptions={loadBrandOptions} onValueChange={(value) => setForm((current) => ({ ...current, brandId: value }))} />
              </div>
              <div>
                <Label className="text-xs text-muted-foreground">类目</Label>
                <SearchableSelect className="mt-1" value={form.categoryId} selectedLabel={product.category ?? ""} placeholder="选择类目" loadOptions={loadCategoryOptions} onValueChange={(value) => setForm((current) => ({ ...current, categoryId: value }))} />
              </div>
              <div>
                <Label htmlFor="product-series" className="text-xs text-muted-foreground">系列</Label>
                <Input id="product-series" className="mt-1" value={form.series} onChange={(event) => setForm((current) => ({ ...current, series: event.target.value }))} />
              </div>
              <div>
                <Label htmlFor="product-article-no" className="text-xs text-muted-foreground">货号</Label>
                <Input id="product-article-no" className="mt-1" value={form.articleNo} onChange={(event) => setForm((current) => ({ ...current, articleNo: event.target.value }))} />
              </div>
              <div>
                <Label htmlFor="product-model-name" className="text-xs text-muted-foreground">型号</Label>
                <Input id="product-model-name" className="mt-1" value={form.modelName} onChange={(event) => setForm((current) => ({ ...current, modelName: event.target.value }))} />
              </div>
              <div>
                <Label htmlFor="product-condition" className="text-xs text-muted-foreground">成色</Label>
                <Input id="product-condition" className="mt-1" value={form.conditionGrade} onChange={(event) => setForm((current) => ({ ...current, conditionGrade: event.target.value }))} />
              </div>
              <div>
                <Label htmlFor="product-color" className="text-xs text-muted-foreground">颜色</Label>
                <Input id="product-color" className="mt-1" value={form.color} onChange={(event) => setForm((current) => ({ ...current, color: event.target.value }))} />
              </div>
              <div>
                <Label htmlFor="product-material" className="text-xs text-muted-foreground">材质</Label>
                <Input id="product-material" className="mt-1" value={form.material} onChange={(event) => setForm((current) => ({ ...current, material: event.target.value }))} />
              </div>
              <div className="sm:col-span-2">
                <Label htmlFor="product-spec" className="text-xs text-muted-foreground">规格</Label>
                <Input id="product-spec" className="mt-1" value={form.specification} onChange={(event) => setForm((current) => ({ ...current, specification: event.target.value }))} />
              </div>
            </div>
            <div>
              <Label htmlFor="product-description" className="text-xs text-muted-foreground">描述</Label>
              <textarea id="product-description" rows={4} className="mt-1 w-full rounded-md border border-input bg-background px-3 py-2 text-sm shadow-xs outline-none focus-visible:border-ring focus-visible:ring-2 focus-visible:ring-ring/40" value={form.description} onChange={(event) => setForm((current) => ({ ...current, description: event.target.value }))} />
            </div>
            <div>
              <Label htmlFor="product-defects" className="text-xs text-muted-foreground">瑕疵说明</Label>
              <textarea id="product-defects" rows={3} placeholder="记录瑕疵部位与描述，如：包身底部有轻微划痕" className="mt-1 w-full rounded-md border border-input bg-background px-3 py-2 text-sm shadow-xs outline-none focus-visible:border-ring focus-visible:ring-2 focus-visible:ring-ring/40" value={form.defects} onChange={(event) => setForm((current) => ({ ...current, defects: event.target.value }))} />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <Label htmlFor="product-market-price" className="text-xs text-muted-foreground">参考价</Label>
                <Input id="product-market-price" inputMode="decimal" className="mt-1" value={form.marketPrice} onChange={(event) => setForm((current) => ({ ...current, marketPrice: event.target.value }))} />
              </div>
              <div>
                <Label htmlFor="product-settlement-price" className="text-xs text-muted-foreground">到手价</Label>
                <Input id="product-settlement-price" inputMode="decimal" className="mt-1" value={form.settlementPrice} onChange={(event) => setForm((current) => ({ ...current, settlementPrice: event.target.value }))} />
              </div>
              <div>
                <Label htmlFor="product-cost-price" className="text-xs text-muted-foreground">采购价</Label>
                <Input id="product-cost-price" inputMode="decimal" className="mt-1" value={form.costPrice} onChange={(event) => setForm((current) => ({ ...current, costPrice: event.target.value }))} />
              </div>
              <div>
                <Label htmlFor="product-sale-price" className="text-xs text-muted-foreground">售价</Label>
                <Input id="product-sale-price" inputMode="decimal" className="mt-1" value={form.salePrice} onChange={(event) => setForm((current) => ({ ...current, salePrice: event.target.value }))} />
              </div>
            </div>
            <div className="flex items-center gap-2 pt-1">
              <Button type="button" size="sm" disabled={saving} onClick={() => void saveEdit()}>{saving ? "保存中..." : "保存"}</Button>
              <Button type="button" size="sm" variant="outline" disabled={saving} onClick={cancelEdit}>取消</Button>
            </div>
          </div>
        ) : (
          <>
            <p className="mt-3 text-xs text-muted-foreground">参考价 {money(product.market_price)}</p>
            <dl className="mt-4 grid gap-x-5 md:grid-cols-2"><Field label="SKU" value={product.source_sku || sku?.code} /><Field label="平台 ID" value={product.platform_item_id} /><Field label="成色" value={product.condition} /><Field label="类目" value={product.category} /><Field label="系列" value={product.series} /><Field label="来源" value={sourceNames[product.origin]} /><Field label="店铺" value={product.store} /></dl>
            {product.source_url?.startsWith("https://") && <a href={product.source_url} target="_blank" rel="noopener noreferrer" className="mt-4 inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground">查看平台原页面<ExternalLink className="size-3.5" /></a>}
          </>
        )}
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
