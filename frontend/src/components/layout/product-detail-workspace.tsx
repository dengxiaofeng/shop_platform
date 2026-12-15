"use client"

import Image from "next/image"
import Link from "next/link"
import { useCallback, useEffect, useRef, useState } from "react"
import { ArrowLeft, ExternalLink, ImagePlus, Loader2, Package, Pencil, Sparkles, X } from "lucide-react"
import { toast } from "sonner"
import { api, apiForm } from "@/lib/api"
import { listingSyncFieldLabels } from "@/lib/listing-sync"
import { readSession } from "@/lib/session"
import { usePermissions } from "@/components/layout/permissions-context"
import { Button } from "@/components/ui/button"
import { FilterSelect } from "@/components/ui/filter-select"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { SearchableSelect } from "@/components/ui/searchable-select"
import { cn } from "@/lib/utils"
import { BAG_CATEGORY_ROOT_CODE } from "@/components/layout/category-search-select"
import { EBAY_CONDITION_OPTIONS, conditionLabel, resolveConditionOption } from "@/components/layout/product-entry-ui"
import { emptyFen95PublicValues, Fen95PublicFieldItems, fen95PublicDisplayEntries, fen95PublicFromApi, fen95PublicPayload, type Fen95PublicApi, type Fen95PublicValues, type Fen95QualityOption } from "@/components/layout/fen95-public-fields"

