"use client"

import Link from "next/link"
import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { ImagePlus, Loader2, PackageCheck, PackageSearch, Plus, Search, Sparkles, Trash2 } from "lucide-react"
import { toast } from "sonner"

import { BrandSearchSelect } from "@/components/layout/brand-search-select"
import { BAG_CATEGORY_ROOT_CODE, CategorySearchSelect } from "@/components/layout/category-search-select"
import { useConfirm } from "@/components/layout/confirm-provider"
import { emptyFen95PublicValues, Fen95PublicFieldItems, fen95PublicFromApi, fen95PublicPayload, type Fen95PublicApi, type Fen95PublicValues, type Fen95QualityOption } from "@/components/layout/fen95-public-fields"
import { EBAY_CONDITION_OPTIONS, ENTRY_TEXTAREA_CLASS, conditionLabel, resolveConditionOption } from "@/components/layout/product-entry-ui"
import { ProductThumbnail } from "@/components/layout/product-workspace"
import { usePermissions } from "@/components/layout/permissions-context"
import { Button } from "@/components/ui/button"
import { FilterSelect, toolbarFieldClass } from "@/components/ui/filter-select"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { SearchableSelect, type SearchableSelectOption } from "@/components/ui/searchable-select"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { DatePicker } from "@/components/ui/date-picker"
import { api, apiForm } from "@/lib/api"
import { cn } from "@/lib/utils"

type ProcurementStatus = "draft" | "ordered" | "received" | "cancelled"

type WechatMpSpecItem = { label: string; value: string }

type ProductDetail = {
  title: string
  brand_id: number | null
  category_id: number | null
  series: string | null
  article_no: string | null
  model_name: string | null
  color: string | null
  material: string | null
  specification: string | null
  condition_grade: string | null
  defects: string | unknown
  description: string | unknown
  sale_price: string | null
  ebay_aspects?: Record<string, string[] | string>
  /** 已保存的 95分类目属性值：键为 95分属性 id */
  fen95_properties?: Record<string, string>
  /** 已保存的 95分公共属性（成色/尺码/配件/货号等） */
  fen95_public?: Fen95PublicApi
  /** 已保存的小程序属性（成色/配件/保养说明） */
  accessories?: string | null
  care_note?: string | null
  /** 已保存的小程序商品款式（小程序品牌款式库 id / 名称） */
  wechat_mp_series_id?: string | null
  wechat_mp_series_name?: string | null
  /** 已保存的小程序类目（小程序分类 id / 名称路径） */
  wechat_mp_category_id?: string | null
  wechat_mp_category_name?: string | null
  /** 已保存的小程序成色等级（9.8 / 9.5 / 9.0 / 8.5） */
  wechat_mp_condition?: string | null
  /** 已保存的小程序规格参数（[{label, value}]，按顺序展示） */
  wechat_mp_specs?: WechatMpSpecItem[] | null
  images?: { id: number; is_primary: boolean; url?: string | null }[]
  detail_images?: { url: string; label: string }[]
}

type ProcurementRow = {
  id: number
  procurement_no: string
  product_id: number
  product_no: string
  product_title: string
  has_image: boolean
  image_url: string | null
  category_name: string | null
  brand_name: string | null
  series: string | null
  color: string | null
  material: string | null
  specification: string | null
  condition_grade: string | null
  sale_price: string | null
  sku_id: number | null
  sku_code: string | null
  supplier_id: number | null
  supplier_name: string
  supplier_contact: string | null
  quantity: number
  unit_cost: string
  total_cost: string
  currency: string
  status: ProcurementStatus
  status_label: string
  warehouse_name: string | null
  expected_at: string | null
  received_at: string | null
  remark: string | null
  created_at: string | null
}

type ProcurementSummary = {
  total: number
  draft: number
  ordered: number
  received: number
  cancelled: number
  ordered_amount: string
  received_amount: string
}

type ProcurementList = {
  items: ProcurementRow[]
  total: number
  page: number
  page_size: number
  summary: ProcurementSummary
}

type ProductOption = {
  id: number
  product_no: string
  title: string
  sku_id: number
  sku_code: string
  cost_price: string
  currency: string
}

type SupplierOption = {
  id: number
  name: string
  contact: string | null
  phone: string | null
}

type EditableStatus = "draft" | "ordered"
type DetailImage = {
  key: string
  file: File
  url: string
  remoteKey: string | null
  uploading: boolean
  uploadError: boolean
}
type UploadedImage = { key: string; url: string | null; mime: string; size: number }
type ExistingImage = { id: number; url: string | null; isPrimary: boolean }

type DefectCheck = { item: string; status: string; detail: string | null }

type ProductProfile = {
  brand: string | null
  category: string | null
  series: string | null
  model_name: string | null
  article_no: string | null
  color: string | null
  secondary_color: string | null
  material: string | null
  pattern: string | null
  style: string | null
  structure: string | null
  size_mark: string | null
  brand_features: string | null
  condition_grade: string | null
  defects: string | null
  description: string | null
  defect_checks: DefectCheck[] | null
  /** 类目动态属性的值（本地字段未覆盖的 eBay 属性），上架时直接复用 */
  ebay_aspects?: Record<string, string>
}

type RecognitionField = { code: string; suggested_value: string | null }

/** 95分 叶子类目属性（获取类目属性接口返回） */
type Fen95Attribute = {
  id: number
  name: string
  /** 0: 销售属性，1: 基础属性 */
  property_type: number
  value_options: string[]
  is_required: number
}

type Fen95Attributes = {
  child_category_id: number | null
  list: Fen95Attribute[]
  /** 当前类目业务线的成色候选（quality 下拉） */
  qualities?: Fen95QualityOption[]
  warning: string | null
}
type RecognitionPayload = {
  provider_mode: string
  error: string | null
  fields: RecognitionField[]
  defects: DefectCheck[]
  /** 类目动态属性的识别值：键为 eBay 属性名 */
  extra_aspects?: Record<string, string>
}

type ProductDraft = {
  categoryId: string
  brandId: string
  series: string
  articleNo: string
  modelName: string
  color: string
  material: string
  specification: string
  conditionGrade: string
  defects: string
  description: string
  salePrice: string
}

const emptyProductDraft = (): ProductDraft => ({
  categoryId: "",
  brandId: "",
  series: "",
  articleNo: "",
  modelName: "",
  color: "",
  material: "",
  specification: "",
  conditionGrade: "",
  defects: "",
  description: "",
  salePrice: "",
})

/** 小程序商城后台的成色等级（Rank）选项 */
const WECHAT_MP_CONDITION_OPTIONS = ["9.8", "9.5", "9.0", "8.5"] as const
/** 小程序商品款式未选时的默认选项（不关联款式） */
const MP_SERIES_NONE_LABEL = "暂不关联款式"
/** 小程序商城后台预置的规格参数项 */
const WECHAT_MP_PRESET_SPECS = ["颜色", "材质", "尺寸", "序列号", "生产年份"] as const

/** 小程序挂售固定属性（保存时写入 product.attributes，供同步接口读取） */
type WechatMpAttributeValues = {
  /** 小程序成色等级（挂售时直接作为 condition 下发） */
  condition: string
  /** 小程序规格参数（勾选并填写的规格，挂售时作为 specs 下发） */
  specs: WechatMpSpecItem[]
  accessories: string
  careNote: string
  /** 小程序品牌款式库 id / 名称（挂售时下发 seriesId） */
  seriesId: string
  seriesName: string
  /** 小程序分类 id / 路径名（挂售时下发 categoryId，留空按类目名自动匹配） */
  categoryId: string
  categoryName: string
}

const emptyWechatMpAttributes = (): WechatMpAttributeValues => ({
  condition: "",
  specs: [],
  accessories: "",
  careNote: "",
  seriesId: "",
  seriesName: "",
  categoryId: "",
  categoryName: "",
})

/** 品牌关联的小程序款式库（来自小程序开放接口） */
type MiniprogramSeriesResult = {
  brand_id: number
  miniprogram_brand: { id: string; name: string } | null
  list: { id: string; name: string }[]
  warning: string
}

type AttributeEbayLink = {
  aspect_name: string
  aspect_name_zh: string
  usage: string
  required: boolean
  mode: string
  value_count: number
  raw: string
  values: { value: string; value_zh: string }[]
  sample_values: { value: string; value_zh: string }[]
  matched: { value: string; value_zh: string; match: string } | null
}

type AttributeFieldLink = {
  field: string
  ebay: AttributeEbayLink | null
}

type CatalogAttributeRow = {
  name: string
  name_zh: string
  usage: string
  required: boolean
  mode: string
  value_count: number
  values: { value: string; value_zh: string }[]
  sample_values: { value: string; value_zh: string }[]
  local_field: string | null
  local_field_label: string
}

type CatalogAttributes = {
  marketplace_id: string
  ebay_category_id: string
  ebay_category_note: string
  fields: AttributeFieldLink[]
  attributes: CatalogAttributeRow[]
}

// AI 识别成色等级 S/A/B/C/D → eBay Condition 枚举
const recognitionConditionToEntry: Record<string, string> = {
  S: "NEW",
  A: "LIKE_NEW",
  B: "USED_VERY_GOOD",
  C: "USED_GOOD",
  D: "USED_ACCEPTABLE",
}

function recognitionCondition(value: string | null) {
  if (!value) return ""
  return recognitionConditionToEntry[value.toUpperCase()] || resolveConditionOption(value)
}

function entryCondition(value: string | null) {
  return resolveConditionOption(value)
}

// 品牌字典名称为「英文|中文」组合，识别结果多为单一写法，后端按别名段解析
async function findBrandId(name: string | null) {
  if (!name) return ""
  const params = new URLSearchParams({ name })
  const response = await api<{ id: number | null }>(`/brands/resolve?${params}`)
  if (response.code !== 0 || !response.data?.id) return ""
  return String(response.data.id)
}

async function findCategoryId(hints: Array<string | null>) {
  const response = await api<{ items: { id: number; name: string }[] }>("/categories?limit=500")
  if (response.code !== 0 || !response.data) return ""
  const items = response.data.items.filter((item) => item.name.trim())
  const primary = (hints[0] || "").trim().toLowerCase()
  const exact = items.find((item) => item.name.trim().toLowerCase() === primary)
  if (exact) return String(exact.id)
  const haystack = hints.filter((item): item is string => Boolean(item && item.trim())).join(" ").toLowerCase()
  const contained = items.filter((item) => haystack.includes(item.name.trim().toLowerCase()))
  contained.sort((left, right) => right.name.length - left.name.length)
  return contained[0] ? String(contained[0].id) : ""
}

function FieldPlatformHint({ link }: { link?: AttributeFieldLink }) {
  if (!link) return null
  const ebay = link.ebay
  const usageText =
    ebay?.usage === "REQUIRED"
      ? " · 必填"
      : ebay?.usage === "RECOMMENDED"
        ? " · 推荐"
        : ebay?.usage === "LISTING"
          ? " · 挂售字段"
          : ""
  return (
    <p className="text-xs leading-5 text-muted-foreground">
      {ebay ? (
        <span>
          eBay {ebay.aspect_name}
          {ebay.aspect_name_zh ? `（${ebay.aspect_name_zh}）` : ""}
          {usageText}
          {ebay.matched ? (
            <span className="text-emerald-600">
              ：{ebay.matched.value}
              {ebay.matched.value_zh ? `（${ebay.matched.value_zh}）` : ""}
            </span>
          ) : ebay.raw && (ebay.values?.length ?? 0) > 0 ? (
            <span className="text-amber-600">
              ：当前值不在可选值内（如 {ebay.sample_values.slice(0, 3).map((item) => item.value).join(" / ")}）
            </span>
          ) : ebay.sample_values.length ? (
            <span>
              ：{ebay.sample_values.slice(0, 4).map((item) => item.value).join(" / ")}
              {ebay.value_count > 4 ? " …" : ""}
            </span>
          ) : null}
        </span>
      ) : (
        <span>eBay：该类目无对应属性</span>
      )}
    </p>
  )
}

type LocalAspectField = {
  field: "series" | "articleNo" | "modelName" | "color" | "material" | "specification"
  label: string
  id: string
  placeholder: string
  wide?: boolean
}

// 本地商品资料字段：类目属性未映射时作为补充项展示（值仍会写回商品资料）
const LOCAL_ASPECT_FIELDS: LocalAspectField[] = [
  { field: "series", label: "系列", id: "procurement-series", placeholder: "例如：Neverfull" },
  { field: "articleNo", label: "货号", id: "procurement-article", placeholder: "吊牌或包身可见编号" },
  { field: "modelName", label: "型号", id: "procurement-model", placeholder: "例如：M41177" },
  { field: "color", label: "颜色", id: "procurement-color", placeholder: "例如：老花 / 黑色" },
  { field: "material", label: "材质", id: "procurement-material", placeholder: "例如：涂层帆布" },
  { field: "specification", label: "规格", id: "procurement-spec", placeholder: "尺寸、容量等可见规格", wide: true },
]

function AspectValueHint({ row, value }: { row: CatalogAttributeRow; value: string }) {
  const usageText = row.required || row.usage === "REQUIRED" ? " · 必填" : row.usage === "RECOMMENDED" ? " · 推荐" : ""
  const text = value.trim()
  const exact = text
    ? row.values.find(
        (item) => item.value.toLowerCase() === text.toLowerCase() || (Boolean(item.value_zh) && item.value_zh === text),
      )
    : undefined
  return (
    <p className="text-xs leading-5 text-muted-foreground">
      <span>
        eBay {row.name}
        {row.name_zh && row.name_zh !== row.name ? `（${row.name_zh}）` : ""}
        {usageText}
        {exact ? (
          <span className="text-emerald-600">
            ：{exact.value}
            {exact.value_zh ? `（${exact.value_zh}）` : ""}
          </span>
        ) : text && row.values.length ? (
          <span className="text-amber-600">
            ：当前值不在可选值内（如 {row.sample_values.slice(0, 3).map((item) => item.value).join(" / ")}）
          </span>
        ) : row.sample_values.length ? (
          <span>
            ：{row.sample_values.slice(0, 4).map((item) => item.value).join(" / ")}
            {row.value_count > 4 ? " …" : ""}
          </span>
        ) : (
          <span>：自由填写</span>
        )}
      </span>
    </p>
  )
}

type BatchLine = {
  key: string
  productId: string
  productLabel: string
  title: string
  quantity: string
  unitCost: string
  imageFile: File | null
  imagePreview: string
  imageKey: string | null
  uploading: boolean
  uploadError: boolean
  recognizing: boolean
  summary: string
  profile: ProductProfile | null
}

type BatchHeader = {
  categoryId: string
  supplierId: string
  supplierLabel: string
  supplierContact: string
  currency: string
  expectedAt: string
  remark: string
  status: EditableStatus
}

type FormState = {
  productId: string
  productLabel: string
  supplierId: string
  supplierLabel: string
  supplierContact: string
  quantity: string
  unitCost: string
  currency: string
  expectedAt: string
  remark: string
  status: EditableStatus
}

const PAGE_SIZE = 20
const emptyForm: FormState = {
  productId: "",
  productLabel: "",
  supplierId: "",
  supplierLabel: "",
  supplierContact: "",
  quantity: "1",
  unitCost: "0",
  currency: "CNY",
  expectedAt: "",
  remark: "",
  status: "ordered",
}
const emptyProfile = (): ProductProfile => ({
  brand: null,
  category: null,
  series: null,
  model_name: null,
  article_no: null,
  color: null,
  secondary_color: null,
  material: null,
  pattern: null,
  style: null,
  structure: null,
  size_mark: null,
  brand_features: null,
  condition_grade: null,
  defects: null,
  description: null,
  defect_checks: null,
})

function visibleSpecification(profile: ProductProfile) {
  // 结构描述不是尺寸，规格只取图片中明确可见的短尺寸标识（如 25cm、30 x 20 cm）
  const mark = profile.size_mark?.trim() ?? ""
  if (!mark || mark.length > 40) return ""
  if (/[，。；、]/.test(mark)) return ""
  return mark
}

function knownText(value: unknown) {
  if (value == null) return null
  const text = String(value).trim()
  if (!text || text.toUpperCase() === "UNKNOWN") return null
  return text
}

function profileFromFields(fields: RecognitionField[], defects: DefectCheck[] | null) {
  const values = new Map(fields.map((field) => [field.code, field.suggested_value]))
  const profile = emptyProfile()
  const textCodes = Object.keys(profile).filter((code) => code !== "defect_checks" && code !== "ebay_aspects") as Exclude<keyof ProductProfile, "defect_checks" | "ebay_aspects">[]
  for (const code of textCodes) {
    profile[code] = knownText(values.get(code))
  }
  profile.defect_checks = defects
  const title = knownText(values.get("title"))
  const summary = [
    profile.brand,
    profile.category,
    profile.series,
    profile.color,
    profile.material,
    profile.condition_grade ? conditionLabel(profile.condition_grade) : null,
  ]
    .filter((item): item is string => Boolean(item))
    .join(" · ")
  return { title, profile, summary }
}

type RecognitionAspectInput = {
  name: string
  name_zh?: string
  local_field?: string | null
  values?: { value: string; value_zh?: string }[]
}

async function recognizeProductImage(
  input: File | File[],
  aspects: RecognitionAspectInput[] = [],
) {
  const formData = new FormData()
  for (const file of (Array.isArray(input) ? input : [input]).slice(0, 8)) formData.append("images", file)
  // 当前类目的动态属性随图一起提交，模型按属性名返回 extra_aspects
  if (aspects.length) formData.append("aspects", JSON.stringify(aspects.slice(0, 100)))
  const response = await apiForm<RecognitionPayload>("/ai/product-recognition", formData)
  if (response.code !== 0 || !response.data) {
    throw new Error(response.message || "识别失败")
  }
  return {
    ...profileFromFields(response.data.fields, response.data.defects || null),
    error: response.data.error,
    mode: response.data.provider_mode,
    extraAspects: response.data.extra_aspects ?? {},
  }
}

// 先上传拿对象键，采购单提交时只带 image_key / image_keys，不再把图片挂在提交请求里
async function uploadImageFile(file: File) {
  const formData = new FormData()
  formData.append("image", file)
  const response = await apiForm<UploadedImage>("/media/images", formData)
  if (response.code !== 0 || !response.data) {
    throw new Error(response.message || "图片上传失败")
  }
  return response.data
}

// 移除已选图片时清理远端草稿；已挂到商品上的引用由后端跳过删除
async function deleteDraftImage(key: string | null) {
  if (!key) return
  try {
    await api<{ deleted: boolean }>("/media/images", { method: "DELETE", body: JSON.stringify({ key }) })
  } catch {
    // 草稿清理失败不影响使用
  }
}

function newBatchLine(file?: File): BatchLine {
  const stem = file ? file.name.replace(/\.[^.]+$/, "").trim() : ""
  return {
    key: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
    productId: "",
    productLabel: "",
    title: stem,
    quantity: "1",
    unitCost: "0",
    imageFile: file ?? null,
    imagePreview: file ? URL.createObjectURL(file) : "",
    imageKey: null,
    uploading: Boolean(file),
    uploadError: false,
    recognizing: Boolean(file),
    summary: "",
    profile: null,
  }
}

function releaseBatchLines(lines: BatchLine[]) {
  for (const line of lines) {
    if (line.imagePreview) URL.revokeObjectURL(line.imagePreview)
    void deleteDraftImage(line.imageKey)
  }
}

const emptyBatchHeader: BatchHeader = {
  categoryId: "",
  supplierId: "",
  supplierLabel: "",
  supplierContact: "",
  currency: "CNY",
  expectedAt: "",
  remark: "",
  status: "ordered",
}

const statusLabel: Record<string, string> = {
  draft: "草稿",
  ordered: "采购中",
  received: "已入库",
  cancelled: "已取消",
}
const statusStyles: Record<string, string> = {
  draft: "border-muted bg-muted/40 text-muted-foreground",
  ordered: "border-amber-200/80 bg-amber-50 text-amber-800 dark:border-amber-900/50 dark:bg-amber-950/40 dark:text-amber-200",
  received: "border-emerald-200/80 bg-emerald-50 text-emerald-800 dark:border-emerald-900/50 dark:bg-emerald-950/40 dark:text-emerald-200",
  cancelled: "border-red-200/80 bg-red-50 text-red-700 dark:border-red-900/50 dark:bg-red-950/40 dark:text-red-200",
}