type SourceImage = { url: string; label: string }
type CatalogAttribute = { name: string; name_zh: string; local_field: string | null; local_field_label: string; values: { value: string; value_zh: string }[] }
/** 95分 叶子类目属性（获取类目属性接口返回） */
type Fen95Attribute = { id: number; name: string; property_type: number; value_options: string[]; is_required: number }
type Fen95Attributes = { child_category_id: number | null; list: Fen95Attribute[]; qualities?: Fen95QualityOption[]; warning: string | null }
type MpSpec = { label: string; value: string }
type MpAttributes = { condition: string; specs: MpSpec[]; accessories: string; careNote: string; seriesId: string; seriesName: string; categoryId: string; categoryName: string }
const emptyMpAttributes = (): MpAttributes => ({ condition: "", specs: [], accessories: "", careNote: "", seriesId: "", seriesName: "", categoryId: "", categoryName: "" })
const MP_CONDITIONS = ["9.8", "9.5", "9.0", "8.5"] as const
const MP_PRESET_SPECS = ["颜色", "材质", "尺寸", "序列号", "生产年份"] as const
type ChannelListing = { code: string; name: string; status: string; needs_sync?: boolean; sync_fields?: string[] }
type RelistResult = {
  results: { listing_id: number; platform: string; platform_name: string; ok: boolean; skipped: boolean; error: string | null }[]
  succeeded: number; failed: number; skipped: number
}
const localAttributeFields = [
  { key: "series", label: "系列", productKey: "series" },
  { key: "articleNo", label: "货号", productKey: "article_no" },
  { key: "modelName", label: "型号", productKey: "model_name" },
  { key: "color", label: "颜色", productKey: "color" },
  { key: "material", label: "材质", productKey: "material" },
  { key: "specification", label: "规格", productKey: "specification" },
] as const
type ProductDetail = {
  id: number; product_no: string; title: string; brand: string | null; category: string | null;
  brand_id: number | null; category_id: number | null; condition_grade: string | null;
  series: string | null; article_no: string | null; model_name: string | null;
  color: string | null; material: string | null; specification: string | null;
  condition: string | null; description: string | null; defects: unknown; accessories: unknown;
  ebay_aspects?: Record<string, string | string[]>;
  /** 已保存的 95分类目属性值：键为 95分属性 id */
  fen95_properties?: Record<string, string>;
  /** 已保存的 95分公共属性（成色/尺码/配件/货号等） */
  fen95_public?: Fen95PublicApi;
  care_note?: string | null;
  wechat_mp_condition?: string | null;
  wechat_mp_specs?: MpSpec[] | null;
  wechat_mp_series_id?: string | null;
  wechat_mp_series_name?: string | null;
  wechat_mp_category_id?: string | null;
  wechat_mp_category_name?: string | null;
  origin: string; platform_status: string | null; lifecycle_status: string;
  source_sku: string | null; platform_item_id: string | null; store: string | null;
  release_date: string | null; sold_at: string | null; market_price: string | number | null;
  settlement_price: string | number | null; source_url: string | null; details: unknown;
  maintenance: unknown; inspection_details: unknown; inspected_at: string | null;
  skus: { code: string; cost_price: string; sale_price: string; currency: string }[];
  stock?: { on_hand: number; reserved: number; available: number };
  channel_listings?: ChannelListing[];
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

type RecognitionField = { code: string; suggested_value: string | null }
type RecognitionPayload = {
  provider_mode: string
  error: string | null
  fields: RecognitionField[]
  /** 类目动态属性的识别值：键为 eBay 属性名 */
  extra_aspects?: Record<string, string>
}
// 识别模型返回的成色等级 S/A/B/C/D → eBay Condition 枚举
const recognitionConditionToEntry: Record<string, string> = { S: "NEW", A: "LIKE_NEW", B: "USED_VERY_GOOD", C: "USED_GOOD", D: "USED_ACCEPTABLE" }

function knownText(value: unknown) {
  if (value == null) return null
  const text = String(value).trim()
  if (!text || text.toUpperCase() === "UNKNOWN") return null
  return text
}

function Field({ label, value }: { label: string; value: unknown }) {
  return <div className="min-w-0 space-y-1"><dt className="text-xs font-medium text-muted-foreground">{label}</dt><dd className="break-words whitespace-pre-line text-sm leading-6">{asText(value)}</dd></div>
}

function Section({ title, description, children }: { title: string; description?: string; children: React.ReactNode }) {
  return <section className="overflow-hidden rounded-xl border bg-card"><div className="border-b px-5 py-4"><h2 className="text-sm font-semibold">{title}</h2>{description && <p className="mt-1 text-xs text-muted-foreground">{description}</p>}</div><div className="p-5">{children}</div></section>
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
  const [catalogState, setCatalogState] = useState<{ categoryId: string; attributes: CatalogAttribute[] }>({ categoryId: "", attributes: [] })
  const translatedAspectsRef = useRef(new Set<string>())
  const [extraAspects, setExtraAspects] = useState<Record<string, string>>({})
  // AI 识别：提交商品图 + 细节图（含本次新选），只回填空字段
  const [recognizing, setRecognizing] = useState(false)
  const [recognizeNote, setRecognizeNote] = useState("")
  const recognitionSeqRef = useRef(0)
  // 95分类目属性（销售/基础属性）与录入值，保存时写入 fen95_publish.properties
  const [fen95State, setFen95State] = useState<{ categoryId: string; attributes: Fen95Attribute[]; qualities: Fen95QualityOption[]; warning: string }>({ categoryId: "", attributes: [], qualities: [], warning: "" })
  const [fen95Public, setFen95Public] = useState<Fen95PublicValues>(emptyFen95PublicValues)
  const [fen95PropertyValues, setFen95PropertyValues] = useState<Record<string, string>>({})
  const [mpAttrs, setMpAttrs] = useState<MpAttributes>(emptyMpAttributes)
  const [mpSeriesOptions, setMpSeriesOptions] = useState<{ id: string; name: string }[]>([])
  const [mpCategoryOptions, setMpCategoryOptions] = useState<{ id: string; name: string }[]>([])
  const [mpNewSpec, setMpNewSpec] = useState("")
  const [aspectTab, setAspectTab] = useState<"ebay" | "fen95" | "wechat_mp">("ebay")
  const [primaryChoice, setPrimaryChoice] = useState<PrimaryChoice | null>(null)
  const [detailItems, setDetailItems] = useState<DetailItem[]>([])
  const [removedImageIds, setRemovedImageIds] = useState<number[]>([])
  const originalPrimaryRef = useRef<number | null>(null)

  const loadProduct = useCallback(async () => {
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

  useEffect(() => { queueMicrotask(() => void loadProduct()) }, [loadProduct])

  const activeCategoryId = editing ? form.categoryId : product?.category_id ? String(product.category_id) : ""
  const catalogAttributes = catalogState.categoryId === activeCategoryId ? catalogState.attributes : []
  const fen95Attributes = fen95State.categoryId === activeCategoryId ? fen95State.attributes : []
  const fen95Qualities = fen95State.categoryId === activeCategoryId ? fen95State.qualities : []
  const fen95Warning = fen95State.categoryId === activeCategoryId ? fen95State.warning : ""
  useEffect(() => {
    if (!editing) return
    let cancelled = false
    void api<{ list: { id: string; name: string }[] }>("/procurements/miniprogram-categories")
      .then((result) => { if (!cancelled) setMpCategoryOptions(result.code === 0 ? result.data.list ?? [] : []) })
      .catch(() => { if (!cancelled) setMpCategoryOptions([]) })
    return () => { cancelled = true }
  }, [editing])
  useEffect(() => {
    if (!editing || !form.brandId) { queueMicrotask(() => setMpSeriesOptions([])); return }
    let cancelled = false
    void api<{ list: { id: string; name: string }[] }>(`/procurements/miniprogram-series?brand_id=${encodeURIComponent(form.brandId)}`)
      .then((result) => { if (!cancelled) setMpSeriesOptions(result.code === 0 ? result.data.list ?? [] : []) })
      .catch(() => { if (!cancelled) setMpSeriesOptions([]) })
    return () => { cancelled = true }
  }, [editing, form.brandId])
  useEffect(() => {
    if (!activeCategoryId) return
    let cancelled = false
    void api<{ attributes: CatalogAttribute[] }>(`/procurements/catalog-attributes?category_id=${encodeURIComponent(activeCategoryId)}`)
      .then((result) => { if (!cancelled) setCatalogState({ categoryId: activeCategoryId, attributes: result.code === 0 ? result.data.attributes ?? [] : [] }) })
      .catch(() => { if (!cancelled) setCatalogState({ categoryId: activeCategoryId, attributes: [] }) })
    return () => { cancelled = true }
  }, [activeCategoryId])

  // 95分类目属性：编辑时用于录入，查看时用于把已保存的 属性id → 名称 映射出来
  useEffect(() => {
    if (!activeCategoryId) return
    let cancelled = false
    void api<Fen95Attributes>(`/procurements/fen95-attributes?category_id=${encodeURIComponent(activeCategoryId)}`)
      .then((result) => {
        if (cancelled) return
        const data = result.code === 0 ? result.data : null
        setFen95State({ categoryId: activeCategoryId, attributes: data?.list ?? [], qualities: data?.qualities ?? [], warning: data?.warning || "" })
      })
      .catch(() => { if (!cancelled) setFen95State({ categoryId: activeCategoryId, attributes: [], qualities: [], warning: "" }) })
    return () => { cancelled = true }
  }, [activeCategoryId])

  const loadBrandOptions = useCallback(async (query: string) => {
    const suffix = query ? `&q=${encodeURIComponent(query)}` : ""
    const result = await api<{ items: { id: number; name: string }[] }>(`/brands?status=all&limit=50${suffix}`)
    if (result.code !== 0) return []
    return result.data.items.map((item) => ({ value: String(item.id), label: item.name }))
  }, [])

  const loadCategoryOptions = useCallback(async (query: string) => {
    const suffix = query ? `&q=${encodeURIComponent(query)}` : ""
    const result = await api<{ items: { id: number; name: string }[] }>(`/categories?status=all&root_code=${BAG_CATEGORY_ROOT_CODE}&limit=500${suffix}`)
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

  // 识别用图：本次新选的图片优先，不够再从已保存的商品图/细节图下载补齐
  async function collectRecognitionFiles(): Promise<File[]> {
    const files: File[] = []
    if (primaryChoice?.kind === "new") files.push(primaryChoice.file)
    for (const item of detailItems) {
      if (item.kind === "new") files.push(item.file)
    }
    const existingIds: number[] = []
    if (primaryChoice?.kind === "existing") existingIds.push(primaryChoice.id)
    for (const item of detailItems) {
      if (item.kind === "existing") existingIds.push(item.id)
    }
    const token = readSession()?.access_token
    for (const imageId of existingIds) {
      if (files.length >= 8) break
      try {
        const response = await fetch(`/api/v1/products/${productId}/images/${imageId}`, { headers: token ? { Authorization: `Bearer ${token}` } : {} })
        if (!response.ok) continue
        const blob = await response.blob()
        if (!blob.type.startsWith("image/")) continue
        files.push(new File([blob], `existing-${imageId}.jpg`, { type: blob.type || "image/jpeg" }))
      } catch {
        // 单张图片下载失败时跳过，其余图片继续识别
      }
    }
    return files.slice(0, 8)
  }

  async function resolveBrandId(name: string) {
    if (!name) return ""
    const params = new URLSearchParams({ name })
    const result = await api<{ id: number | null }>(`/brands/resolve?${params}`)
    return result.code === 0 && result.data?.id ? String(result.data.id) : ""
  }

  async function resolveCategoryId(hints: string[]) {
    const result = await api<{ items: { id: number; name: string }[] }>(`/categories?status=all&root_code=${BAG_CATEGORY_ROOT_CODE}&limit=500`)
    if (result.code !== 0 || !result.data) return ""
    const items = result.data.items.filter((item) => item.name.trim())
    const primary = hints[0]?.trim().toLowerCase() || ""
    const exact = items.find((item) => item.name.trim().toLowerCase() === primary)
    if (exact) return String(exact.id)
    const haystack = hints.filter(Boolean).join(" ").toLowerCase()
    const contained = items.filter((item) => haystack.includes(item.name.trim().toLowerCase()))
    contained.sort((left, right) => right.name.length - left.name.length)
    return contained[0] ? String(contained[0].id) : ""
  }

  async function runRecognition() {
    const files = await collectRecognitionFiles()
    if (!files.length) {
      toast.error("请先添加商品图或细节图")
      return
    }
    const seq = ++recognitionSeqRef.current
    setRecognizing(true)
    setRecognizeNote("")
    try {
      const formData = new FormData()
      for (const file of files) formData.append("images", file)
      // 当前类目的 eBay 属性随图提交，识别结果按枚举回填
      const aspectPayload = catalogAttributes.map((row) => ({ name: row.name, name_zh: row.name_zh, local_field: row.local_field, values: row.values.map((item) => ({ value: item.value, value_zh: item.value_zh })) }))
      if (aspectPayload.length) formData.append("aspects", JSON.stringify(aspectPayload.slice(0, 60)))
      const response = await apiForm<RecognitionPayload>("/ai/product-recognition", formData)
      if (recognitionSeqRef.current !== seq) return
      if (response.code !== 0 || !response.data) {
        setRecognizeNote("识别失败，请手动填写商品信息")
        return
      }
      const data = response.data
      const values = new Map(data.fields.map((field) => [field.code, knownText(field.suggested_value)]))
      const value = (code: string) => values.get(code) || ""
      const sizeMark = value("size_mark")
      const specification = sizeMark && sizeMark.length <= 40 && !/[，。；、]/.test(sizeMark) ? sizeMark : ""
      const grade = values.get("condition_grade")
      // 只回填空字段，避免覆盖已核对过的商品资料
      setForm((current) => ({
        ...current,
        title: current.title || value("title"),
        series: current.series || value("series"),
        articleNo: current.articleNo || value("article_no"),
        modelName: current.modelName || value("model_name"),
        color: current.color || value("color"),
        material: current.material || value("material"),
        specification: current.specification || specification,
        conditionGrade: current.conditionGrade || (grade ? recognitionConditionToEntry[grade] || "" : ""),
        description: current.description || value("description"),
        defects: current.defects || value("defects"),
      }))
      // 类目动态属性：只接受当前类目存在的属性；有本地字段映射的写回商品字段
      const localFieldByName = new Map<string, keyof ProductForm>()
      const enumOptionsByName = new Map<string, Set<string>>()
      for (const row of catalogAttributes) {
        if (row.local_field) localFieldByName.set(row.name, row.local_field as keyof ProductForm)
        enumOptionsByName.set(row.name, new Set(row.values.map((item) => item.value)))
      }
      const isValidChoice = (name: string, text: string) => {
        if (!text) return false
        const options = enumOptionsByName.get(name)
        if (!options || !options.size) return true
        return Array.from(options).some((option) => option.toLowerCase() === text.toLowerCase())
      }
      const accepted: Record<string, string> = {}
      for (const [name, raw] of Object.entries(data.extra_aspects ?? {})) {
        const text = raw.trim()
        if (!enumOptionsByName.has(name) || !text) continue
        accepted[name] = text
      }
      if (Object.keys(accepted).length) {
        setExtraAspects((current) => {
          const next = { ...current }
          for (const [name, text] of Object.entries(accepted)) {
            if (localFieldByName.has(name) || isValidChoice(name, next[name] ?? "")) continue
            next[name] = text
          }
          return next
        })
        setForm((current) => {
          let next = current
          for (const [name, text] of Object.entries(accepted)) {
            const field = localFieldByName.get(name)
            if (!field || isValidChoice(name, next[field])) continue
            next = { ...next, [field]: text }
          }
          return next
        })
      }
      // 品牌 / 类目只在未选择时按识别名称解析
      if (!form.brandId) {
        void resolveBrandId(value("brand")).then((brandId) => {
          if (brandId && recognitionSeqRef.current === seq) setForm((current) => ({ ...current, brandId: current.brandId || brandId }))
        })
      }
      if (!form.categoryId) {
        void resolveCategoryId([value("category"), value("title"), value("style"), value("structure")]).then((categoryId) => {
          if (categoryId && recognitionSeqRef.current === seq) setForm((current) => ({ ...current, categoryId: current.categoryId || categoryId }))
        })
      }
      setRecognizeNote(`已识别 ${files.length} 张图片，空字段已自动填入，请核对后保存`)
    } catch {
      if (recognitionSeqRef.current === seq) setRecognizeNote("识别失败，请手动填写商品信息")
    } finally {
      if (recognitionSeqRef.current === seq) setRecognizing(false)
    }
  }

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
      conditionGrade: resolveConditionOption(product.condition_grade || product.condition),
      description: product.description || "",
      defects: defectText(product.defects),
      marketPrice: inputPrice(product.market_price),
      settlementPrice: inputPrice(product.settlement_price),
      costPrice: sku ? inputPrice(sku.cost_price) : "",
      salePrice: sku ? inputPrice(sku.sale_price) : "",
    })
    const savedAspects = Object.fromEntries(Object.entries(product.ebay_aspects ?? {}).map(([name, value]) => [name, Array.isArray(value) ? String(value[0] ?? "") : String(value ?? "")]))
    const importedAttributes = Array.isArray(product.details) ? product.details : product.details && typeof product.details === "object" ? Object.entries(product.details).map(([name, value]) => ({ name, value })) : []
    for (const item of importedAttributes) {
      if (item && typeof item === "object" && "name" in item && typeof item.name === "string" && !savedAspects[item.name]) {
        const value = "values" in item ? item.values : "value" in item ? item.value : null
        if (typeof value === "string") savedAspects[item.name] = value
      }
    }
    setExtraAspects(savedAspects)
    setFen95PropertyValues(product.fen95_properties ?? {})
    setFen95Public(fen95PublicFromApi(product.fen95_public))
    setMpAttrs({
      condition: product.wechat_mp_condition ?? "",
      specs: Array.isArray(product.wechat_mp_specs) ? product.wechat_mp_specs : [],
      accessories: typeof product.accessories === "string" ? product.accessories : "",
      careNote: product.care_note ?? "",
      seriesId: product.wechat_mp_series_id ?? "",
      seriesName: product.wechat_mp_series_name ?? "",
      categoryId: product.wechat_mp_category_id ?? "",
      categoryName: product.wechat_mp_category_name ?? "",
    })
    setAspectTab("ebay")
    setRecognizeNote("")
    setRecognizing(false)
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

  async function saveEdit(options?: { relist?: boolean }) {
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
        ebay_aspects: extraAspects,
        // 95分属性：只提交非空值，键为 95分属性 id（空对象表示清空）
        fen95_properties: Object.fromEntries(
          Object.entries(fen95PropertyValues).filter(([, value]) => value.trim()),
        ),
        // 95分公共属性：整体提交（空字段不传，空对象表示清空）
        fen95_public: fen95PublicPayload(fen95Public),
        wechat_mp_attributes: {
          condition: mpAttrs.condition || null,
          specs: mpAttrs.specs.filter((item) => item.label.trim() && item.value.trim()),
          accessories: mpAttrs.accessories.trim() || null,
          care_note: mpAttrs.careNote.trim() || null,
          series_id: mpAttrs.seriesId || null,
          series_name: mpAttrs.seriesId ? mpAttrs.seriesName : null,
          category_id: mpAttrs.categoryId || null,
          category_name: mpAttrs.categoryId ? mpAttrs.categoryName : null,
        },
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
      if (options?.relist) {
        try {
          const relist = await api<RelistResult>(`/products/${productId}/republish`, { method: "POST", body: JSON.stringify({}) })
          if (relist.code !== 0) {
            toast.error(relist.message || "保存成功，但重新上架失败")
          } else {
            const { succeeded, failed, skipped, results } = relist.data
            if (failed > 0) {
              const first = results.find((row) => !row.ok && !row.skipped)
              toast.error(`保存成功，重新上架失败 ${failed} 个店铺${first ? `（${first.platform_name}：${first.error}）` : ""}`)
            } else {
              toast.success(succeeded > 0 ? `商品资料已更新，已重新上架 ${succeeded} 个店铺` : "商品资料已更新")
            }
            if (skipped > 0) toast.info("95分挂售需先在挂售记录下架，再修改商品信息提交审核")
          }
        } catch {
          toast.error("保存成功，但重新上架请求失败，请检查网络连接")
        }
      } else {
        toast.success("商品资料已更新")
      }
      resetImageEdit()
      setEditing(false)
      await loadProduct()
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
  const syncPending = (product.channel_listings ?? []).filter((channel) => channel.needs_sync)
  const activeChannels = (product.channel_listings ?? []).filter((channel) => channel.status === "active")
  const syncFieldLabels = listingSyncFieldLabels(
    Array.from(new Set(syncPending.flatMap((channel) => channel.sync_fields ?? []))),
  )
  const mainPhoto = editing && primaryChoice?.kind === "new" ? primaryChoice.url : (editing && primaryChoice?.kind === "existing" ? imageUrls[primaryChoice.id] : "") || localImage
  const photo = selectedLocal || selectedRemote || mainPhoto
  const attributes = Array.isArray(product.details)
    ? product.details.map((item) => ({ label: item?.name || "属性", value: item?.values || item?.value })).filter((item) => item.value != null)
    : product.details && typeof product.details === "object"
      ? Object.entries(product.details as Record<string, unknown>).map(([label, value]) => ({ label, value })).filter((item) => item.value != null)
      : []
  const mappedFields = new Set(catalogAttributes.map((row) => row.local_field).filter(Boolean))
  const catalogNames = new Set(catalogAttributes.flatMap((row) => [row.name, row.name_zh]))
  const attributeValue = (row: CatalogAttribute) => {
    const local = localAttributeFields.find((item) => item.key === row.local_field)
    if (local) return editing ? form[local.key] : product[local.productKey] ?? ""
    return editing ? extraAspects[row.name] ?? "" : product.ebay_aspects?.[row.name] ?? attributes.find((item) => item.label === row.name || item.label === row.name_zh)?.value ?? ""
  }
  const translatedValue = (row: CatalogAttribute, value: unknown) => {
    const raw = Array.isArray(value) ? String(value[0] ?? "") : String(value ?? "")
    const translated = row.values.find((item) => item.value === raw)?.value_zh
    return translated ? `${translated}（${raw}）` : raw
  }
  const loadAspectOptions = async (row: CatalogAttribute, query: string) => {
    let options = row.values
    const key = `${activeCategoryId}:${row.name}`
    if (!translatedAspectsRef.current.has(key) && activeCategoryId && (!row.name_zh || options.some((item) => !item.value_zh))) {
      translatedAspectsRef.current.add(key)
      try {
        const params = new URLSearchParams({ category_id: activeCategoryId, translate_aspect: row.name })
        const result = await api<{ attributes: CatalogAttribute[] }>(`/procurements/catalog-attributes?${params}`)
        if (result.code === 0) {
          const updated = result.data.attributes.find((item) => item.name === row.name)
          if (updated) options = updated.values
          setCatalogState((current) => current.categoryId === activeCategoryId ? { ...current, attributes: result.data.attributes } : current)
        }
      } catch { /* 保留原文选项，下一次进入页面可重试 */ }
    }
    const needle = query.trim().toLowerCase()
    return options.filter((item) => !needle || item.value.toLowerCase().includes(needle) || item.value_zh.includes(query.trim())).slice(0, 50).map((item) => ({ value: item.value, label: item.value_zh ? `${item.value_zh}（${item.value}）` : item.value }))
  }
  // 95分属性的候选值直接来自属性定义的 value_options
  const loadFen95PropertyOptions = (row: Fen95Attribute) => async (query: string) => {
    const text = query.trim()
    return row.value_options.filter((option) => !text || option.includes(text)).slice(0, 50).map((option) => ({ value: option, label: option }))
  }
  const formField = (label: string, key: keyof ProductForm, id: string, options?: { wide?: boolean; multiline?: boolean; price?: boolean }) => (
    <div key={id} className={options?.wide ? "sm:col-span-2" : ""}>
      <Label htmlFor={id} className="mb-1.5 block text-xs font-medium text-muted-foreground">{label}</Label>
      {options?.multiline ? <textarea id={id} rows={4} className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring/40" value={form[key]} onChange={(event) => setForm((current) => ({ ...current, [key]: event.target.value }))} /> : <Input id={id} inputMode={options?.price ? "decimal" : undefined} value={form[key]} onChange={(event) => setForm((current) => ({ ...current, [key]: event.target.value }))} />}
    </div>
  )
  const showField = (label: string, value: unknown, wide = false) => <div className={wide ? "sm:col-span-2" : ""}><Field label={label} value={value} /></div>
  // 95分属性：查看时展示已保存值，编辑时展示录入值；类目属性未加载时回退展示已保存的键值
  const fen95SavedProperties = product.fen95_properties ?? {}
  const fen95ValueSource = editing ? fen95PropertyValues : fen95SavedProperties
  const fen95ExtraRows = Object.entries(fen95ValueSource)
    .filter(([id, value]) => value.trim() && !fen95Attributes.some((row) => String(row.id) === id))
    .map(([id, value]) => ({ id, value }))
  // 查看时展示 95分公共属性（成色/尺码/配件/货号等；未填显示 —）
  const fen95SavedPublicEntries = fen95PublicDisplayEntries(product.fen95_public, fen95Qualities, true)

  return <div className="w-full min-w-0 space-y-5 pb-10">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <Link href="/products" className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground"><ArrowLeft className="size-4" />返回商品库</Link>
      <div className="flex items-center gap-2">
        {canUpdate && (editing ? <><Button size="sm" variant="outline" disabled={saving} onClick={cancelEdit}>取消</Button>{activeChannels.length > 0 && <Button size="sm" variant="outline" disabled={saving} onClick={() => void saveEdit({ relist: true })}>{saving ? "处理中..." : "保存并重新上架"}</Button>}<Button size="sm" disabled={saving} onClick={() => void saveEdit()}>{saving ? "保存中..." : "保存修改"}</Button></> : <Button size="sm" onClick={startEdit}><Pencil className="size-3.5" />编辑商品</Button>)}
      </div>
    </div>
    <div className="space-y-1"><p className="text-xs text-muted-foreground">商品库 / 商品详情</p><h1 className="text-2xl font-semibold tracking-tight">{product.title}</h1><p className="text-sm text-muted-foreground">商品编号 {product.product_no} · {sourceNames[product.origin] || product.origin}</p></div>
    {syncPending.length > 0 && <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900 dark:border-amber-900/50 dark:bg-amber-950/40 dark:text-amber-100">
      <p className="font-medium">商品资料已修改，以下渠道仍是旧资料：{syncPending.map((channel) => channel.name).join("、")}</p>
      <p className="mt-1 text-xs">{syncFieldLabels ? `变更字段：${syncFieldLabels}。` : ""}小程序 / eBay 重新挂售即可覆盖；95分需先在挂售记录下架，再修改商品信息提交审核。</p>
    </div>}
    <div className="min-w-0 space-y-5">
      <Section title="商品图片">
          {editing ? (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b pb-3">
                <p className="text-xs text-muted-foreground">{recognizing ? "正在识别商品信息…" : recognizeNote}</p>
                <Button type="button" variant="outline" size="sm" className="gap-1.5" disabled={recognizing} onClick={() => void runRecognition()}>
                  {recognizing ? <Loader2 className="size-3.5 animate-spin" /> : <Sparkles className="size-3.5" />}
                  AI 识别
                </Button>
              </div>
              <div><Label className="mb-2 block text-xs">商品主图</Label><div className="flex items-center gap-2"><label className="flex size-28 cursor-pointer items-center justify-center overflow-hidden rounded-md border border-dashed bg-white">{primaryChoice?.kind === "new" ? <Image src={primaryChoice.url} alt="新主图" width={112} height={112} unoptimized className="size-full object-cover" /> : primaryChoice?.kind === "existing" && imageUrls[primaryChoice.id] ? <Image src={imageUrls[primaryChoice.id]} alt="当前主图" width={112} height={112} unoptimized className="size-full object-contain" /> : <span className="flex flex-col items-center gap-2 text-muted-foreground"><ImagePlus className="size-5" /><span className="text-xs">上传主图</span></span>}<input type="file" accept="image/jpeg,image/png,image/webp" className="sr-only" onChange={(event) => { choosePrimaryImage(event.target.files?.[0] ?? null); event.target.value = "" }} /></label>{primaryChoice?.kind === "new" && <button type="button" className="text-xs underline" onClick={clearNewPrimary}>撤销更换</button>}</div></div>
              <div><Label className="mb-2 block text-xs">商品细节图</Label><div className="flex flex-wrap gap-2">{detailItems.map((item) => <div key={detailKey(item)} draggable onDragStart={(event) => event.dataTransfer.setData("text/plain", detailKey(item))} onDragOver={(event) => event.preventDefault()} onDrop={(event) => { event.preventDefault(); reorderDetailItems(event.dataTransfer.getData("text/plain"), detailKey(item)) }} className="group relative size-28 overflow-hidden rounded-md border">{item.kind === "new" ? <Image src={item.url} alt="新细节图" width={112} height={112} unoptimized className="size-full object-cover" /> : <EditThumbnail productId={productId} imageId={item.id} className="size-full object-cover" />}<button type="button" aria-label="移除细节图" onClick={() => removeDetailItem(item)} className="absolute right-0 top-0 bg-black/70 px-1 text-xs text-white">×</button><button type="button" onClick={() => promoteToPrimary(item)} className="absolute inset-x-0 bottom-0 bg-black/70 text-[10px] text-white">设为主图</button></div>)}<label className="flex size-28 cursor-pointer items-center justify-center rounded-md border border-dashed"><ImagePlus className="size-5 text-muted-foreground" /><input type="file" accept="image/jpeg,image/png,image/webp" multiple className="sr-only" onChange={(event) => { if (event.target.files) addDetailImages(event.target.files); event.target.value = "" }} /></label></div><p className="mt-2 text-xs text-muted-foreground">最多 {MAX_DETAIL_IMAGES} 张，拖动可排序；主图与细节图合计最多 {MAX_DETAIL_IMAGES + 1} 张</p></div>
            </div>
          ) : (
            <>
              <div className="space-y-2"><p className="text-xs font-medium text-muted-foreground">商品图</p><button type="button" onClick={() => { setSelectedLocal(""); setSelectedRemote(""); if (mainPhoto) setZoomed(true) }} aria-label="放大商品图片" className="flex size-28 items-center justify-center overflow-hidden rounded-lg border bg-white">{mainPhoto ? <Image src={mainPhoto} alt={product.title} width={112} height={112} unoptimized className="size-full object-contain" /> : <span className="flex flex-col items-center gap-2 text-muted-foreground"><Package className="size-7" /><span className="text-xs">暂无商品图</span></span>}</button></div>
              <div className="mt-5 border-t pt-4"><p className="mb-2 text-xs font-medium text-muted-foreground">商品细节图 · {localDetailIds.length + product.detail_images.length} 张</p>{localDetailIds.length + product.detail_images.length ? <div className="flex flex-wrap gap-2">
                {localDetailIds.map((id, index) => imageUrls[id] && <button type="button" key={id} onClick={() => { setSelectedLocal(imageUrls[id]); setSelectedRemote(""); setZoomed(true) }} aria-label={`查看商品细节图 ${index + 1}`} className="size-28 overflow-hidden rounded border bg-white hover:border-foreground/50"><Image src={imageUrls[id]} alt={`商品细节图 ${index + 1}`} width={112} height={112} unoptimized className="size-full object-contain" /></button>)}
                {product.detail_images.map((item, index) => <button type="button" key={item.url} onClick={() => { setSelectedRemote(item.url); setSelectedLocal(""); setZoomed(true) }} aria-label={`查看商品细节图 ${localDetailIds.length + index + 1}`} className="size-28 overflow-hidden rounded border bg-white hover:border-foreground/50"><Image src={item.url} alt={item.label || `商品细节图 ${localDetailIds.length + index + 1}`} width={112} height={112} unoptimized className="size-full object-contain" /></button>)}
              </div> : <p className="text-xs text-muted-foreground">暂无商品细节图</p>}</div>
            </>
          )}
        </Section>
        {product.flaw_images.length > 0 && <Section title="瑕疵图片"><div className="grid grid-cols-4 gap-2 sm:grid-cols-6 xl:grid-cols-8">{product.flaw_images.map((item) => <a key={item.url} href={item.url} target="_blank" rel="noopener noreferrer" className="aspect-square overflow-hidden rounded border"><Image src={item.url} alt={item.label || "瑕疵图"} width={80} height={80} unoptimized className="size-full object-cover" /></a>)}</div></Section>}
        <Section title="基础属性">
          <dl className="grid gap-x-6 gap-y-4 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
            {editing ? <>
              {formField("商品标题", "title", "product-title", { wide: true })}
              <div><Label className="mb-1.5 block text-xs text-muted-foreground">品牌</Label><SearchableSelect value={form.brandId} selectedLabel={product.brand ?? ""} placeholder="选择品牌" loadOptions={loadBrandOptions} onValueChange={(value) => { if (value !== form.brandId) setMpAttrs((current) => ({ ...current, seriesId: "", seriesName: "" })); setForm((current) => ({ ...current, brandId: value })) }} /></div>
              <div><Label className="mb-1.5 block text-xs text-muted-foreground">类目</Label><SearchableSelect value={form.categoryId} selectedLabel={product.category ?? ""} placeholder="选择类目" loadOptions={loadCategoryOptions} onValueChange={(value) => { if (value !== form.categoryId) { setFen95PropertyValues({}); setMpAttrs((current) => ({ ...current, categoryId: "", categoryName: "" })) } setForm((current) => ({ ...current, categoryId: value })) }} /></div>
            </> : <>
              {showField("商品标题", product.title, true)}{showField("品牌", product.brand)}{showField("类目", product.category)}{showField("成色", conditionLabel(product.condition_grade || product.condition))}
            </>}
          </dl>
        </Section>
        <Section title="商品属性">
          <div role="tablist" aria-label="商品属性平台" className="mb-4 flex gap-4 border-b text-sm">
            {([["ebay", "eBay"], ["fen95", "95分"], ["wechat_mp", "小程序"]] as const).map(([key, label]) => (
              <button
                key={key}
                type="button"
                role="tab"
                aria-selected={aspectTab === key}
                onClick={() => setAspectTab(key)}
                className={cn(
                  "-mb-px border-b-2 pb-2 transition-colors",
                  aspectTab === key
                    ? "border-foreground font-medium text-foreground"
                    : "border-transparent text-muted-foreground hover:text-foreground",
                )}
              >
                {label}
              </button>
            ))}
          </div>
          {aspectTab === "ebay" ? (
            <div className="grid gap-x-6 gap-y-4 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
              {catalogAttributes.map((row) => {
                const setValue = (value: string) => {
                  const local = localAttributeFields.find((item) => item.key === row.local_field)
                  if (local) setForm((current) => ({ ...current, [local.key]: value }))
                  else setExtraAspects((current) => ({ ...current, [row.name]: value }))
                }
                return <div key={row.name} className="min-w-0">
                  {editing ? <>
                    <Label className="mb-1.5 block text-xs text-muted-foreground">{row.name_zh || row.local_field_label || row.name}</Label>
                    {row.values.length ? <SearchableSelect value={String(attributeValue(row) || "")} selectedLabel={translatedValue(row, attributeValue(row))} placeholder={`选择或输入${row.name_zh || row.name}`} allowCustom loadOptions={(query) => loadAspectOptions(row, query)} onValueChange={setValue} /> : <Input value={String(attributeValue(row) || "")} placeholder={`输入${row.name_zh || row.name}`} onChange={(event) => setValue(event.target.value)} />}
                  </> : <Field label={row.name_zh || row.local_field_label || row.name} value={translatedValue(row, attributeValue(row))} />}
                </div>
              })}
              {localAttributeFields.filter((item) => !mappedFields.has(item.key) && (editing || item.key !== "series")).map((item) => editing ? formField(item.label, item.key, `product-${item.key}`) : <Field key={item.key} label={item.label} value={product[item.productKey]} />)}
              {editing ? <>
                <div><Label htmlFor="product-condition" className="mb-1.5 block text-xs font-medium text-muted-foreground">成色</Label><FilterSelect id="product-condition" label="成色" value={form.conditionGrade} onValueChange={(value) => setForm((current) => ({ ...current, conditionGrade: value }))} className="w-full" options={[{ value: "", label: "选择成色" }, ...EBAY_CONDITION_OPTIONS.map((option) => ({ value: option.value, label: option.label }))]} /></div>
                {formField("瑕疵说明", "defects", "product-defects", { wide: true, multiline: true })}
              </> : null}
              {!editing && attributes.filter((item) => !catalogNames.has(item.label)).slice(0, 24).map((item, index) => <Field key={`${item.label}-${index}`} label={item.label} value={item.value} />)}
            </div>
          ) : aspectTab === "fen95" ? (
            editing ? (
              <div className="space-y-3 rounded-lg border bg-muted/20 p-3">
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <Label>95分属性</Label>
                  <span className="text-xs text-muted-foreground">挂售接口固定字段，不随类目变化；售价按挂售价格自动以 9 结尾</span>
                </div>
                <div className="grid gap-3 sm:grid-cols-2">
                  <Fen95PublicFieldItems values={fen95Public} onChange={setFen95Public} qualities={fen95Qualities} idPrefix="product-detail" />
                  {fen95Attributes.map((row) => <div key={row.id} className="min-w-0"><Label className="mb-1.5 block text-xs text-muted-foreground">{row.name}{row.is_required === 1 ? <span className="ml-0.5 text-red-500">*</span> : null}<span className="ml-1 text-[10px] font-normal">{row.property_type === 0 ? "销售属性" : "基础属性"}</span></Label>{row.value_options.length ? <SearchableSelect value={fen95PropertyValues[String(row.id)] ?? ""} placeholder={`选择或输入${row.name}`} allowCustom loadOptions={loadFen95PropertyOptions(row)} onValueChange={(value) => setFen95PropertyValues((current) => ({ ...current, [String(row.id)]: value }))} /> : <Input value={fen95PropertyValues[String(row.id)] ?? ""} placeholder={`输入${row.name}`} onChange={(event) => setFen95PropertyValues((current) => ({ ...current, [String(row.id)]: event.target.value }))} />}</div>)}
                  {fen95ExtraRows.map((row) => <div key={row.id} className="min-w-0"><Label className="mb-1.5 block text-xs text-muted-foreground">属性 {row.id}</Label><Input value={fen95PropertyValues[row.id] ?? ""} onChange={(event) => setFen95PropertyValues((current) => ({ ...current, [row.id]: event.target.value }))} /></div>)}
                </div>
                {fen95Attributes.length || fen95ExtraRows.length ? (
                  fen95Warning ? <p className="text-xs leading-5 text-amber-600">{fen95Warning}</p> : null
                ) : (
                  <p className={cn("text-xs leading-5", fen95Warning ? "text-amber-600" : "text-muted-foreground")}>{fen95Warning || "当前类目暂无 95分属性"}</p>
                )}
              </div>
            ) : (
              <div className="space-y-3">
                <dl className="grid gap-x-6 gap-y-4 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
                  {fen95SavedPublicEntries.map((item) => <Field key={`public-${item.label}`} label={item.label} value={item.value} />)}
                  {fen95Attributes.map((row) => <Field key={`attr-${row.id}`} label={row.name} value={fen95SavedProperties[String(row.id)] ?? ""} />)}
                  {fen95ExtraRows.map((row) => <Field key={`extra-${row.id}`} label={`属性 ${row.id}`} value={row.value} />)}
                </dl>
                {fen95Attributes.length || fen95ExtraRows.length ? (
                  fen95Warning ? <p className="text-xs leading-5 text-amber-600">{fen95Warning}</p> : null
                ) : (
                  <p className={cn("text-xs leading-5", fen95Warning ? "text-amber-600" : "text-muted-foreground")}>{fen95Warning || "当前类目暂无 95分属性"}</p>
                )}
              </div>
            )
          ) : (
            editing ? (
              <div className="grid gap-4 sm:grid-cols-2">
                <div className="space-y-1.5">
                  <Label>商品款式</Label>
                  <SearchableSelect
                    value={mpAttrs.seriesId}
                    selectedLabel={mpAttrs.seriesName || undefined}
                    disabled={!form.brandId}
                    placeholder={form.brandId ? "选择品牌关联的款式" : "请先选择品牌"}
                    loadOptions={async (query) => mpSeriesOptions.filter((item) => !query || item.name.includes(query)).map((item) => ({ value: item.id, label: item.name }))}
                    onValueChange={(value) => {
                      const selected = mpSeriesOptions.find((item) => item.id === value)
                      setMpAttrs((current) => ({ ...current, seriesId: value, seriesName: selected?.name || "" }))
                    }}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label>小程序类目</Label>
                  <SearchableSelect
                    value={mpAttrs.categoryId}
                    selectedLabel={mpAttrs.categoryName || undefined}
                    placeholder="选择小程序类目"
                    loadOptions={async (query) => mpCategoryOptions.filter((item) => !query || item.name.includes(query)).map((item) => ({ value: item.id, label: item.name }))}
                    onValueChange={(value) => {
                      const selected = mpCategoryOptions.find((item) => item.id === value)
                      setMpAttrs((current) => ({ ...current, categoryId: value, categoryName: selected?.name || "" }))
                    }}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label>成色等级</Label>
                  <FilterSelect label="成色等级" value={mpAttrs.condition} onValueChange={(value) => setMpAttrs((current) => ({ ...current, condition: value }))} className="w-full" options={[{ value: "", label: "选择成色等级" }, ...MP_CONDITIONS.map((value) => ({ value, label: value }))]} />
                </div>
                <div className="space-y-2 sm:col-span-2">
                  <Label>规格参数</Label>
                  <div className="flex flex-wrap gap-3">
                    {Array.from(new Set([...MP_PRESET_SPECS, ...mpAttrs.specs.map((item) => item.label)])).map((label) => (
                      <label key={label} className="flex items-center gap-1.5 text-sm">
                        <input type="checkbox" checked={mpAttrs.specs.some((item) => item.label === label)} onChange={(event) => setMpAttrs((current) => ({ ...current, specs: event.target.checked ? [...current.specs, { label, value: "" }] : current.specs.filter((item) => item.label !== label) }))} />
                        {label}
                      </label>
                    ))}
                  </div>
                  <div className="flex max-w-sm gap-2"><Input aria-label="自定义规格名称" value={mpNewSpec} maxLength={64} placeholder="添加自定义规格" onChange={(event) => setMpNewSpec(event.target.value)} /><Button type="button" variant="outline" onClick={() => { const label = mpNewSpec.trim(); if (label && mpAttrs.specs.length < 30 && !mpAttrs.specs.some((item) => item.label === label)) setMpAttrs((current) => ({ ...current, specs: [...current.specs, { label, value: "" }] })); setMpNewSpec("") }}>添加</Button></div>
                  <div className="grid gap-3 sm:grid-cols-2">
                    {mpAttrs.specs.map((item) => <div key={item.label} className="space-y-1"><Label>{item.label}</Label><Input value={item.value} maxLength={512} placeholder={`输入${item.label}`} onChange={(event) => setMpAttrs((current) => ({ ...current, specs: current.specs.map((row) => row.label === item.label ? { ...row, value: event.target.value } : row) }))} /></div>)}
                  </div>
                </div>
                <div className="space-y-1.5 sm:col-span-2"><Label>配件清单</Label><textarea className="w-full rounded-md border bg-background px-3 py-2 text-sm" rows={3} maxLength={1000} value={mpAttrs.accessories} onChange={(event) => setMpAttrs((current) => ({ ...current, accessories: event.target.value }))} /></div>
                <div className="space-y-1.5 sm:col-span-2"><Label>保养说明</Label><textarea className="w-full rounded-md border bg-background px-3 py-2 text-sm" rows={3} maxLength={1000} value={mpAttrs.careNote} onChange={(event) => setMpAttrs((current) => ({ ...current, careNote: event.target.value }))} /></div>
              </div>
            ) : (
              <dl className="grid gap-x-6 gap-y-4 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
                <Field label="商品款式" value={product.wechat_mp_series_name} />
                <Field label="小程序类目" value={product.wechat_mp_category_name} />
                <Field label="成色等级" value={product.wechat_mp_condition} />
                {(product.wechat_mp_specs ?? []).map((item) => <Field key={item.label} label={item.label} value={item.value} />)}
                <Field label="配件清单" value={product.accessories} />
                <Field label="保养说明" value={product.care_note} />
              </dl>
            )
          )}
        </Section>
        <Section title="价格与库存">
          <dl className="grid gap-4 sm:grid-cols-2">
            {editing ? <>{formField("参考价", "marketPrice", "product-market-price", { price: true })}{formField("到手价", "settlementPrice", "product-settlement-price", { price: true })}{formField("采购价", "costPrice", "product-cost-price", { price: true })}{formField("售价", "salePrice", "product-sale-price", { price: true })}</> : <>{showField("参考价", money(product.market_price))}{showField("到手价", money(product.settlement_price))}{showField("采购价", money(sku?.cost_price, sku?.currency))}{showField("售价", money(sku?.sale_price, sku?.currency))}</>}
            {showField("可售库存", product.stock?.available ?? 0)}{showField("在库 / 锁定", `${product.stock?.on_hand ?? 0} / ${product.stock?.reserved ?? 0}`)}
          </dl>
          {permissions.includes("menu.inventory") && <Link href={`/inventory?q=${encodeURIComponent(product.product_no)}`} className="mt-4 inline-flex text-sm text-primary hover:underline">查看库存记录</Link>}
        </Section>
        <Section title="商品描述与其他信息">
          <dl className="grid gap-4 sm:grid-cols-2">
            {editing ? formField("商品描述", "description", "product-description", { wide: true, multiline: true }) : <>{showField("商品描述", product.description, true)}{showField("瑕疵说明", product.defects, true)}</>}
            {showField("随附附件", product.accessories)}{showField("维修 / 处理记录", product.maintenance)}{showField("鉴定日期", product.inspected_at?.slice(0, 10))}{showField("鉴定详情", product.inspection_details)}
          </dl>
        </Section>
        <Section title="来源与记录">
          <dl className="grid gap-x-6 gap-y-4 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">{showField("来源", sourceNames[product.origin] || product.origin)}{showField("店铺", product.store)}{showField("SKU", product.source_sku || sku?.code)}{showField("平台 ID", product.platform_item_id)}{showField("挂售日期", product.release_date?.slice(0, 10))}{showField("售出日期", product.sold_at?.slice(0, 10))}{showField("录入日期", product.created_at?.slice(0, 10))}</dl>
          {product.source_url?.startsWith("https://") && <a href={product.source_url} target="_blank" rel="noopener noreferrer" className="mt-4 inline-flex items-center gap-1 text-sm text-primary hover:underline">查看平台原页面<ExternalLink className="size-3.5" /></a>}
        </Section>
    </div>
    {zoomed && photo && <div role="dialog" aria-modal="true" aria-label="放大商品图片" className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-5" onClick={() => setZoomed(false)}><button type="button" aria-label="关闭大图" onClick={() => setZoomed(false)} className="absolute right-5 top-5 rounded-full bg-white p-2 text-black"><X className="size-5" /></button><Image src={photo} alt={product.title} width={1200} height={1200} unoptimized className="max-h-[90vh] w-auto max-w-full object-contain" /></div>}
  </div>
}