function money(amount: string | number | null, currency: string) {
  const value = Number(amount)
  if (!Number.isFinite(value)) return "—"
  return `${currency || "CNY"} ${value.toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

function day(value: string | null) {
  return value?.slice(0, 10) || "—"
}

function textCell(value: string | null | undefined) {
  const text = value?.trim()
  if (!text) return <span className="text-muted-foreground">—</span>
  return <span className="whitespace-nowrap">{text}</span>
}

function StatusBadge({ status }: { status: ProcurementStatus }) {
  return (
    <span className={cn("inline-flex items-center rounded-full border px-2 py-0.5 text-xs font-medium", statusStyles[status] ?? statusStyles.draft)}>
      {statusLabel[status] ?? status}
    </span>
  )
}

export function ProcurementWorkspace() {
  const procurementDialogTitleRef = useRef<HTMLHeadingElement>(null)
  const batchDialogTitleRef = useRef<HTMLHeadingElement>(null)
  const permissions = usePermissions()
  const confirm = useConfirm()
  const canCreate = permissions.includes("procurement.create")
  const canUpdate = permissions.includes("procurement.update")
  const canReceive = permissions.includes("procurement.receive")
  const canCancel = permissions.includes("procurement.cancel")

  const [query, setQuery] = useState("")
  const [status, setStatus] = useState("all")
  const [page, setPage] = useState(1)
  const [data, setData] = useState<ProcurementList | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")
  const [actingId, setActingId] = useState<number | null>(null)
  const [dialogOpen, setDialogOpen] = useState(false)
  const [editing, setEditing] = useState<ProcurementRow | null>(null)
  const [editProductLoaded, setEditProductLoaded] = useState(false)
  const [saving, setSaving] = useState(false)
  const [form, setForm] = useState<FormState>({ ...emptyForm })
  const [createImage, setCreateImage] = useState<File | null>(null)
  const [createPreview, setCreatePreview] = useState("")
  const [createImageKey, setCreateImageKey] = useState<string | null>(null)
  const [createUploading, setCreateUploading] = useState(false)
  const [createUploadError, setCreateUploadError] = useState(false)
  const [detailImages, setDetailImages] = useState<DetailImage[]>([])
  const [primaryDragOver, setPrimaryDragOver] = useState(false)
  const [editExistingImageCount, setEditExistingImageCount] = useState(0)
  const [existingImages, setExistingImages] = useState<ExistingImage[]>([])
  const [removedImageIds, setRemovedImageIds] = useState<number[]>([])
  // 已有主图被删除后不再展示旧缩略图（保存采购单时才真正删除）
  const [primaryRemoved, setPrimaryRemoved] = useState(false)
  const [createTitle, setCreateTitle] = useState("")
  const [productDraft, setProductDraft] = useState<ProductDraft>(emptyProductDraft())
  const [createProfile, setCreateProfile] = useState<ProductProfile | null>(null)
  const [createSummary, setCreateSummary] = useState("")
  const [recognizingImage, setRecognizingImage] = useState(false)
  const [recognizeSource, setRecognizeSource] = useState<"primary" | "detail" | null>(null)
  const [batchOpen, setBatchOpen] = useState(false)
  const [batchSaving, setBatchSaving] = useState(false)
  const [batchHeader, setBatchHeader] = useState<BatchHeader>({ ...emptyBatchHeader })
  const [batchLines, setBatchLines] = useState<BatchLine[]>([])
  const productCache = useRef(new Map<string, ProductOption>())
  const supplierCache = useRef(new Map<string, SupplierOption>())
  const primaryUploadSeq = useRef(0)
  const recognitionSeq = useRef(0)
  const recognitionTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const [attributeFields, setAttributeFields] = useState<Record<string, AttributeFieldLink>>({})
  const [attributeNote, setAttributeNote] = useState("")
  const [catalogAttributes, setCatalogAttributes] = useState<CatalogAttributeRow[]>([])
  // 本地字段未覆盖的类目属性值（按 eBay 属性名存储，上架时写入 aspects）
  const [extraAspectValues, setExtraAspectValues] = useState<Record<string, string>>({})
  // 95分类目属性（销售/基础属性）及其录入值，保存时写入 fen95_publish.properties
  const [fen95Attributes, setFen95Attributes] = useState<Fen95Attribute[]>([])
  const [fen95PropertyValues, setFen95PropertyValues] = useState<Record<string, string>>({})
  // 95分公共属性（不随类目变化）与当前类目业务线的成色候选
  const [fen95Public, setFen95Public] = useState<Fen95PublicValues>(emptyFen95PublicValues)
  const [fen95Qualities, setFen95Qualities] = useState<Fen95QualityOption[]>([])
  const [fen95Warning, setFen95Warning] = useState("")
  const fen95SeqRef = useRef(0)
  // 商品属性区平台页签：eBay 动态属性、95分属性与小程序属性分开展示
  const [aspectTab, setAspectTab] = useState<"ebay" | "fen95" | "wechat_mp">("ebay")
  // 小程序挂售固定属性（成色/配件/保养说明/商品款式）
  const [wechatMpAttrs, setWechatMpAttrs] = useState<WechatMpAttributeValues>(emptyWechatMpAttributes)
  // 小程序规格参数：自定义规格名称输入框展开状态与输入值
  const [mpCustomSpecOpen, setMpCustomSpecOpen] = useState(false)
  const [mpCustomSpecName, setMpCustomSpecName] = useState("")
  // 当前品牌关联的小程序款式库（商品款式选项从品牌带出）
  const [mpSeries, setMpSeries] = useState<MiniprogramSeriesResult | null>(null)
  const [mpSeriesLoading, setMpSeriesLoading] = useState(false)
  const mpSeriesSeqRef = useRef(0)
  const attributeSeqRef = useRef(0)
  // 属性值补译的触发时间：同一属性 60 秒内最多触发一次，避免反复展开下拉堆积翻译请求
  const aspectTranslateAt = useRef(new Map<string, number>())

  // 属性字段的可搜索候选：值来自类目关联出的 eBay 属性（含中文对照），最多展示 50 条
  const aspectValueLoaders = useMemo<Record<string, (query: string) => Promise<SearchableSelectOption[]>>>(() => {
    const build = (field: string) => async (query: string) => {
      const link = attributeFields[field]?.ebay
      if (!link) return []
      const text = query.trim()
      const lowered = text.toLowerCase()
      const matched = text
        ? link.values.filter(
            (item) => item.value.toLowerCase().includes(lowered) || (item.value_zh || "").includes(text),
          )
        : link.values
      return matched.slice(0, 50).map((item) => ({
        value: item.value,
        label: item.value_zh ? `${item.value_zh}（${item.value}）` : item.value,
      }))
    }
    return {
      series: build("series"),
      articleNo: build("articleNo"),
      modelName: build("modelName"),
      color: build("color"),
      material: build("material"),
      specification: build("specification"),
    }
  }, [attributeFields])

  // 展开属性下拉时按需补译该属性：下拉先用已有数据秒开，翻译在后台进行，完成后原地刷新；
  // 后端单批最多 30 个值，长列表（如外部颜色 500+ 个值）随多次展开逐步补齐中文
  const dynamicAspectLoaders = useMemo<Record<string, (query: string) => Promise<SearchableSelectOption[]>>>(() => {
    const loaders: Record<string, (query: string) => Promise<SearchableSelectOption[]>> = {}
    for (const row of catalogAttributes) {
      loaders[row.name] = async (query: string) => {
        const values = row.values
        const key = `${productDraft.categoryId}:${row.name}`
        const missingZh = !row.name_zh || values.some((item) => !item.value_zh)
        const lastAt = aspectTranslateAt.current.get(key) ?? 0
        if (productDraft.categoryId && missingZh && Date.now() - lastAt > 60_000) {
          aspectTranslateAt.current.set(key, Date.now())
          void (async () => {
            try {
              const params = new URLSearchParams({ category_id: productDraft.categoryId, translate_aspect: row.name })
              const result = await api<CatalogAttributes>(`/procurements/catalog-attributes?${params}`)
              if (result.code === 0 && result.data) {
                const translated = result.data.attributes.find((item) => item.name === row.name)
                if (translated) {
                  setCatalogAttributes((current) => current.map((item) => (item.name === row.name ? translated : item)))
                }
              }
            } catch { /* 翻译服务不可用时保留英文原值 */ }
          })()
        }
        const text = query.trim()
        const lowered = text.toLowerCase()
        const matched = text
          ? values.filter(
              (item) => item.value.toLowerCase().includes(lowered) || (item.value_zh || "").includes(text),
            )
          : values
        return matched.slice(0, 50).map((item) => ({
          value: item.value,
          label: item.value_zh ? `${item.value_zh}（${item.value}）` : item.value,
        }))
      }
    }
    return loaders
  }, [catalogAttributes, productDraft.categoryId])

  // 95分属性的候选值 loader：候选项直接来自属性定义的 value_options，不受 eBay 翻译影响
  const fen95Loaders = useMemo<Record<string, (query: string) => Promise<SearchableSelectOption[]>>>(() => {
    const loaders: Record<string, (query: string) => Promise<SearchableSelectOption[]>> = {}
    for (const row of fen95Attributes.slice(0, 30)) {
      const options = row.value_options
      loaders[String(row.id)] = async (query: string) => {
        const text = query.trim()
        return options
          .filter((option) => !text || option.includes(text))
          .slice(0, 50)
          .map((option) => ({ value: option, label: option }))
      }
    }
    return loaders
  }, [fen95Attributes])

  // 小程序商品款式候选：选项来自当前品牌关联的小程序品牌款式库
  const mpSeriesOptions = useMemo(() => mpSeries?.list ?? [], [mpSeries])
  const mpSeriesLoader = useCallback(
    async (query: string): Promise<SearchableSelectOption[]> => {
      const text = query.trim().toLowerCase()
      const items = mpSeriesOptions
        .filter((item) => !text || item.name.toLowerCase().includes(text) || item.id.toLowerCase().includes(text))
        .slice(0, 50)
        .map((item) => ({ value: item.id, label: item.name }))
      // 未搜索或搜索命中时始终提供空值选项「暂不关联款式」
      if (!text || MP_SERIES_NONE_LABEL.includes(text)) {
        return [{ value: "", label: MP_SERIES_NONE_LABEL }, ...items]
      }
      return items
    },
    [mpSeriesOptions],
  )

  // 小程序规格参数选项：预置规格 + 已添加的自定义规格
  const mpSpecLabels = useMemo(() => {
    const labels: string[] = [...WECHAT_MP_PRESET_SPECS]
    for (const item of wechatMpAttrs.specs) {
      if (!labels.includes(item.label)) labels.push(item.label)
    }
    return labels
  }, [wechatMpAttrs.specs])

  // 类目属性尚未映射的本地商品资料字段（作为补充项展示）
  const leftoverLocalFields = useMemo(() => {
    const mapped = new Set(catalogAttributes.map((row) => row.local_field).filter((field): field is string => Boolean(field)))
    return LOCAL_ASPECT_FIELDS.filter((meta) => !mapped.has(meta.field))
  }, [catalogAttributes])

  const load = useCallback(async () => {
    setLoading(true)
    const params = new URLSearchParams({ page: String(page), status })
    if (query.trim()) params.set("q", query.trim())
    try {
      const result = await api<ProcurementList>(`/procurements?${params}`)
      if (result.code !== 0) {
        setError(result.message)
        return
      }
      setData(result.data)
      setError("")
    } catch {
      setError("无法加载采购单，请检查服务连接。")
    } finally {
      setLoading(false)
    }
  }, [page, query, status])

  useEffect(() => {
    const timer = window.setTimeout(() => void load(), query ? 300 : 0)
    return () => window.clearTimeout(timer)
  }, [load, query])

  useEffect(() => {
    if (!data) return
    const pages = Math.max(1, Math.ceil(data.total / (data.page_size || PAGE_SIZE)))
    if (page > pages) queueMicrotask(() => setPage(pages))
  }, [data, page])

  // 类目变化（含关联成功后）按当前字段值刷新「字段 → eBay 属性 / 95分 字段」提示（400ms 去抖）
  useEffect(() => {
    if (!dialogOpen || !productDraft.categoryId) {
      return
    }
    const params = new URLSearchParams({ category_id: productDraft.categoryId })
    if (productDraft.series.trim()) params.set("series", productDraft.series.trim())
    if (productDraft.articleNo.trim()) params.set("article_no", productDraft.articleNo.trim())
    if (productDraft.modelName.trim()) params.set("model", productDraft.modelName.trim())
    if (productDraft.color.trim()) params.set("color", productDraft.color.trim())
    if (productDraft.material.trim()) params.set("material", productDraft.material.trim())
    if (productDraft.specification.trim()) params.set("specification", productDraft.specification.trim())
    if (productDraft.conditionGrade) params.set("condition", productDraft.conditionGrade)
    const seq = attributeSeqRef.current + 1
    attributeSeqRef.current = seq
    const timer = window.setTimeout(() => {
      void api<CatalogAttributes>(`/procurements/catalog-attributes?${params}`)
        .then((result) => {
          if (attributeSeqRef.current !== seq) return
          if (result.code !== 0) return
          const next: Record<string, AttributeFieldLink> = {}
          for (const row of result.data.fields) next[row.field] = row
          setAttributeFields(next)
          setAttributeNote(result.data.ebay_category_note || "")
          setCatalogAttributes(result.data.attributes ?? [])
        })
        .catch(() => {})
    }, 400)
    return () => window.clearTimeout(timer)
  }, [
    dialogOpen,
    productDraft.categoryId,
    productDraft.series,
    productDraft.articleNo,
    productDraft.modelName,
    productDraft.color,
    productDraft.material,
    productDraft.specification,
    productDraft.conditionGrade,
  ])

  // 类目变化时加载 95分类目属性（销售/基础属性），供采购表单录入并在挂售时默认带出
  useEffect(() => {
    if (!dialogOpen || !productDraft.categoryId) {
      setFen95Attributes([])
      setFen95Warning("")
      setFen95Qualities([])
      return
    }
    const seq = fen95SeqRef.current + 1
    fen95SeqRef.current = seq
    const timer = window.setTimeout(() => {
      void api<Fen95Attributes>(`/procurements/fen95-attributes?category_id=${encodeURIComponent(productDraft.categoryId)}`)
        .then((result) => {
          if (fen95SeqRef.current !== seq) return
          if (result.code !== 0 || !result.data) return
          setFen95Attributes(result.data.list ?? [])
          setFen95Warning(result.data.warning || "")
          setFen95Qualities(result.data.qualities ?? [])
        })
        .catch(() => {})
    }, 400)
    return () => window.clearTimeout(timer)
  }, [dialogOpen, productDraft.categoryId])

  // 品牌变化时加载品牌关联的小程序款式库，供「小程序」页签选择商品款式
  useEffect(() => {
    const seq = mpSeriesSeqRef.current + 1
    mpSeriesSeqRef.current = seq
    const brandId = dialogOpen ? productDraft.brandId : ""
    const timer = window.setTimeout(() => {
      if (mpSeriesSeqRef.current !== seq) return
      if (!brandId) {
        setMpSeries(null)
        setMpSeriesLoading(false)
        return
      }
      setMpSeriesLoading(true)
      void api<MiniprogramSeriesResult>(`/procurements/miniprogram-series?brand_id=${encodeURIComponent(brandId)}`)
        .then((result) => {
          if (mpSeriesSeqRef.current !== seq) return
          setMpSeries(result.code === 0 && result.data ? result.data : null)
        })
        .catch(() => {
          if (mpSeriesSeqRef.current === seq) setMpSeries(null)
        })
        .finally(() => {
          if (mpSeriesSeqRef.current === seq) setMpSeriesLoading(false)
        })
    }, brandId ? 250 : 0)
    return () => window.clearTimeout(timer)
  }, [dialogOpen, productDraft.brandId])

  const loadProductOptions = useCallback(async (search: string) => {
    const params = new URLSearchParams()
    if (search.trim()) params.set("q", search.trim())
    try {
      const result = await api<{ items: ProductOption[] }>(`/procurements/product-options?${params}`)
      if (result.code !== 0) return []
      return result.data.items.map((item) => {
        productCache.current.set(String(item.id), item)
        return {
          value: String(item.id),
          label: item.title,
          hint: `${item.product_no}${Number(item.cost_price) > 0 ? ` · 成本 ${money(item.cost_price, item.currency)}` : ""}`,
        } satisfies SearchableSelectOption
      })
    } catch {
      return []
    }
  }, [])

  const loadSupplierOptions = useCallback(async (search: string) => {
    const params = new URLSearchParams()
    if (search.trim()) params.set("q", search.trim())
    try {
      const result = await api<{ items: SupplierOption[] }>(`/suppliers/options?${params}`)
      if (result.code !== 0) return []
      return result.data.items.map((item) => {
        supplierCache.current.set(String(item.id), item)
        return {
          value: String(item.id),
          label: item.name,
          hint: item.contact || item.phone || undefined,
        } satisfies SearchableSelectOption
      })
    } catch {
      return []
    }
  }, [])

  function clearCreateImage() {
    primaryUploadSeq.current += 1
    if (createImageKey) void deleteDraftImage(createImageKey)
    setCreatePreview((current) => {
      if (current) URL.revokeObjectURL(current)
      return ""
    })
    setCreateImage(null)
    setCreateImageKey(null)
    setCreateUploading(false)
    setCreateUploadError(false)
  }

  function clearDetailImages() {
    for (const item of detailImages) {
      URL.revokeObjectURL(item.url)
      void deleteDraftImage(item.remoteKey)
    }
    setDetailImages([])
  }

  function addDetailImages(files: FileList | File[]) {
    const accepted = Array.from(files).filter((file) => file.type.startsWith("image/"))
    if (!accepted.length) {
      toast.error("请上传 JPG、PNG 或 WebP 图片")
      return
    }
    if (accepted.length < Array.from(files).length) toast.error("部分文件不是图片，已跳过")
    const remaining = 11 - detailImages.length
    if (remaining <= 0) {
      toast.error("细节图最多 11 张")
      return
    }
    const next = accepted.slice(0, remaining)
    if (next.length < accepted.length) toast.error("细节图最多 11 张")
    const created: DetailImage[] = next.map((file) => ({
      key: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
      file,
      url: URL.createObjectURL(file),
      remoteKey: null,
      uploading: true,
      uploadError: false,
    }))
    setDetailImages((current) => [...current, ...created])
    for (const item of created) void uploadDetailImage(item.key, item.file)
    // 同一商品的主图和细节图一起识别，连续添加图片时合并为一次请求。
    if (!editing) recognizeImage([...(createImage ? [createImage] : []), ...detailImages.map((item) => item.file), ...next], Boolean(createProfile), "detail")
  }

  async function uploadDetailImage(key: string, file: File) {
    try {
      const uploaded = await uploadImageFile(file)
      setDetailImages((current) =>
        current.map((item) =>
          item.key === key ? { ...item, remoteKey: uploaded.key, uploading: false, uploadError: false } : item
        )
      )
    } catch {
      setDetailImages((current) =>
        current.map((item) => (item.key === key ? { ...item, uploading: false, uploadError: true } : item))
      )
    }
  }

  async function uploadPrimaryImage(file: File) {
    const seq = primaryUploadSeq.current + 1
    primaryUploadSeq.current = seq
    setCreateUploading(true)
    setCreateUploadError(false)
    setCreateImageKey(null)
    try {
      const uploaded = await uploadImageFile(file)
      if (primaryUploadSeq.current !== seq) return
      setCreateImageKey(uploaded.key)
    } catch {
      if (primaryUploadSeq.current !== seq) return
      setCreateUploadError(true)
    } finally {
      if (primaryUploadSeq.current === seq) setCreateUploading(false)
    }
  }

  function removeDetailImage(key: string) {
    const target = detailImages.find((item) => item.key === key)
    if (target) {
      URL.revokeObjectURL(target.url)
      void deleteDraftImage(target.remoteKey)
    }
    setDetailImages((current) => current.filter((item) => item.key !== key))
  }

  function removeExistingImage(id: number) {
    if (existingImages.find((image) => image.id === id)?.isPrimary) setPrimaryRemoved(true)
    setExistingImages((current) => current.filter((item) => item.id !== id))
    setRemovedImageIds((current) => (current.includes(id) ? current : [...current, id]))
    setEditExistingImageCount((count) => Math.max(0, count - 1))
  }

  function resetForm() {
    recognitionSeq.current += 1
    if (recognitionTimer.current) clearTimeout(recognitionTimer.current)
    setEditing(null)
    setEditProductLoaded(false)
    setForm({ ...emptyForm })
    setCreateTitle("")
    setProductDraft(emptyProductDraft())
    setCreateProfile(null)
    setCreateSummary("")
    setRecognizingImage(false)
    setRecognizeSource(null)
    setExistingImages([])
    setRemovedImageIds([])
    setPrimaryRemoved(false)
    setAttributeFields({})
    setAttributeNote("")
    setCatalogAttributes([])
    setExtraAspectValues({})
    setFen95Attributes([])
    setFen95PropertyValues({})
    setFen95Public(emptyFen95PublicValues())
    setFen95Qualities([])
    setFen95Warning("")
    setWechatMpAttrs(emptyWechatMpAttributes())
    setMpCustomSpecName("")
    setMpCustomSpecOpen(false)
    setMpSeries(null)
    setMpSeriesLoading(false)
    mpSeriesSeqRef.current += 1
    attributeSeqRef.current += 1
    aspectTranslateAt.current.clear()
    clearCreateImage()
    clearDetailImages()
  }

  async function fillFromRecognition(
    files: File | File[],
    apply: (found: Awaited<ReturnType<typeof recognizeProductImage>>) => void,
    aspects: RecognitionAspectInput[] = [],
  ) {
    try {
      apply(await recognizeProductImage(files, aspects))
    } catch {
      // 接口错误可能含网络/证书等技术细节，不向前端暴露，只给出可操作提示
      apply({
        title: null,
        profile: emptyProfile(),
        summary: "",
        error: "识别失败，请手动填写商品信息",
        mode: "error",
        extraAspects: {},
      })
    }
  }

  function recognizeImage(files: File[], keepExisting = false, source: "primary" | "detail" = "detail") {
    if (!files.length) return
    const selectedFiles = files.slice(0, 8)
    const seq = ++recognitionSeq.current
    // 当前类目的全部动态属性随图提交：无本地字段映射的进 extra_aspects，
    // 有映射的（如 Size→规格、Model→型号）按枚举识别后回填到对应商品字段
    const aspectRows = catalogAttributes
    // 随请求带上 eBay 可选值，模型按枚举返回，识别结果能直接对应属性下拉选项
    const aspectPayload: RecognitionAspectInput[] = aspectRows.map((row) => ({
      name: row.name,
      name_zh: row.name_zh,
      local_field: row.local_field,
      values: row.values.map((item) => ({ value: item.value, value_zh: item.value_zh })),
    }))
    for (const row of fen95Attributes) {
      aspectPayload.push({
        name: `fen95:${row.id}`,
        name_zh: `95分 ${row.name}`,
        values: row.value_options.slice(0, 30).map((value) => ({ value })),
      })
    }
    if (fen95Qualities.length) aspectPayload.push({
      name: "fen95:quality",
      name_zh: "95分成色（仅根据可见磨损选择）",
      values: fen95Qualities.map((item) => ({ value: String(item.id), value_zh: item.name })),
    })
    aspectPayload.push({ name: "fen95:parts", name_zh: "95分配件（仅填写图片中明确可见的随附物品）" })
    aspectPayload.push({
      name: "wechat_mp:condition",
      name_zh: "小程序成色等级（仅根据可见磨损选择）",
      values: WECHAT_MP_CONDITION_OPTIONS.map((value) => ({ value })),
    })
    for (const label of WECHAT_MP_PRESET_SPECS) aspectPayload.push({
      name: `wechat_mp:spec:${label}`,
      name_zh: `小程序规格 ${label}`,
    })
    aspectPayload.push({ name: "wechat_mp:accessories", name_zh: "小程序配件清单（仅填写图片中明确可见的随附物品）" })
    if (mpSeriesOptions.length) aspectPayload.push({
      name: "wechat_mp:series",
      name_zh: "小程序商品款式（仅在图片证据充分时选择）",
      values: mpSeriesOptions.slice(0, 80).map((item) => ({ value: item.id, value_zh: item.name })),
    })
    if (recognitionTimer.current) clearTimeout(recognitionTimer.current)
    setRecognizeSource(source)
    if (!keepExisting) {
      setCreateProfile(null)
      setCreateSummary("")
      setCreateTitle(selectedFiles[0].name.replace(/\.[^.]+$/, "").trim())
    }
    setRecognizingImage(true)
    recognitionTimer.current = setTimeout(() => void fillFromRecognition(selectedFiles, (found) => {
      if (recognitionSeq.current !== seq) return
      setRecognizingImage(false)
      if (found.mode === "model") {
        if (found.title && !keepExisting) setCreateTitle(found.title)
        setCreateProfile(found.profile)
        const recognized = found.extraAspects ?? {}
        const fen95Values: Record<string, string> = {}
        for (const row of fen95Attributes) {
          const value = recognized[`fen95:${row.id}`]
          if (value) fen95Values[String(row.id)] = value
        }
        if (Object.keys(fen95Values).length) setFen95PropertyValues((current) =>
          keepExisting ? { ...fen95Values, ...current } : { ...current, ...fen95Values },
        )
        const quality = recognized["fen95:quality"]
        const sizeMark = (found.profile.size_mark || "")
          .replace(/(\d)\s*cm\b/gi, "$1 厘米")
          .replace(/(\d)\s*mm\b/gi, "$1 毫米")
        setFen95Public((current) => ({
          ...current,
          quality: quality && (!keepExisting || !current.quality) ? quality : current.quality,
          size: sizeMark && !/[A-Za-z]/.test(sizeMark) && (!keepExisting || !current.size)
            ? sizeMark
            : current.size,
          parts: recognized["fen95:parts"] && (!keepExisting || !current.parts) ? recognized["fen95:parts"].slice(0, 32) : current.parts,
          flaw_desc: found.profile.defects && !/[A-Za-z]/.test(found.profile.defects) && (!keepExisting || !current.flaw_desc)
            ? found.profile.defects.slice(0, 64) : current.flaw_desc,
        }))
        const mpCondition = recognized["wechat_mp:condition"]
        const mpSeries = mpSeriesOptions.find((item) => item.id === recognized["wechat_mp:series"])
        const mpSpecs = WECHAT_MP_PRESET_SPECS.flatMap((label) => {
          const value = recognized[`wechat_mp:spec:${label}`]
          return value ? [{ label, value }] : []
        })
        setWechatMpAttrs((current) => {
          const specs = new Map(current.specs.map((item) => [item.label, item]))
          for (const item of mpSpecs) if (!keepExisting || !specs.get(item.label)?.value) specs.set(item.label, item)
          return {
            ...current,
            condition: mpCondition && (!keepExisting || !current.condition) ? mpCondition : current.condition,
            accessories: recognized["wechat_mp:accessories"] && (!keepExisting || !current.accessories) ? recognized["wechat_mp:accessories"] : current.accessories,
            seriesId: mpSeries && (!keepExisting || !current.seriesId) ? mpSeries.id : current.seriesId,
            seriesName: mpSeries && (!keepExisting || !current.seriesName) ? mpSeries.name : current.seriesName,
            specs: Array.from(specs.values()),
          }
        })
        setProductDraft((current) => ({
          ...current,
          series: keepExisting ? current.series || found.profile.series || "" : found.profile.series || current.series,
          articleNo: keepExisting ? current.articleNo || found.profile.article_no || "" : found.profile.article_no || current.articleNo,
          modelName: keepExisting ? current.modelName || found.profile.model_name || "" : found.profile.model_name || current.modelName,
          color: keepExisting ? current.color || found.profile.color || "" : found.profile.color || current.color,
          material: keepExisting ? current.material || found.profile.material || "" : found.profile.material || current.material,
          specification: keepExisting ? current.specification || visibleSpecification(found.profile) || "" : visibleSpecification(found.profile) || current.specification,
          conditionGrade: keepExisting ? current.conditionGrade || recognitionCondition(found.profile.condition_grade) || "" : recognitionCondition(found.profile.condition_grade) || current.conditionGrade,
          defects: keepExisting ? current.defects || found.profile.defects || "" : found.profile.defects || current.defects,
          description: keepExisting ? current.description || found.profile.description || "" : found.profile.description || current.description,
        }))
        // 回填类目动态属性的识别值：只接受当前类目存在的属性，编辑态不覆盖已有值
        const extraAspects = found.extraAspects ?? {}
        if (Object.keys(extraAspects).length) {
          const localFieldByName = new Map(
            aspectRows
              .filter((row) => row.local_field)
              .map((row) => [row.name, row.local_field as LocalAspectField["field"]]),
          )
          const allowed = new Set(aspectRows.map((row) => row.name))
          const accepted: Record<string, string> = {}
          for (const [name, value] of Object.entries(extraAspects)) {
            const text = value.trim()
            if (!allowed.has(name) || !text) continue
            accepted[name] = text
          }
          if (Object.keys(accepted).length) {
            // 当前值是否已是该属性的有效枚举选项；无枚举的属性无法判断，非空即视为有效
            const enumOptionsByName = new Map(
              aspectRows.map((row) => [row.name, new Set(row.values.map((item) => item.value))]),
            )
            const isExistingChoiceValid = (name: string, value: string) => {
              if (!value) return false
              const options = enumOptionsByName.get(name)
              if (!options || !options.size) return true
              const lowered = value.toLowerCase()
              return Array.from(options).some((option) => option.toLowerCase() === lowered)
            }
            setExtraAspectValues((current) => {
              const next = { ...current }
              for (const [name, text] of Object.entries(accepted)) {
                // 有本地字段映射的属性只写回商品字段，避免与下拉取值重复
                if (localFieldByName.has(name)) continue
                if (keepExisting && isExistingChoiceValid(name, next[name] ?? "")) continue
                next[name] = text
              }
              return next
            })
            // 有本地字段映射的属性写回商品草稿（如 Size→规格、Product Line→系列）；
            // 已有值不在枚举内（如旧逻辑写入的结构描述）时允许识别值覆盖
            setProductDraft((current) => {
              let next = current
              for (const [name, text] of Object.entries(accepted)) {
                const field = localFieldByName.get(name)
                if (!field) continue
                if (keepExisting && isExistingChoiceValid(name, next[field])) continue
                next = { ...next, [field]: text }
              }
              return next
            })
          }
        }
        void Promise.all([
          findBrandId(found.profile.brand),
          findCategoryId([found.profile.category, found.title, found.profile.style, found.profile.structure]),
        ]).then(([brandId, categoryId]) => {
          if (recognitionSeq.current !== seq) return
          setProductDraft((current) => ({
            ...current,
            brandId: keepExisting ? current.brandId || brandId : brandId || current.brandId,
            categoryId: keepExisting ? current.categoryId || categoryId : categoryId || current.categoryId,
          }))
        })
        setCreateSummary(`已综合识别 ${selectedFiles.length} 张图片。${found.summary || "请核对商品资料后再保存"}`)
        return
      }
      setCreateSummary(found.mode === "mock" ? "模型未启用，请手工填写商品名称" : "识别失败，请手动填写商品信息")
    }, aspectPayload), 350)
  }

  function startRecognition(file: File, keepExisting = false) {
    setCreateImage(file)
    setCreatePreview(URL.createObjectURL(file))
    void uploadPrimaryImage(file)
    if (!editing) recognizeImage([file, ...detailImages.map((item) => item.file)], keepExisting || Boolean(createProfile), "primary")
  }

  // 识别用图：商品图（主图）+ 细节图一起提交；编辑态合并已有商品图与本次新上传的图
  async function collectRecognitionFiles(): Promise<File[]> {
    const files: File[] = []
    if (createImage) files.push(createImage)
    files.push(...detailImages.map((item) => item.file))
    for (const image of existingImages) {
      if (files.length >= 8) break
      if (createImage && image.isPrimary) continue
      if (!image.url) continue
      try {
        const response = await fetch(image.url)
        if (!response.ok) continue
        const blob = await response.blob()
        if (!blob.type.startsWith("image/")) continue
        files.push(new File([blob], `existing-${image.id}.jpg`, { type: blob.type || "image/jpeg" }))
      } catch {
        // 单张下载失败时跳过，其余图片继续识别
      }
    }
    return files.slice(0, 8)
  }

  function setCreateProductImage(file: File | null, keepExisting = false) {
    clearCreateImage()
    if (!file) return
    if (!file.type.startsWith("image/")) {
      toast.error("请上传 JPG、PNG 或 WebP 图片")
      return
    }
    startRecognition(file, keepExisting)
  }

  function promoteDetailToPrimary(key: string) {
    const target = detailImages.find((item) => item.key === key)
    if (!target) return
    // 原主图（本次新上传的）退回细节图首位，避免丢失；上传状态一并交换
    const previousPrimary: DetailImage[] = createImage
      ? [{
          key: `detail-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
          file: createImage,
          url: createPreview,
          remoteKey: createImageKey,
          uploading: createUploading,
          uploadError: createUploadError,
        }]
      : []
    URL.revokeObjectURL(target.url)
    setDetailImages((current) => [...previousPrimary, ...current.filter((item) => item.key !== key)])
    // 只切换主图身份，识别在上传时已完成，不再重复识别
    setCreateImage(target.file)
    setCreatePreview(URL.createObjectURL(target.file))
    setCreateImageKey(target.remoteKey)
    setCreateUploading(target.uploading)
    setCreateUploadError(target.uploadError)
  }

  function reorderDetailImages(dragKey: string, targetKey: string) {
    if (dragKey === targetKey) return
    setDetailImages((current) => {
      const from = current.findIndex((item) => item.key === dragKey)
      const to = current.findIndex((item) => item.key === targetKey)
      if (from < 0 || to < 0) return current
      const next = [...current]
      const [moved] = next.splice(from, 1)
      next.splice(to, 0, moved)
      return next
    })
  }

  function openCreate() {
    resetForm()
    setDialogOpen(true)
  }

  function openBatch() {
    setBatchHeader({ ...emptyBatchHeader })
    setBatchLines((current) => {
      releaseBatchLines(current)
      return []
    })
    setBatchOpen(true)
  }

  function addBatchImages(files: FileList | File[]) {
    if (!batchHeader.categoryId) {
      toast.error("请先选择类目")
      return
    }
    const images = Array.from(files).filter((file) => file.type.startsWith("image/"))
    if (!images.length) {
      toast.error("请上传 JPG、PNG 或 WebP 图片")
      return
    }
    setBatchLines((current) => {
      const room = 50 - current.length
      if (room <= 0) {
        toast.error("一次最多 50 件商品")
        return current
      }
      const accepted = images.slice(0, room)
      if (accepted.length < images.length) toast.error("超出 50 件的图片未加入")
      const lines = accepted.map((file) => newBatchLine(file))
      for (const line of lines) {
        if (!line.imageFile) continue
        void uploadBatchImage(line.key, line.imageFile)
        void fillFromRecognition(line.imageFile, (found) => {
          setBatchLines((latest) => latest.map((item) => {
            if (item.key !== line.key) return item
            if (found.mode === "model") {
              return {
                ...item,
                recognizing: false,
                title: found.title || item.title,
                profile: found.profile,
                summary: found.summary || "已识别基本信息",
              }
            }
            return {
              ...item,
              recognizing: false,
              summary: found.mode === "mock" ? "模型未启用，请手动填写商品信息" : "识别失败，请手动填写商品信息",
            }
          }))
        })
      }
      return [...current, ...lines]
    })
  }

  async function uploadBatchImage(key: string, file: File) {
    try {
      const uploaded = await uploadImageFile(file)
      setBatchLines((current) =>
        current.map((line) =>
          line.key === key ? { ...line, imageKey: uploaded.key, uploading: false, uploadError: false } : line
        )
      )
    } catch {
      setBatchLines((current) =>
        current.map((line) => (line.key === key ? { ...line, uploading: false, uploadError: true } : line))
      )
    }
  }

  function updateBatchLine(key: string, patch: Partial<BatchLine>) {
    setBatchLines((current) => current.map((line) => (line.key === key ? { ...line, ...patch } : line)))
  }

  function handleBatchProductChange(key: string, value: string) {
    const option = productCache.current.get(value)
    const supportedCurrency = option?.currency === "CNY" || option?.currency === "USD"
    updateBatchLine(key, {
      productId: value,
      productLabel: option?.title ?? "",
      unitCost: option && supportedCurrency && Number(option.cost_price) > 0 ? option.cost_price : "0",
    })
    if (supportedCurrency && option?.currency) {
      setBatchHeader((current) => ({ ...current, currency: option.currency }))
    } else if (option?.currency) {
      toast.info("该商品成本币种不在批量采购范围内，请填写 CNY 或 USD 单价")
    }
  }

  async function submitBatch(event: React.FormEvent) {
    event.preventDefault()
    if (!batchHeader.categoryId) {
      toast.error("请先选择类目")
      return
    }
    if (!batchHeader.supplierLabel.trim()) {
      toast.error("请选择供应商")
      return
    }
    const filled = batchLines.filter((line) => line.productId || line.imageFile)
    if (filled.length === 0) {
      toast.error("请上传商品图，或添加已有商品")
      return
    }
    const seen = new Set<string>()
    for (const line of filled) {
      if (line.productId) {
        if (seen.has(line.productId)) {
          toast.error(`商品「${line.productLabel || line.productId}」重复，请合并数量`)
          return
        }
        seen.add(line.productId)
      } else if (!line.title.trim()) {
        toast.error("请为每张商品图填写名称")
        return
      }
      const quantity = Number(line.quantity)
      if (!Number.isInteger(quantity) || quantity < 1) {
        toast.error("采购数量必须为正整数")
        return
      }
      const unitCost = Number(line.unitCost)
      if (!Number.isFinite(unitCost) || unitCost < 0) {
        toast.error("采购单价必须为非负数字")
        return
      }
    }
    const pendingImage = filled.find((line) => line.imageFile && !line.imageKey)
    if (pendingImage) {
      toast.error(pendingImage.uploadError ? "有商品图上传失败，请移除该行后重试" : "商品图正在上传，请稍候")
      return
    }
    setBatchSaving(true)
    const header = {
      category_id: Number(batchHeader.categoryId),
      supplier_id: batchHeader.supplierId ? Number(batchHeader.supplierId) : null,
      supplier_name: batchHeader.supplierLabel.trim(),
      supplier_contact: batchHeader.supplierContact.trim() || null,
      currency: batchHeader.currency,
      expected_at: batchHeader.expectedAt || null,
      remark: batchHeader.remark.trim() || null,
      status: batchHeader.status,
    }
    const items = filled.map((line) => {
      const item: Record<string, string | number | null | ProductProfile> = {
        quantity: Number(line.quantity),
        unit_cost: line.unitCost,
      }
      if (line.productId) item.product_id = Number(line.productId)
      else {
        item.title = line.title.trim()
        if (line.profile) item.profile = line.profile
      }
      if (line.imageKey) item.image_key = line.imageKey
      return item
    })
    try {
      const result = await api<{ created: number }>("/procurements/batch", {
        method: "POST",
        body: JSON.stringify({ ...header, items }),
      })
      if (result.code !== 0) {
        toast.error(result.message || "批量登记失败")
        return
      }
      toast.success(`已登记 ${result.data.created} 张采购单`)
      setBatchOpen(false)
      if (page === 1) await load()
      else setPage(1)
    } catch {
      toast.error("批量登记失败，请检查网络连接")
    } finally {
      setBatchSaving(false)
    }
  }

  async function openEdit(row: ProcurementRow) {
    const result = await api<ProductDetail>(`/products/${row.product_id}`)
    aspectTranslateAt.current.clear()
    const supportedCurrency = row.currency === "CNY" || row.currency === "USD"
    setEditing(row)
    setEditProductLoaded(result.code === 0 && Boolean(result.data))
    setForm({
      productId: String(row.product_id),
      productLabel: row.product_title,
      supplierId: row.supplier_id ? String(row.supplier_id) : "",
      supplierLabel: row.supplier_name,
      supplierContact: row.supplier_contact ?? "",
      quantity: String(row.quantity),
      unitCost: supportedCurrency ? row.unit_cost : "",
      currency: supportedCurrency ? row.currency : "",
      expectedAt: row.expected_at?.slice(0, 10) ?? "",
      remark: row.remark ?? "",
      status: row.status === "draft" ? "draft" : "ordered",
    })
    setCreateTitle(row.product_title)
    clearCreateImage()
    clearDetailImages()
    setEditExistingImageCount(0)
    setCreateProfile(null)
    setCreateSummary("")
    const product = result.code === 0 ? result.data : null
    const grade = product?.condition_grade || ""
    // 回填已保存的类目动态属性值（上架时写入 eBay aspects）
    const storedAspects: Record<string, string> = {}
    const rawAspects = product?.ebay_aspects
    if (rawAspects && typeof rawAspects === "object") {
      for (const [name, value] of Object.entries(rawAspects)) {
        const text = Array.isArray(value) ? String(value[0] ?? "") : String(value ?? "")
        if (text) storedAspects[name] = text
      }
    }
    setExtraAspectValues(storedAspects)
    // 回填已保存的 95分类目属性值与公共属性（保存时写入 fen95_publish）
    setFen95PropertyValues(product?.fen95_properties ?? {})
    setFen95Public(fen95PublicFromApi(product?.fen95_public))
    // 小程序规格参数：优先已保存 specs，旧商品没有时回退到材质 / 规格
    const savedSpecs = (Array.isArray(product?.wechat_mp_specs) ? product.wechat_mp_specs : [])
      .map((item) => ({ label: String(item?.label ?? "").trim(), value: String(item?.value ?? "").trim() }))
      .filter((item) => item.label && item.value)
    const initialSpecs = savedSpecs.length
      ? savedSpecs
      : [
          { label: "材质", value: typeof product?.material === "string" ? product.material.trim() : "" },
          { label: "尺寸", value: typeof product?.specification === "string" ? product.specification.trim() : "" },
        ].filter((item) => item.value)
    setMpCustomSpecName("")
    setMpCustomSpecOpen(false)
    // 回填已保存的小程序属性（保存时写入 product.attributes）
    setWechatMpAttrs({
      condition: typeof product?.wechat_mp_condition === "string" ? product.wechat_mp_condition : "",
      specs: initialSpecs,
      accessories: typeof product?.accessories === "string" ? product.accessories : "",
      careNote: typeof product?.care_note === "string" ? product.care_note : "",
      seriesId: typeof product?.wechat_mp_series_id === "string" ? product.wechat_mp_series_id : "",
      seriesName: typeof product?.wechat_mp_series_name === "string" ? product.wechat_mp_series_name : "",
      categoryId: typeof product?.wechat_mp_category_id === "string" ? product.wechat_mp_category_id : "",
      categoryName: typeof product?.wechat_mp_category_name === "string" ? product.wechat_mp_category_name : "",
    })
    setProductDraft(product ? {
      categoryId: product.category_id ? String(product.category_id) : "",
      brandId: product.brand_id ? String(product.brand_id) : "",
      series: product.series || "",
      articleNo: product.article_no || "",
      modelName: product.model_name || "",
      color: product.color || "",
      material: product.material || "",
      specification: product.specification || "",
      conditionGrade: entryCondition(grade),
      defects: typeof product.defects === "string" ? product.defects : "",
      description: typeof product.description === "string" ? product.description : "",
      salePrice: product.sale_price || "",
    } : emptyProductDraft())
    if (!product) toast.error(result.message || "商品资料没有加载出来，本次只保存采购信息")
    setExistingImages(
      (product?.images ?? []).map((image) => ({ id: image.id, url: image.url ?? null, isPrimary: image.is_primary }))
    )
    setRemovedImageIds([])
    setPrimaryRemoved(false)
    setEditExistingImageCount((product?.images?.length ?? 0) + (product?.detail_images?.length ?? 0))
    setDialogOpen(true)
    if (!supportedCurrency) toast.info(`原币种为 ${row.currency}，请选择 CNY 或 USD 并重新填写成本价`)
  }

  // 切换类目时清空旧的类目属性提示与动态属性值（新类目的属性稍后由接口拉取）
  function handleCategoryChange(value: string) {
    setProductDraft((current) => ({ ...current, categoryId: value }))
    setAttributeFields({})
    setCatalogAttributes([])
    setExtraAspectValues({})
    // 95分属性随类目变化，旧值对应的是旧类目的属性 id，直接清空
    setFen95Attributes([])
    setFen95PropertyValues({})
    // 类目变化后自动匹配的小程序类目会更新，清除手动关联的小程序类目
    setWechatMpAttrs((current) => ({ ...current, categoryId: "", categoryName: "" }))
    aspectTranslateAt.current.clear()
  }

  // 切换品牌时清空已选的小程序款式（款式库按品牌隔离）
  function handleBrandChange(value: string) {
    if (value !== productDraft.brandId) {
      setWechatMpAttrs((current) => ({ ...current, seriesId: "", seriesName: "" }))
    }
    setProductDraft((current) => ({ ...current, brandId: value }))
  }

  // 小程序规格参数：勾选 / 取消规格与填写规格值
  function toggleMpSpec(label: string) {
    setWechatMpAttrs((current) => {
      if (current.specs.some((item) => item.label === label)) {
        return { ...current, specs: current.specs.filter((item) => item.label !== label) }
      }
      return { ...current, specs: [...current.specs, { label, value: "" }] }
    })
  }

  function updateMpSpecValue(label: string, value: string) {
    setWechatMpAttrs((current) => ({
      ...current,
      specs: current.specs.map((item) => (item.label === label ? { ...item, value } : item)),
    }))
  }

  function addMpCustomSpec() {
    const label = mpCustomSpecName.trim()
    if (!label) return
    setWechatMpAttrs((current) => {
      if (current.specs.some((item) => item.label === label)) return current
      return { ...current, specs: [...current.specs, { label, value: "" }] }
    })
    setMpCustomSpecName("")
    setMpCustomSpecOpen(false)
  }

  function handleSupplierChange(value: string) {
    const option = supplierCache.current.get(value)
    setForm((current) => ({
      ...current,
      supplierId: value,
      supplierLabel: option?.name ?? (value ? current.supplierLabel : ""),
      supplierContact: option ? (option.contact || "") : value ? current.supplierContact : "",
    }))
  }

  // 本地商品资料字段（类目动态属性未映射或 eBay 类目未匹配时展示）
  function renderLocalField(meta: LocalAspectField, markLocal: boolean) {
    return (
      <div key={meta.field} className={meta.wide ? "space-y-2 sm:col-span-2" : "space-y-2"}>
        <Label htmlFor={meta.id}>
          {meta.label}
          {markLocal ? <span className="ml-1 text-xs font-normal text-muted-foreground">本地资料</span> : null}
        </Label>
        <SearchableSelect
          id={meta.id}
          value={productDraft[meta.field]}
          onValueChange={(value) => setProductDraft((current) => ({ ...current, [meta.field]: value }) as typeof current)}
          placeholder={meta.placeholder}
          searchPlaceholder={`搜索类目关联的${meta.label}，或直接输入`}
          loadOptions={aspectValueLoaders[meta.field] ?? (async () => [])}
          allowCustom
          emptyText="无匹配值，输入后回车保留"
        />
      </div>
    )
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    if (!editing && !createImage && detailImages.length === 0) {
      toast.error("请上传商品图片")
      return
    }
    if (!createTitle.trim()) {
      toast.error("请填写商品名称")
      return
    }
    if (!form.supplierLabel.trim()) {
      toast.error("请选择供应商")
      return
    }
    const quantity = Number(form.quantity)
    if (!Number.isInteger(quantity) || quantity < 1) {
      toast.error("采购数量必须为正整数")
      return
    }
    const unitCost = Number(form.unitCost)
    if (!form.unitCost.trim() || !Number.isFinite(unitCost) || unitCost < 0) {
      toast.error("成本价必须为非负数字")
      return
    }
    if (form.currency !== "CNY" && form.currency !== "USD") {
      toast.error("请选择 CNY 或 USD 币种")
      return
    }
    if (productDraft.salePrice.trim() !== "" && (!Number.isFinite(Number(productDraft.salePrice)) || Number(productDraft.salePrice) < 0)) {
      toast.error("参考售价必须为非负数字")
      return
    }
    if (createImage && !createImageKey) {
      toast.error(createUploadError ? "主图上传失败，请重新选择图片" : "主图正在上传，请稍候")
      return
    }
    const pendingDetail = detailImages.find((item) => !item.remoteKey)
    if (pendingDetail) {
      toast.error(pendingDetail.uploadError ? "有细节图上传失败，请移除后重新添加" : "细节图正在上传，请稍候")
      return
    }
    setSaving(true)
    // 本地字段未覆盖的类目属性值：只保留当前类目属性列表中的项
    const ebayAspectValues: Record<string, string> = {}
    for (const row of catalogAttributes) {
      if (row.local_field) continue
      const value = (extraAspectValues[row.name] || "").trim()
      if (value) ebayAspectValues[row.name] = value
    }
    // 95分类目属性：只提交非空值，键为 95分属性 id
    const fen95Values: Record<string, string> = {}
    for (const [propertyId, value] of Object.entries(fen95PropertyValues)) {
      const text = value.trim()
      if (text) fen95Values[propertyId] = text
    }
    const profile = editing && !editProductLoaded ? null : {
      ...createProfile,
      brand_id: productDraft.brandId ? Number(productDraft.brandId) : null,
      category_id: productDraft.categoryId ? Number(productDraft.categoryId) : null,
      brand: productDraft.brandId ? null : createProfile?.brand ?? null,
      category: productDraft.categoryId ? null : createProfile?.category ?? null,
      series: productDraft.series.trim() || null,
      article_no: productDraft.articleNo.trim() || null,
      model_name: productDraft.modelName.trim() || null,
      color: productDraft.color.trim() || null,
      material: productDraft.material.trim() || null,
      specification: productDraft.specification.trim() || null,
      condition_grade: productDraft.conditionGrade || null,
      defects: productDraft.defects.trim() || null,
      description: productDraft.description.trim() || null,
      sale_price: productDraft.salePrice.trim() || null,
      ebay_aspects: Object.keys(ebayAspectValues).length ? ebayAspectValues : undefined,
      fen95_properties: Object.keys(fen95Values).length ? fen95Values : undefined,
      fen95_public: fen95PublicPayload(fen95Public),
      wechat_mp_attributes: {
        condition: wechatMpAttrs.condition || null,
        specs: wechatMpAttrs.specs
          .map((item) => ({ label: item.label.trim(), value: item.value.trim() }))
          .filter((item) => item.label && item.value),
        accessories: wechatMpAttrs.accessories.trim() || null,
        care_note: wechatMpAttrs.careNote.trim() || null,
        series_id: wechatMpAttrs.seriesId || null,
        series_name: wechatMpAttrs.seriesId ? wechatMpAttrs.seriesName.trim() || null : null,
        category_id: wechatMpAttrs.categoryId || null,
        category_name: wechatMpAttrs.categoryId ? wechatMpAttrs.categoryName.trim() || null : null,
      },
      recognized: Boolean(createProfile),
    }
    const body = {
      product_id: editing && form.productId ? Number(form.productId) : null,
      title: createTitle.trim() || null,
      profile,
      image_key: createImageKey ?? undefined,
      image_keys: detailImages.map((item) => item.remoteKey).filter((key): key is string => Boolean(key)),
      remove_image_ids: editing ? removedImageIds : undefined,
      supplier_id: form.supplierId ? Number(form.supplierId) : null,
      supplier_name: form.supplierLabel.trim(),
      supplier_contact: form.supplierContact.trim() || null,
      quantity,
      unit_cost: form.unitCost,
      currency: form.currency,
      expected_at: form.expectedAt || null,
      remark: form.remark.trim() || null,
      status: form.status,
    }
    try {
      const result = editing
        ? await api<ProcurementRow>(`/procurements/${editing.id}`, { method: "PUT", body: JSON.stringify(body) })
        : await api<ProcurementRow>("/procurements", { method: "POST", body: JSON.stringify(body) })
      if (result.code !== 0) {
        toast.error(result.message || "保存失败")
        return
      }
      toast.success(editing ? "采购单已更新" : "采购单已登记")
      setDialogOpen(false)
      resetForm()
      if (!editing) {
        if (page === 1) await load()
        else setPage(1)
      } else {
        await load()
      }
    } catch {
      toast.error("保存失败，请检查网络连接")
    } finally {
      setSaving(false)
    }
  }

  async function handleConfirmOrder(row: ProcurementRow) {
    const confirmed = await confirm({
      title: "确认下单",
      description: `确认「${row.procurement_no}」已下单？确认后可执行到货入库。`,
      confirmText: "确认下单",
    })
    if (!confirmed) return
    setActingId(row.id)
    try {
      const result = await api<ProcurementRow>(`/procurements/${row.id}`, {
        method: "PUT",
        body: JSON.stringify({ status: "ordered" }),
      })
      if (result.code !== 0) {
        toast.error(result.message || "操作失败")
        return
      }
      toast.success("采购单已确认下单")
      await load()
    } catch {
      toast.error("操作失败，请检查网络连接")
    } finally {
      setActingId(null)
    }
  }

  async function handleReceive(row: ProcurementRow) {
    const confirmed = await confirm({
      title: "到货入库",
      description: `确认「${row.procurement_no}」到货入库？将入库 ${row.quantity} 件到${row.warehouse_name || "默认仓"}，并写入库存流水。`,
      confirmText: "确认入库",
    })
    if (!confirmed) return
    setActingId(row.id)
    try {
      const result = await api<ProcurementRow & { inventory_on_hand: number }>(`/procurements/${row.id}/receive`, { method: "POST" })
      if (result.code !== 0) {
        toast.error(result.message || "入库失败")
        return
      }
      toast.success(`已入库，当前库存 ${result.data.inventory_on_hand}`)
      await load()
    } catch {
      toast.error("入库失败，请检查网络连接")
    } finally {
      setActingId(null)
    }
  }

  async function handleDelete(row: ProcurementRow) {
    const confirmed = await confirm({
      title: "删除采购单",
      description: `确定删除已取消的采购单「${row.procurement_no}」？删除后不可恢复。`,
      confirmText: "删除",
      destructive: true,
    })
    if (!confirmed) return
    setActingId(row.id)
    try {
      const result = await api<{ id: number }>(`/procurements/${row.id}`, { method: "DELETE" })
      if (result.code !== 0) {
        toast.error(result.message || "删除失败")
        return
      }
      toast.success("采购单已删除")
      if ((data?.items.length ?? 0) <= 1 && page > 1) setPage(page - 1)
      else await load()
    } catch {
      toast.error("删除失败，请检查网络连接")
    } finally {
      setActingId(null)
    }
  }

  async function handleCancel(row: ProcurementRow) {
    const confirmed = await confirm({
      title: "取消采购单",
      description: `确定取消采购单「${row.procurement_no}」？取消后不能入库。`,
      confirmText: "取消采购单",
      cancelText: "返回",
      destructive: true,
    })
    if (!confirmed) return
    setActingId(row.id)
    try {
      const result = await api<ProcurementRow>(`/procurements/${row.id}/cancel`, { method: "POST" })
      if (result.code !== 0) {
        toast.error(result.message || "取消失败")
        return
      }
      toast.success("采购单已取消")
      await load()
    } catch {
      toast.error("取消失败，请检查网络连接")
    } finally {
      setActingId(null)
    }
  }

  const summary = data?.summary
  const statCards = [
    { label: "采购单总数", value: summary ? String(summary.total) : "—" },
    { label: "采购中", value: summary ? String(summary.ordered) : "—" },
    { label: "已入库", value: summary ? String(summary.received) : "—" },
    { label: "已入库金额（CNY）", value: summary ? money(summary.received_amount, "CNY") : "—" },
  ]
  const previewTotal = Number(form.quantity || 0) * Number(form.unitCost || 0)
  const totalVisible = Number.isFinite(previewTotal) && previewTotal >= 0
  const listPageSize = data?.page_size ?? PAGE_SIZE
  const listTotal = data?.total ?? 0
  const listTotalPages = listTotal > 0 ? Math.max(1, Math.ceil(listTotal / listPageSize)) : 1
  // 未上传任何图片时只显示一个上传入口；有图后才展开主图与细节图区域
  const hasImageSections =
    Boolean(createPreview) ||
    detailImages.length > 0 ||
    Boolean(editing && (editing.has_image || editExistingImageCount > 0))
  // 编辑态已有图片直接并入主图/细节图区域展示，不再单列「已有图片」
  const existingPrimaryImage = existingImages.find((image) => image.isPrimary)
  const existingDetailImages = existingImages.filter((image) => !image.isPrimary)

  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {statCards.map((metric) => (
          <div key={metric.label} className="rounded-lg border bg-card p-4">
            <p className="text-xs text-muted-foreground">{metric.label}</p>
            <p className="mt-3 text-2xl font-semibold tabular-nums">{metric.value}</p>
          </div>
        ))}
      </div>

      <section className="overflow-hidden rounded-xl border bg-card shadow-xs">
        <div className="flex flex-wrap items-start justify-between gap-3 border-b p-5">
          <div>
            <h1 className="text-xl font-semibold tracking-tight">采购管理</h1>
            {/* <p className="mt-1 text-sm text-muted-foreground">新建商品从这里开始：上传商品图登记采购，跟踪到货并入库，入库后写库存流水与商品成本。</p> */}
          </div>
          {canCreate ? (
            <div className="flex flex-wrap gap-2">
              <Button type="button" variant="outline" className="gap-2" onClick={openBatch}>
                <Plus className="size-4" />
                批量采购
              </Button>
              <Button type="button" className="gap-2" onClick={openCreate}>
                <Plus className="size-4" />
                新建采购单
              </Button>
            </div>
          ) : null}
        </div>

        <div className="flex flex-wrap items-center gap-2 border-b p-4">
          <div className="relative min-w-48 flex-1 sm:max-w-sm">
            <Search className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
            <input
              aria-label="搜索采购单"
              value={query}
              onChange={(event) => { setQuery(event.target.value); setPage(1) }}
              placeholder="搜索采购单号、商品或供应商..."
              className={cn(toolbarFieldClass, "w-full pr-3 pl-9")}
            />
          </div>
          <FilterSelect
            label="采购单状态"
            value={status}
            onValueChange={(value) => { setStatus(value); setPage(1) }}
            options={[
              { value: "all", label: "全部状态", dot: "neutral" },
              { value: "draft", label: "草稿", dot: "muted" },
              { value: "ordered", label: "采购中", dot: "warning" },
              { value: "received", label: "已入库", dot: "success" },
              { value: "cancelled", label: "已取消", dot: "danger" },
            ]}
          />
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
            <div className="overflow-x-auto [scrollbar-width:none] hover:[scrollbar-width:thin] [&::-webkit-scrollbar]:h-0 hover:[&::-webkit-scrollbar]:h-2 [&::-webkit-scrollbar-thumb]:rounded-full [&::-webkit-scrollbar-thumb]:bg-border">
              <table className="w-max min-w-full whitespace-nowrap text-left text-sm">
                <thead className="border-b bg-muted/35 text-xs text-muted-foreground">
                  <tr>
                    <th className="px-5 py-3 font-medium whitespace-nowrap">采购单</th>
                    <th className="px-5 py-3 font-medium whitespace-nowrap">商品</th>
                    <th className="px-5 py-3 font-medium whitespace-nowrap">商品类目</th>
                    <th className="px-5 py-3 font-medium whitespace-nowrap">品牌</th>
                    <th className="px-5 py-3 font-medium whitespace-nowrap">颜色</th>
                    <th className="px-5 py-3 font-medium whitespace-nowrap">材质</th>
                    <th className="px-5 py-3 font-medium whitespace-nowrap">成色</th>
                    <th className="px-5 py-3 font-medium whitespace-nowrap">供应商</th>
                    <th className="px-5 py-3 text-right font-medium whitespace-nowrap">售价</th>
                    <th className="px-5 py-3 font-medium whitespace-nowrap">规格</th>
                    <th className="px-5 py-3 text-right font-medium whitespace-nowrap">数量</th>
                    <th className="px-5 py-3 text-right font-medium whitespace-nowrap">采购金额</th>
                    <th className="px-5 py-3 font-medium whitespace-nowrap">状态</th>
                    <th className="px-5 py-3 font-medium whitespace-nowrap">预计到货</th>
                    <th className="px-5 py-3 font-medium whitespace-nowrap">入库时间</th>
                    <th className="px-5 py-3 font-medium whitespace-nowrap">操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {data?.items.map((row) => {
                    const busy = actingId === row.id
                    const editable = canUpdate && (row.status === "draft" || row.status === "ordered")
                    const confirmable = canUpdate && row.status === "draft"
                    const receivable = canReceive && row.status === "ordered"
                    const cancellable = canCancel && (row.status === "draft" || row.status === "ordered")
                    const deletable = canCancel && row.status === "cancelled"
                    return (
                      <tr key={row.id} className="hover:bg-muted/20">
                        <td className="px-5 py-3">
                          <span className="block font-mono text-xs font-medium">{row.procurement_no}</span>
                          <span className="mt-1 block text-xs text-muted-foreground">{day(row.created_at)}</span>
                        </td>
                        <td className="px-5 py-3">
                          <div className="flex items-center gap-3">
                            <ProductThumbnail id={row.product_id} hasImage={Boolean(row.has_image)} imageUrl={row.image_url} className="size-14" />
                            <div>
                          <Link href={`/products/${row.product_id}`} className="whitespace-nowrap font-medium hover:text-primary hover:underline">
                            {row.product_title}
                          </Link>
                          <span className="mt-1 block whitespace-nowrap text-xs text-muted-foreground">
                            {row.product_no}
                            {row.sku_code ? ` · ${row.sku_code}` : ""}
                          </span>
                            </div>
                          </div>
                        </td>
                        <td className="px-5 py-3">{textCell(row.category_name)}</td>
                        <td className="px-5 py-3">{textCell(row.brand_name)}</td>
                        <td className="px-5 py-3">{textCell(row.color)}</td>
                        <td className="px-5 py-3">{textCell(row.material)}</td>
                        <td className="px-5 py-3">{textCell(row.condition_grade)}</td>
                        <td className="px-5 py-3">
                          <span className="block">{row.supplier_name}</span>
                          {row.supplier_contact ? <span className="mt-1 block text-xs text-muted-foreground">{row.supplier_contact}</span> : null}
                        </td>
                        <td className="px-5 py-3 text-right tabular-nums">{row.sale_price ? money(row.sale_price, row.currency) : "—"}</td>
                        <td className="px-5 py-3">{textCell(row.specification)}</td>
                        <td className="px-5 py-3 text-right tabular-nums">×{row.quantity}</td>
                        <td className="px-5 py-3 text-right">
                          <span className="block font-medium tabular-nums">{money(row.total_cost, row.currency)}</span>
                          <span className="mt-1 block text-xs text-muted-foreground">单价 {money(row.unit_cost, row.currency)}</span>
                        </td>
                        <td className="px-5 py-3"><StatusBadge status={row.status} /></td>
                        <td className="px-5 py-3 text-muted-foreground">{day(row.expected_at)}</td>
                        <td className="px-5 py-3 text-muted-foreground">{day(row.received_at)}</td>
                        <td className="px-5 py-3">
                          {editable || confirmable || receivable || cancellable || deletable ? (
                            <div className="flex flex-nowrap gap-2">
                              {editable ? (
                                <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => openEdit(row)}>编辑</Button>
                              ) : null}
                              {confirmable ? (
                                <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => handleConfirmOrder(row)}>确认下单</Button>
                              ) : null}
                              {receivable ? (
                                <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => handleReceive(row)}>入库</Button>
                              ) : null}
                              {cancellable ? (
                                <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={() => handleCancel(row)}>取消</Button>
                              ) : null}
                              {deletable ? (
                                <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={() => handleDelete(row)}>删除</Button>
                              ) : null}
                            </div>
                          ) : (
                            <span className="text-muted-foreground">—</span>
                          )}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
            {!data?.items.length ? (
              <div className="flex min-h-48 flex-col items-center justify-center text-center">
                {canCreate ? <PackageSearch className="size-6 text-muted-foreground" /> : <PackageCheck className="size-6 text-muted-foreground" />}
                <p className="mt-3 text-sm text-muted-foreground">暂无匹配采购单</p>
                {canCreate ? (
                  <Button type="button" variant="outline" size="sm" className="mt-4" onClick={openCreate}>新建采购单</Button>
                ) : null}
              </div>
            ) : null}
            {listTotal > 0 ? (
              <div className="flex flex-wrap items-center justify-between gap-3 border-t bg-card px-5 py-3 text-sm">
                <span className="text-muted-foreground">
                  共 {listTotal} 张 · 第 {page} / {listTotalPages} 页（每页 {listPageSize} 张）
                </span>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={page <= 1 || loading}
                    onClick={() => setPage(page - 1)}
                    className="rounded border px-3 py-1 disabled:opacity-40"
                  >
                    上一页
                  </button>
                  <button
                    type="button"
                    disabled={page >= listTotalPages || loading}
                    onClick={() => setPage(page + 1)}
                    className="rounded border px-3 py-1 disabled:opacity-40"
                  >
                    下一页
                  </button>
                </div>
              </div>
            ) : null}
          </>
        )}
      </section>

      <Dialog open={dialogOpen} onOpenChange={(open) => { setDialogOpen(open); if (!open) resetForm() }}>
        <DialogContent className="max-w-3xl gap-0 p-0" initialFocus={procurementDialogTitleRef}>
          <DialogHeader className="border-b p-5 pr-10 pb-4">
            <DialogTitle ref={procurementDialogTitleRef} tabIndex={-1}>{editing ? "编辑采购单" : "新建采购单"}</DialogTitle>
            {/* <DialogDescription>
              按商品资料登记采购。上传图片后会填入可识别的字段。修改成本价会同步重算采购总额。
            </DialogDescription> */}
          </DialogHeader>
          <form onSubmit={submit} className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto p-5">
            <div className="space-y-4">
              <h3 className="border-b pb-2 text-sm font-semibold">基础信息</h3>
            <div className="space-y-2">
              <Label htmlFor="procurement-category">商品类目</Label>
              <CategorySearchSelect id="procurement-category" value={productDraft.categoryId} onValueChange={handleCategoryChange} rootCode={BAG_CATEGORY_ROOT_CODE} />
            </div>
            {!hasImageSections ? (
              productDraft.categoryId ? (
              <div className="space-y-2">
                <Label>商品图片</Label>
                <div className="flex items-center gap-3">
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
                  <p className="text-sm text-muted-foreground">
                    选择图片上传（支持多选）
                    {/* 。上传后默认进入细节图，可拖到「商品图片」设为主图并拖动排序。 */}
                  </p>
                </div>
              </div>
              ) : null
            ) : productDraft.categoryId ? (
              <>
            <div className="space-y-2">
                <Label>商品图片</Label>
                <div className="flex items-center gap-3">
                  <label
                    className={`relative flex size-20 cursor-pointer items-center justify-center overflow-hidden rounded-lg border border-dashed bg-muted/20 hover:bg-muted/40 ${primaryDragOver ? "border-primary ring-2 ring-primary/40" : ""}`}
                    onDragOver={(event) => {
                      event.preventDefault()
                      event.dataTransfer.dropEffect = "move"
                      setPrimaryDragOver(true)
                    }}
                    onDragLeave={() => setPrimaryDragOver(false)}
                    onDrop={(event) => {
                      event.preventDefault()
                      setPrimaryDragOver(false)
                      const key = event.dataTransfer.getData("text/plain")
                      if (key) {
                        promoteDetailToPrimary(key)
                        return
                      }
                      const file = event.dataTransfer.files?.[0]
                      if (file) setCreateProductImage(file, Boolean(editing))
                    }}
                  >
                    {createPreview ? (
                      // eslint-disable-next-line @next/next/no-img-element
                      <img src={createPreview} alt="" className="size-full object-cover" />
                    ) : existingPrimaryImage || (editing?.has_image && !primaryRemoved) ? (
                      <ProductThumbnail id={editing?.product_id ?? 0} hasImage imageUrl={editing?.image_url ?? null} className="size-full" />
                    ) : (
                      <ImagePlus className="size-5 text-muted-foreground" />
                    )}
                    {!createPreview && existingPrimaryImage ? (
                      <button
                        type="button"
                        aria-label="删除已有主图"
                        className="absolute right-0.5 top-0.5 flex size-4 items-center justify-center rounded-full bg-black/60 text-[10px] leading-none text-white"
                        onClick={(event) => {
                          event.preventDefault()
                          event.stopPropagation()
                          removeExistingImage(existingPrimaryImage.id)
                        }}
                      >
                        ×
                      </button>
                    ) : null}
                    <input
                      type="file"
                      accept="image/jpeg,image/png,image/webp"
                      className="sr-only"
                      onChange={(event) => {
                        setCreateProductImage(event.target.files?.[0] ?? null, Boolean(editing))
                        event.target.value = ""
                      }}
                    />
                  </label>
                  <div className="min-w-0 flex-1 space-y-1">
                    {recognizeSource === "primary" && recognizingImage ? (
                      <p className="flex items-center gap-1.5 text-xs text-muted-foreground"><Loader2 className="size-3.5 animate-spin" />正在识别商品信息</p>
                    ) : recognizeSource === "primary" && createSummary ? (
                      <p className="text-xs text-muted-foreground">{createSummary}</p>
                    ) : null}
                    {createUploading ? (
                      <p className="flex items-center gap-1.5 text-xs text-muted-foreground"><Loader2 className="size-3.5 animate-spin" />图片上传中…</p>
                    ) : createUploadError ? (
                      <p className="text-xs text-destructive">图片上传失败，请重新选择</p>
                    ) : null}
                    {createImage ? (
                      <button type="button" className="text-xs text-muted-foreground underline" onClick={() => { clearCreateImage(); if (!editing) { setCreateTitle(""); setCreateProfile(null); setCreateSummary("") } }}>
                        移除图片
                      </button>
                    ) : null}
                  </div>
                </div>
              </div>
            <div className="space-y-2">
                <div className="flex flex-wrap items-center gap-2">
                  <Label>商品细节图</Label>
                  {recognizeSource === "detail" && recognizingImage ? (
                    <span className="flex items-center gap-1 text-xs text-muted-foreground"><Loader2 className="size-3 animate-spin" />正在识别商品信息</span>
                  ) : null}
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    className="ml-auto gap-1.5"
                    disabled={recognizingImage || (!createImage && detailImages.length === 0 && existingImages.length === 0)}
                    onClick={() => {
                      // 手动触发综合识别：主图 + 已上传的细节图一起提交；编辑态没有新图时用已有商品图
                      void (async () => {
                        const files = await collectRecognitionFiles()
                        if (!files.length) {
                          toast.error("请先上传商品图或细节图")
                          return
                        }
                        recognizeImage(files, Boolean(createProfile) || Boolean(editing), "detail")
                      })()
                    }}
                  >
                    {recognizeSource === "detail" && recognizingImage ? <Loader2 className="size-3.5 animate-spin" /> : <Sparkles className="size-3.5" />}
                    AI 识别
                  </Button>
                </div>
                <div className="flex flex-wrap items-center gap-3">
                  {existingDetailImages.map((image, index) => (
                    <div key={`existing-${image.id}`} className="group relative size-20 overflow-hidden rounded-lg border" title={`已有细节图 ${index + 1}`}>
                      {image.url ? (
                        // eslint-disable-next-line @next/next/no-img-element
                        <img src={image.url} alt="" className="size-full object-cover" />
                      ) : (
                        <span className="flex size-full items-center justify-center px-1 text-center text-[10px] leading-tight text-muted-foreground">无预览</span>
                      )}
                      <button
                        type="button"
                        aria-label="删除已有细节图"
                        className="absolute right-0.5 top-0.5 flex size-4 items-center justify-center rounded-full bg-black/60 text-[10px] leading-none text-white"
                        onClick={() => removeExistingImage(image.id)}
                      >
                        ×
                      </button>
                    </div>
                  ))}
                  {detailImages.map((item, index) => (
                    <div
                      key={item.key}
                      draggable
                      onDragStart={(event) => {
                        event.dataTransfer.setData("text/plain", item.key)
                        event.dataTransfer.effectAllowed = "move"
                      }}
                      onDragOver={(event) => {
                        event.preventDefault()
                        event.dataTransfer.dropEffect = "move"
                      }}
                      onDrop={(event) => {
                        event.preventDefault()
                        const key = event.dataTransfer.getData("text/plain")
                        if (key) reorderDetailImages(key, item.key)
                      }}
                      className="group relative size-20 cursor-grab overflow-hidden rounded-lg border active:cursor-grabbing"
                      title={`细节图 ${index + 1}，拖动可排序或拖到上方设为主图`}
                    >
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img src={item.url} alt="" className="size-full object-cover" draggable={false} />
                      {item.uploading ? (
                        <span className="pointer-events-none absolute inset-0 flex items-center justify-center bg-black/40">
                          <Loader2 className="size-4 animate-spin text-white" />
                        </span>
                      ) : item.uploadError ? (
                        <span className="pointer-events-none absolute inset-0 flex items-center justify-center bg-red-950/60 px-1 text-center text-[10px] leading-tight text-white">上传失败</span>
                      ) : null}
                      <button
                        type="button"
                        aria-label="移除细节图"
                        className="absolute right-0.5 top-0.5 flex size-4 items-center justify-center rounded-full bg-black/60 text-[10px] leading-none text-white"
                        onClick={() => removeDetailImage(item.key)}
                      >
                        ×
                      </button>
                      <button
                        type="button"
                        className="absolute inset-x-0 bottom-0 bg-black/60 py-0.5 text-[10px] leading-tight text-white opacity-0 transition group-hover:opacity-100"
                        onClick={() => promoteDetailToPrimary(item.key)}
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
                {recognizeSource === "detail" && createSummary ? (
                  <p className="text-xs text-muted-foreground">{createSummary}</p>
                ) : null}
              </div>
              </>
            ) : null}
                  {productDraft.categoryId ? (
                  <div className="space-y-2">
                    <Label htmlFor="procurement-title">商品名称</Label>
                    <Input id="procurement-title" value={createTitle} onChange={(event) => setCreateTitle(event.target.value)} placeholder="品牌 + 系列 + 关键规格" maxLength={255} />
                  </div>
                  ) : null}
                  {productDraft.categoryId ? (
                  <div className="space-y-2">
                    <Label htmlFor="procurement-brand">品牌</Label>
                    <BrandSearchSelect id="procurement-brand" value={productDraft.brandId} onValueChange={handleBrandChange} />
                    {createProfile && !productDraft.brandId ? (
                      <p className="text-xs text-muted-foreground">
                        {createProfile.brand
                          ? `识别到品牌「${createProfile.brand}」，商品字典里没有同名项，可手工选择。`
                          : createProfile.brand_features
                            ? `图片未见品牌标识。可见特征：${createProfile.brand_features}`
                            : "图片未见品牌标识，未填写品牌。"}
                      </p>
                    ) : null}
                  </div>
                  ) : null}
            </div>

            {productDraft.categoryId ? (
            <div className="space-y-4">
              <h3 className="text-sm font-semibold">商品属性</h3>
              <div role="tablist" aria-label="商品属性平台" className="flex gap-4 border-b text-sm">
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
                <>
                <div className="grid gap-4 sm:grid-cols-2">
                  {catalogAttributes.length ? (
                    <>
                      {/* 类目动态属性：字段、候选值与需求等级均随 eBay 类目变化 */}
                      {catalogAttributes.map((row) => {
                        const localField = (row.local_field as LocalAspectField["field"] | null) || null
                        const rawValue = localField ? productDraft[localField] : extraAspectValues[row.name] || ""
                        // 识别值不一定是 eBay 英文枚举（如本地字段的中文值），匹配不上时直接展示原值
                        const matchedValue = row.values.find((item) => item.value === rawValue)
                        return (
                          <div key={row.name} className="space-y-2">
                            <Label htmlFor={`procurement-aspect-${row.name}`}>
                              {row.name_zh || row.name}
                              {row.required ? <span className="ml-0.5 text-red-500">*</span> : null}
                            </Label>
                            {row.values.length ? <SearchableSelect
                              id={`procurement-aspect-${row.name}`}
                              value={rawValue}
                              selectedLabel={
                                matchedValue
                                  ? matchedValue.value_zh
                                    ? `${matchedValue.value_zh}（${matchedValue.value}）`
                                    : matchedValue.value
                                  : rawValue || undefined
                              }
                              onValueChange={(value) => {
                                if (localField) {
                                  setProductDraft((current) => ({ ...current, [localField]: value }) as typeof current)
                                } else {
                                  setExtraAspectValues((current) => ({ ...current, [row.name]: value }))
                                }
                              }}
                              placeholder={`选择或输入${row.name_zh || row.name}`}
                              searchPlaceholder="搜索类目属性值，或直接输入"
                              loadOptions={dynamicAspectLoaders[row.name] ?? (async () => [])}
                              allowCustom
                              emptyText="无匹配值，输入后回车保留"
                            /> : <Input
                              id={`procurement-aspect-${row.name}`}
                              value={rawValue}
                              placeholder={`输入${row.name_zh || row.name}`}
                              onChange={(event) => {
                                const value = event.target.value
                                if (localField) setProductDraft((current) => ({ ...current, [localField]: value }) as typeof current)
                                else setExtraAspectValues((current) => ({ ...current, [row.name]: value }))
                              }}
                            />}
                          </div>
                        )
                      })}
                      {/* 本地商品资料补充项：该类目未映射为 eBay 属性的字段 */}
                      {leftoverLocalFields.map((meta) => renderLocalField(meta, true))}
                    </>
                  ) : (
                    <>
                      {LOCAL_ASPECT_FIELDS.map((meta) => renderLocalField(meta, false))}
                      {attributeNote ? (
                        <p className="text-xs leading-5 text-amber-600 sm:col-span-2">{attributeNote}</p>
                      ) : null}
                    </>
                  )}
                </div>
                <div className="grid gap-4 sm:grid-cols-2">
                  <div className="space-y-2">
                    <Label htmlFor="procurement-condition">
                      成色等级
                    </Label>
                    <FilterSelect
                      id="procurement-condition"
                      label="成色等级"
                      value={productDraft.conditionGrade}
                      onValueChange={(value) => setProductDraft((current) => ({ ...current, conditionGrade: value }))}
                      className="w-full"
                      options={[
                        { value: "", label: "选择成色" },
                        ...EBAY_CONDITION_OPTIONS.map((option) => ({ value: option.value, label: option.label })),
                      ]}
                    />
                  </div>
                  <div className="space-y-2 sm:col-span-2">
                    <Label htmlFor="procurement-defects">
                      瑕疵说明
                    </Label>
                    <textarea id="procurement-defects" value={productDraft.defects} onChange={(event) => setProductDraft((current) => ({ ...current, defects: event.target.value }))} placeholder="写明位置与程度，例如：内袋边缘轻微磨损（eBay 刊登时自动翻译为 Condition Description）" className={ENTRY_TEXTAREA_CLASS} />
                  </div>
                  <div className="space-y-2 sm:col-span-2">
                    <Label htmlFor="procurement-description">商品描述</Label>
                    <textarea
                      id="procurement-description"
                      value={productDraft.description}
                      onChange={(event) => setProductDraft((current) => ({ ...current, description: event.target.value }))}
                      placeholder="AI 将生成面向买家的商品介绍；可补充配件、适用场景或成色说明"
                      className={ENTRY_TEXTAREA_CLASS}
                    />
                  </div>
                </div>
                </>
              ) : aspectTab === "fen95" ? (
                <div className="space-y-3 rounded-lg border bg-muted/20 p-3">
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <Label>95分属性</Label>
                    <span className="text-xs text-muted-foreground">
                      挂售接口固定字段，不随类目变化；售价按挂售价格自动以 9 结尾
                    </span>
                  </div>
                  <div className="grid gap-3 sm:grid-cols-2">
                    <Fen95PublicFieldItems
                      values={fen95Public}
                      onChange={setFen95Public}
                      qualities={fen95Qualities}
                      idPrefix="procurement"
                    />
                    {fen95Attributes.map((row) => {
                      const optionLoader = fen95Loaders[String(row.id)]
                      return (
                        <div key={row.id} className="space-y-1.5">
                          <Label htmlFor={`procurement-fen95-${row.id}`}>
                            {row.name}
                            {row.is_required === 1 ? <span className="ml-0.5 text-red-500">*</span> : null}
                            <span className="ml-1 text-[10px] font-normal text-muted-foreground">
                              {row.property_type === 0 ? "销售属性" : "基础属性"}
                            </span>
                          </Label>
                          {row.value_options.length > 0 && optionLoader ? (
                            <SearchableSelect
                              id={`procurement-fen95-${row.id}`}
                              value={fen95PropertyValues[String(row.id)] ?? ""}
                              onValueChange={(value) =>
                                setFen95PropertyValues((current) => ({ ...current, [String(row.id)]: value }))
                              }
                              placeholder={`选择或输入${row.name}`}
                              searchPlaceholder="搜 索属性值，或直接输入"
                              loadOptions={optionLoader}
                              allowCustom
                              emptyText="无匹配值， 输入后回车保留"
                            />
                          ) : (
                            <Input
                              id={`procurement-fen95-${row.id}`}
                              value={fen95PropertyValues[String(row.id)] ?? ""}
                              placeholder="多个值用 英文逗号分隔"
                              onChange={(event) =>
                                setFen95PropertyValues((current) => ({
                                  ...current,
                                  [String(row.id)]: event.target.value,
                                }))
                              }
                            />
                          )}
                        </div>
                      )
                    })}
                  </div>
                  {fen95Attributes.length ? (
                    fen95Warning ? <p className="text-xs leading-5 text-amber-600">{fen95Warning}</p> : null
                  ) : (
                    <p className={cn("text-xs leading-5", fen95Warning ? "text-amber-600" : "text-muted-foreground")}>
                      {fen95Warning || "当前类目暂无 95 分属性"}
                    </p>
                  )}
                </div>
              ) : (
                <div className="space-y-3 rounded-lg border bg-muted/20 p-3">
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <Label>小程序属性</Label>
                    {/* <span className="text-xs text-muted-foreground">
                      同步接口固定字段，不随类目变化；标题、品牌（必填）、类目取商品资料，款式取自品牌关联的小程序款式库，售价按挂售价格自动转为分
                    </span> */}
                  </div>
                  <div className="grid gap-3 sm:grid-cols-2">
                    <div className="space-y-1.5 sm:col-span-2">
                      <Label htmlFor="procurement-mp-series">商品款式</Label>
                      <SearchableSelect
                        id="procurement-mp-series"
                        value={wechatMpAttrs.seriesId}
                        selectedLabel={wechatMpAttrs.seriesName || undefined}
                        emptyOptionLabel={productDraft.brandId ? MP_SERIES_NONE_LABEL : undefined}
                        disabled={!productDraft.brandId || mpSeriesLoading}
                        placeholder={productDraft.brandId ? "搜索并选择品牌关联的款式" : "请先选择商品品牌"}
                        searchPlaceholder="输入款式名称搜索"
                        emptyText={mpSeriesLoading ? "加载中…" : "该品牌暂无关联款式"}
                        loadOptions={mpSeriesLoader}
                        onValueChange={(value) => {
                          const matched = mpSeriesOptions.find((item) => item.id === value)
                          setWechatMpAttrs((current) => ({
                            ...current,
                            seriesId: value,
                            seriesName: value ? matched?.name ?? current.seriesName : "",
                          }))
                        }}
                      />
                      {!productDraft.brandId ? (
                        <p className="text-[11px] leading-snug text-muted-foreground">
                          款式数据来自商品品牌关联的小程序款式库，先选择品牌后可选
                        </p>
                      ) : mpSeriesLoading ? (
                        <p className="flex items-center gap-1.5 text-[11px] leading-snug text-muted-foreground">
                          <Loader2 className="size-3 animate-spin" aria-hidden />
                          正在加载品牌款式…
                        </p>
                      ) : mpSeries?.warning ? (
                        <p className="text-[11px] leading-snug text-amber-600">{mpSeries.warning}</p>
                      ) : mpSeriesOptions.length ? (
                        <p className="text-[11px] leading-snug text-muted-foreground">
                          {mpSeries?.miniprogram_brand?.name
                            ? `来自小程序品牌「${mpSeries.miniprogram_brand.name}」，共 ${mpSeriesOptions.length} 个款式`
                            : `共 ${mpSeriesOptions.length} 个款式`}
                        </p>
                      ) : mpSeries?.miniprogram_brand ? (
                        <p className="text-[11px] leading-snug text-muted-foreground">
                          小程序品牌「{mpSeries.miniprogram_brand.name || mpSeries.miniprogram_brand.id}」暂无款式，可在小程序后台品牌款式库维护
                        </p>
                      ) : null}
                    </div>
                    <div className="space-y-1.5">
                      <Label htmlFor="procurement-mp-condition">成色等级</Label>
                      <FilterSelect
                        id="procurement-mp-condition"
                        label="成色等级"
                        value={wechatMpAttrs.condition}
                        onValueChange={(value) =>
                          setWechatMpAttrs((current) => ({ ...current, condition: value }))
                        }
                        className="w-full"
                        options={[
                          { value: "", label: "选择成色等级" },
                          ...WECHAT_MP_CONDITION_OPTIONS.map((value) => ({ value, label: value })),
                        ]}
                      />
                      <p className="text-[11px] leading-snug text-muted-foreground">
                        与小程序商城成色等级一致，挂售时按此分值下发
                      </p>
                    </div>
                    <div className="space-y-3 rounded-md border bg-background/60 p-3 sm:col-span-2">
                      <div className="space-y-1">
                        <Label>规格参数</Label>
                        <p className="text-[11px] leading-snug text-muted-foreground">选择要填写的规格</p>
                      </div>
                      <div className="flex flex-wrap gap-x-5 gap-y-2">
                        {mpSpecLabels.map((label) => (
                          <label key={label} className="flex cursor-pointer items-center gap-2 text-sm">
                            <input
                              type="checkbox"
                              checked={wechatMpAttrs.specs.some((item) => item.label === label)}
                              onChange={() => toggleMpSpec(label)}
                              className="size-4 accent-primary"
                            />
                            {label}
                          </label>
                        ))}
                      </div>
                      <div>
                        <button
                          type="button"
                          className="text-sm text-primary hover:underline"
                          onClick={() => setMpCustomSpecOpen((current) => !current)}
                        >
                          {mpCustomSpecOpen ? "▾" : "▸"} 添加自定义规格
                        </button>
                        {mpCustomSpecOpen ? (
                          <div className="mt-2 flex flex-wrap items-center gap-2">
                            <Input
                              aria-label="规格名称"
                              value={mpCustomSpecName}
                              maxLength={32}
                              placeholder="规格名称，如：配件清单"
                              className="max-w-[240px]"
                              onChange={(event) => setMpCustomSpecName(event.target.value)}
                              onKeyDown={(event) => {
                                if (event.key === "Enter") {
                                  event.preventDefault()
                                  addMpCustomSpec()
                                }
                              }}
                            />
                            <Button type="button" variant="outline" size="sm" onClick={addMpCustomSpec}>
                              添加
                            </Button>
                          </div>
                        ) : null}
                      </div>
                      {wechatMpAttrs.specs.length ? (
                        <div className="grid gap-3 sm:grid-cols-2">
                          {wechatMpAttrs.specs.map((item) => (
                            <div key={item.label} className="space-y-1.5">
                              <Label htmlFor={`procurement-mp-spec-${item.label}`}>{item.label}</Label>
                              <Input
                                id={`procurement-mp-spec-${item.label}`}
                                value={item.value}
                                maxLength={512}
                                placeholder={`请输入${item.label}`}
                                onChange={(event) => updateMpSpecValue(item.label, event.target.value)}
                              />
                            </div>
                          ))}
                        </div>
                      ) : null}
                    </div>
                    <div className="space-y-1.5 sm:col-span-2">
                      <Label htmlFor="procurement-mp-accessories">配件清单</Label>
                      <textarea
                        id="procurement-mp-accessories"
                        value={wechatMpAttrs.accessories}
                        maxLength={1000}
                        placeholder="多个配件用逗号或换行分隔，如：防尘袋、肩带、原装盒"
                        className={ENTRY_TEXTAREA_CLASS}
                        onChange={(event) => setWechatMpAttrs((current) => ({ ...current, accessories: event.target.value }))}
                      />
                    </div>
                    <div className="space-y-1.5 sm:col-span-2">
                      <Label htmlFor="procurement-mp-defects">瑕疵说明</Label>
                      <textarea
                        id="procurement-mp-defects"
                        value={productDraft.defects}
                        placeholder="写明位置与程度，例如：内袋边缘轻微磨损"
                        className={ENTRY_TEXTAREA_CLASS}
                        onChange={(event) => setProductDraft((current) => ({ ...current, defects: event.target.value }))}
                      />
                    </div>
                    <div className="space-y-1.5 sm:col-span-2">
                      <Label htmlFor="procurement-mp-care-note">保养说明</Label>
                      <textarea
                        id="procurement-mp-care-note"
                        value={wechatMpAttrs.careNote}
                        maxLength={1000}
                        placeholder="如 避免暴晒、定期护理"
                        className={ENTRY_TEXTAREA_CLASS}
                        onChange={(event) => setWechatMpAttrs((current) => ({ ...current, careNote: event.target.value }))}
                      />
                    </div>
                  </div>
                </div>
              )}
            </div>
            ) : null}

            <div className="space-y-4">
              <h3 className="text-sm font-semibold">采购信息</h3>
              <div className="grid gap-4 sm:grid-cols-2">
                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <Label>供应商</Label>
                    {permissions.includes("menu.suppliers") && <Link href="/products/suppliers" className="text-xs text-muted-foreground hover:text-primary hover:underline">维护供应商</Link>}
                  </div>
                  <SearchableSelect
                    value={form.supplierId}
                    onValueChange={handleSupplierChange}
                    placeholder="搜索并选择供应商"
                    searchPlaceholder="输入供应商名称或联系人…"
                    loadOptions={loadSupplierOptions}
                    selectedLabel={form.supplierLabel || undefined}
                  />
                </div>
                <div className="space-y-2">
                  <Label htmlFor="procurement-contact">联系人（可选）</Label>
                  <Input id="procurement-contact" value={form.supplierContact} onChange={(event) => setForm((current) => ({ ...current, supplierContact: event.target.value }))} placeholder="姓名或电话" />
                </div>
              </div>

              <div className="grid gap-4 sm:grid-cols-2">
                <div className="space-y-2">
                  <Label htmlFor="procurement-quantity">采购数量</Label>
                  <Input id="procurement-quantity" type="number" min={1} step={1} value={form.quantity} onChange={(event) => setForm((current) => ({ ...current, quantity: event.target.value }))} />
                </div>
                <div className="space-y-2">
                  <Label htmlFor="procurement-cost">成本价</Label>
                  <Input id="procurement-cost" type="number" min={0} step="0.01" value={form.unitCost} onChange={(event) => setForm((current) => ({ ...current, unitCost: event.target.value }))} />
                </div>
                <div className="space-y-2">
                  <Label htmlFor="procurement-sale">参考售价</Label>
                  <Input id="procurement-sale" type="number" min={0} step="0.01" value={productDraft.salePrice} onChange={(event) => setProductDraft((current) => ({ ...current, salePrice: event.target.value }))} placeholder="0.00" />
                </div>
                <div className="space-y-2">
                  <Label htmlFor="procurement-currency">币种</Label>
                  <FilterSelect
                    id="procurement-currency"
                    label="币种"
                    value={form.currency}
                    highlight={false}
                    onValueChange={(value) => setForm((current) => ({ ...current, currency: value }))}
                    className="w-full"
                    options={["CNY", "USD"].map((code) => ({ value: code, label: code }))}
                  />
                </div>
              </div>

              <div className="grid gap-4 sm:grid-cols-2">
                <div className="space-y-2">
                  <Label htmlFor="procurement-expected">预计到货</Label>
                  <DatePicker id="procurement-expected" value={form.expectedAt} onValueChange={(value) => setForm((current) => ({ ...current, expectedAt: value }))} />
                </div>
                <div className="space-y-2">
                  <Label htmlFor="procurement-status">状态</Label>
                  <FilterSelect
                    id="procurement-status"
                    label="状态"
                    value={form.status}
                    highlight={false}
                    onValueChange={(value) => setForm((current) => ({ ...current, status: value as EditableStatus }))}
                    className="w-full"
                    options={[
                      { value: "ordered", label: "采购中", dot: "warning" },
                      { value: "draft", label: "草稿", dot: "muted" },
                    ]}
                  />
                </div>
              </div>

              <div className="space-y-2">
                <Label htmlFor="procurement-remark">备注（可选）</Label>
                <textarea
                  id="procurement-remark"
                  value={form.remark}
                  onChange={(event) => setForm((current) => ({ ...current, remark: event.target.value }))}
                  placeholder="到货要求、发票或付款说明..."
                  className="min-h-24 w-full rounded-md border bg-background px-3 py-2 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
                />
              </div>

              <div className="rounded-lg border bg-muted/25 px-4 py-3 text-sm">
                <span className="text-muted-foreground">采购合计</span>
                <span className="ml-2 font-semibold tabular-nums">{totalVisible ? money(previewTotal, form.currency) : "—"}</span>
              </div>
            </div>

            <div className="mt-auto flex gap-2 border-t pt-4">
              <Button type="button" variant="outline" className="flex-1" onClick={() => setDialogOpen(false)} disabled={saving}>取消</Button>
              <Button type="submit" className="flex-1" disabled={saving}>
                {saving ? <Loader2 className="size-4 animate-spin" /> : editing ? "保存修改" : "登记采购"}
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>

      <Dialog open={batchOpen} onOpenChange={setBatchOpen}>
        <DialogContent className="max-w-3xl gap-0 p-0" initialFocus={batchDialogTitleRef}>
          <DialogHeader className="border-b p-5 pr-10 pb-4">
            <DialogTitle ref={batchDialogTitleRef} tabIndex={-1}>批量采购</DialogTitle>
            <DialogDescription>
              请先选择类目，再上传商品图。一张图对应一件商品；新建草稿商品将归入所选类目。
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={submitBatch} className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto p-5">
            <div className="space-y-2">
              <Label>商品类目 <span className="text-destructive">*</span></Label>
              <CategorySearchSelect value={batchHeader.categoryId} onValueChange={(categoryId) => {
                setBatchHeader((current) => ({ ...current, categoryId }))
              }} rootCode={BAG_CATEGORY_ROOT_CODE} required />
              <p className="text-xs text-muted-foreground">用于本次批量采购中新建的商品</p>
            </div>
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <Label>供应商</Label>
                  {permissions.includes("menu.suppliers") && <Link href="/products/suppliers" className="text-xs text-muted-foreground hover:text-primary hover:underline">维护供应商</Link>}
                </div>
                <SearchableSelect
                  value={batchHeader.supplierId}
                  onValueChange={(value) => {
                    const option = supplierCache.current.get(value)
                    setBatchHeader((current) => ({
                      ...current,
                      supplierId: value,
                      supplierLabel: option?.name ?? (value ? current.supplierLabel : ""),
                      supplierContact: option ? (option.contact || "") : value ? current.supplierContact : "",
                    }))
                  }}
                  placeholder="搜索并选择供应商"
                  searchPlaceholder="输入供应商名称或联系人…"
                  loadOptions={loadSupplierOptions}
                  selectedLabel={batchHeader.supplierLabel || undefined}
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="batch-contact">联系人（可选）</Label>
                <Input
                  id="batch-contact"
                  value={batchHeader.supplierContact}
                  onChange={(event) => setBatchHeader((current) => ({ ...current, supplierContact: event.target.value }))}
                  placeholder="姓名或电话"
                />
              </div>
            </div>

            <div className="grid gap-4 sm:grid-cols-3">
              <div className="space-y-2">
                <Label htmlFor="batch-expected">预计到货</Label>
                <DatePicker id="batch-expected" value={batchHeader.expectedAt} onValueChange={(value) => setBatchHeader((current) => ({ ...current, expectedAt: value }))} />
              </div>
              <div className="space-y-2">
                <Label htmlFor="batch-status">状态</Label>
                <FilterSelect
                  id="batch-status"
                  label="状态"
                  value={batchHeader.status}
                  highlight={false}
                  onValueChange={(value) => setBatchHeader((current) => ({ ...current, status: value as EditableStatus }))}
                  className="w-full"
                  options={[
                    { value: "ordered", label: "采购中", dot: "warning" },
                    { value: "draft", label: "草稿", dot: "muted" },
                  ]}
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="batch-currency">币种</Label>
                <FilterSelect
                  id="batch-currency"
                  label="币种"
                  value={batchHeader.currency}
                  highlight={false}
                  onValueChange={(value) => setBatchHeader((current) => ({ ...current, currency: value }))}
                  className="w-full"
                  options={["CNY", "USD"].map((code) => ({ value: code, label: code }))}
                />
              </div>
            </div>

            <div className="space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <Label>采购明细</Label>
                <div className="flex gap-2">
                  <Button type="button" variant="outline" size="sm" className="gap-1.5" disabled={!batchHeader.categoryId || batchLines.length >= 50} render={<label />}>
                    <ImagePlus className="size-3.5" />
                    上传商品图
                    <input
                      type="file"
                      accept="image/jpeg,image/png,image/webp"
                      multiple
                      className="sr-only"
                      onChange={(event) => {
                        if (event.target.files) addBatchImages(event.target.files)
                        event.target.value = ""
                      }}
                    />
                  </Button>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    disabled={!batchHeader.categoryId || batchLines.length >= 50}
                    onClick={() => setBatchLines((current) => [...current, newBatchLine()])}
                  >
                    添加已有商品
                  </Button>
                </div>
              </div>
              {batchLines.length === 0 ? (
                <button
                  type="button"
                  disabled={!batchHeader.categoryId}
                  onClick={() => document.getElementById("batch-image-input")?.click()}
                  className="flex min-h-28 w-full flex-col items-center justify-center rounded-lg border border-dashed text-sm text-muted-foreground hover:bg-muted/30 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  <ImagePlus className="mb-2 size-5" />
                  {batchHeader.categoryId ? "上传多张商品图，一张图对应一件商品" : "请先选择商品类目"}
                </button>
              ) : null}
              <input
                id="batch-image-input"
                type="file"
                accept="image/jpeg,image/png,image/webp"
                multiple
                className="sr-only"
                onChange={(event) => {
                  if (event.target.files) addBatchImages(event.target.files)
                  event.target.value = ""
                }}
              />
              <div className="space-y-2">
                {batchLines.map((line, index) => (
                  <div key={line.key} className="space-y-2 rounded-lg border p-3">
                    <div className="grid gap-2 sm:grid-cols-[72px_minmax(0,1fr)_88px_120px_36px] sm:items-end">
                    <div className="relative flex size-[72px] items-center justify-center overflow-hidden rounded-md border bg-muted/30">
                      {line.imagePreview ? (
                        // eslint-disable-next-line @next/next/no-img-element
                        <img src={line.imagePreview} alt="" className="size-full object-cover" />
                      ) : (
                        <ImagePlus className="size-4 text-muted-foreground" />
                      )}
                      {line.uploading ? (
                        <span className="pointer-events-none absolute inset-0 flex items-center justify-center bg-black/40">
                          <Loader2 className="size-4 animate-spin text-white" />
                        </span>
                      ) : line.uploadError ? (
                        <span className="pointer-events-none absolute inset-0 flex items-center justify-center bg-red-950/60 px-1 text-center text-[10px] leading-tight text-white">上传失败</span>
                      ) : null}
                    </div>
                    <div className="space-y-1">
                      <span className="flex items-center text-sm font-medium leading-none text-muted-foreground">商品 {index + 1}</span>
                      {line.imageFile && !line.productId ? (
                        <Input
                          aria-label={`商品 ${index + 1} 名称`}
                          value={line.title}
                          onChange={(event) => updateBatchLine(line.key, { title: event.target.value })}
                          placeholder="商品名称"
                        />
                      ) : (
                        <SearchableSelect
                          value={line.productId}
                          onValueChange={(value) => handleBatchProductChange(line.key, value)}
                          placeholder="搜索已有商品"
                          searchPlaceholder="输入商品名称或编号…"
                          loadOptions={loadProductOptions}
                          selectedLabel={line.productLabel || undefined}
                        />
                      )}
                    </div>
                    <div className="space-y-1">
                      <Label htmlFor={`batch-qty-${line.key}`}>数量</Label>
                      <Input
                        id={`batch-qty-${line.key}`}
                        type="number"
                        min={1}
                        step={1}
                        value={line.quantity}
                        onChange={(event) => updateBatchLine(line.key, { quantity: event.target.value })}
                      />
                    </div>
                    <div className="space-y-1">
                      <Label htmlFor={`batch-cost-${line.key}`}>单价</Label>
                      <Input
                        id={`batch-cost-${line.key}`}
                        type="number"
                        min={0}
                        step="0.01"
                        value={line.unitCost}
                        onChange={(event) => updateBatchLine(line.key, { unitCost: event.target.value })}
                      />
                    </div>
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon"
                      className="text-muted-foreground"
                      aria-label={`移除第 ${index + 1} 行`}
                      onClick={() => setBatchLines((current) => {
                        const target = current.find((item) => item.key === line.key)
                        if (target) {
                          if (target.imagePreview) URL.revokeObjectURL(target.imagePreview)
                          void deleteDraftImage(target.imageKey)
                        }
                        return current.filter((item) => item.key !== line.key)
                      })}
                    >
                      <Trash2 className="size-4" />
                    </Button>
                    </div>
                    {line.imageFile && !line.productId && (line.recognizing || line.summary) ? (
                      <p className="flex items-center gap-1 truncate text-xs text-muted-foreground">
                        {line.recognizing ? (<><Loader2 className="size-3 animate-spin" />正在识别</>) : line.summary}
                      </p>
                    ) : null}
                  </div>
                ))}
              </div>
            </div>

            <div className="space-y-2">
              <Label htmlFor="batch-remark">备注（可选）</Label>
              <textarea
                id="batch-remark"
                value={batchHeader.remark}
                onChange={(event) => setBatchHeader((current) => ({ ...current, remark: event.target.value }))}
                placeholder="到货要求、发票或付款说明..."
                className="min-h-20 w-full rounded-md border bg-background px-3 py-2 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
              />
            </div>

            <div className="rounded-lg border bg-muted/25 px-4 py-3 text-sm">
              <span className="text-muted-foreground">采购合计</span>
              <span className="ml-2 font-semibold tabular-nums">
                {money(
                  batchLines.reduce((sum, line) => {
                    const quantity = Number(line.quantity)
                    const unitCost = Number(line.unitCost)
                    if ((!line.productId && !line.imageFile) || !Number.isFinite(quantity) || !Number.isFinite(unitCost)) return sum
                    return sum + quantity * unitCost
                  }, 0),
                  batchHeader.currency,
                )}
              </span>
              <span className="ml-3 text-muted-foreground">
                {batchLines.filter((line) => line.productId || line.imageFile).length} 件商品
              </span>
            </div>

            <div className="mt-auto flex gap-2 border-t pt-4">
              <Button type="button" variant="outline" className="flex-1" onClick={() => setBatchOpen(false)} disabled={batchSaving}>取消</Button>
              <Button type="submit" className="flex-1" disabled={batchSaving}>
                {batchSaving ? <Loader2 className="size-4 animate-spin" /> : "登记批量采购"}
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  )
}
