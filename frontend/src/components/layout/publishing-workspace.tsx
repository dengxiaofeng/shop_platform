"use client"

import Image from "next/image"
import Link from "next/link"
import { useRouter, useSearchParams } from "next/navigation"
import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react"
import { AlertCircle, Check, ChevronRight, CircleHelp, ExternalLink, Globe, ImagePlus, Languages, Loader2, Search, Store } from "lucide-react"
import { toast } from "sonner"
import { api, apiForm } from "@/lib/api"
import { listingSyncHint } from "@/lib/listing-sync"
import { stripHtmlText, type ListingTemplatePayload } from "@/lib/listing-template"
import { parsePublishProductIds } from "@/lib/publishing-nav"
import { ProductThumbnail } from "@/components/layout/product-workspace"
import { useConfirm } from "@/components/layout/confirm-provider"
import { emptyFen95PublicValues, Fen95PublicFieldItems, fen95PublicFromApi, fen95PublicPayload, type Fen95PublicApi, type Fen95PublicValues, type Fen95QualityOption } from "@/components/layout/fen95-public-fields"
import { usePermissions } from "@/components/layout/permissions-context"
import { ENTRY_TEXTAREA_CLASS } from "@/components/layout/product-entry-ui"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { FilterSelect } from "@/components/ui/filter-select"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { SearchableSelect, type SearchableSelectOption } from "@/components/ui/searchable-select"
import { cn } from "@/lib/utils"

type Account = { id: number; name: string; status: string; health: string; currency: string; market: string | null }
type Platform = { id: number; code: string; name: string; enabled: boolean; mode: string; automation_enabled: boolean; accounts: Account[] }
type Overview = { platforms: Platform[]; summary: { available_owned: number; image_ready_owned: number; connected_accounts: number; draft_listings: number; active_listings: number } }
type Product = {
  id: number
  sku_id: number | null
  title: string
  product_no: string
  brand: string | null
  category?: string | null
  category_id?: number | null
  series?: string | null
  color?: string | null
  material?: string | null
  specification?: string | null
  condition?: string | null
  sku_code?: string | null
  has_image: boolean
  cost_price: string | null
  sale_price: string | null
  lifecycle_status: string
  description?: string | null
  /** 已保存的 95分属性值（键为属性 id），挂售时作为默认值带出 */
  fen95_properties?: Record<string, string>
  /** 已保存的 95分公共属性（成色/尺码/配件/货号等） */
  fen95_public?: Fen95PublicApi
  /** 已保存的 eBay 类目属性（键为属性名，值为数组），挂售时作为默认值带出 */
  ebay_aspects?: Record<string, string[]>
  article_no?: string | null
  model_name?: string | null
}
type Products = { items: Product[]; total: number; page: number; page_size: number }
type Fen95AuditInfo = {
  status?: number | string
  key?: string
  label?: string
  reason?: string
  retrieve_info?: unknown
  source?: string
  received_at?: string
}
/** 95分最近一次核对返回的产品状态（3.2）与审核状态（3.3） */
type Fen95RemoteStatusInfo = {
  goods_info_status?: number | string | null
  goods_info_status_label?: string
  product_status?: number | string | null
  product_status_key?: string
  product_status_label?: string
  audit_status?: number | string | null
  audit_status_key?: string
  audit_status_label?: string
  synced_at?: string
}

type Fen95ListingFields = Fen95PublicApi & {
  goods_sn?: string
  title?: string
  price?: number | string
  first_img?: string
  general_imgs?: string[]
  brand_id?: number | string
  l1_category_id?: number | string
  l2_category_id?: number | string
  property_list?: { id?: number; name?: string; property_type?: number; value?: string }[]
  [key: string]: unknown
}

type WechatMpSpecItem = { label: string; value: string }

type WechatMpListingFields = {
  title?: string
  price?: string | number
  cover?: string
  images?: string[]
  brand_id?: number | null
  brand_name?: string
  category_id?: string
  category_name?: string
  series_id?: string
  series_name?: string
  condition?: string
  specs?: WechatMpSpecItem[]
  accessories?: string
  care_note?: string
  defects?: string
  material?: string
  size?: string
  authenticated?: boolean | null
}

/** 品牌关联的小程序款式库（来自小程序开放接口） */
type MiniprogramSeriesResult = {
  brand_id: number
  miniprogram_brand: { id: string; name: string } | null
  list: { id: string; name: string }[]
  warning: string
}

/** 小程序商城后台的成色等级（Rank）选项 */
const WECHAT_MP_CONDITION_OPTIONS = ["9.8", "9.5", "9.0", "8.5"] as const
/** 小程序商品款式未选时的默认选项（不关联款式） */
const MP_SERIES_NONE_LABEL = "暂不关联款式"
/** 小程序商城后台预置的规格参数项 */
const WECHAT_MP_PRESET_SPECS = ["颜色", "材质", "尺寸", "序列号", "生产年份"] as const

const MAX_FEN95_LISTING_IMAGES = 15
const MAX_WECHAT_MP_LISTING_IMAGES = 20

type Fen95EditState = {
  listing: Listing
  title: string
  price: string
  firstImg: string
  generalImgs: string[]
  publicValues: Fen95PublicValues
  /** 95分类目属性（销售属性/基础属性）填写值，key 为属性 id */
  propertyValues: Record<string, string>
}

type WechatMpEditState = {
  listing: Listing
  title: string
  price: string
  cover: string
  images: string[]
  brandId: string
  brandName: string
  categoryName: string
  seriesId: string
  seriesName: string
  condition: string
  specs: WechatMpSpecItem[]
  accessories: string
  careNote: string
  defects: string
  material: string
  size: string
}

type Listing = {
  id: number
  product_id: number
  product_title: string
  product_no: string
  has_image?: boolean
  platform: string
  platform_code?: string
  shop: string
  account_id?: number
  sku_id?: number
  desired_status: string
  remote_status: string
  price: string
  currency: string
  external_listing_id: string | null
  external_sku?: string | null
  ebay_offer_id?: string | null
  ebay_listing_id?: string | null
  ebay_view_item_url?: string | null
  /** 95分最近一次审核结果（4.6 回调 / 商品审核事件） */
  fen95_audit?: Fen95AuditInfo | null
  /** 95分最近一次核对的产品状态（3.2）与审核状态（3.3）快照 */
  fen95_remote_status?: Fen95RemoteStatusInfo | null
  /** 95分最近一次提交/挂售使用的字段快照（修改信息表单回填） */
  fen95_fields?: Fen95ListingFields
  /** 95分是否允许修改信息（已下架 / 审核中退回修改） */
  fen95_editable?: boolean
  fen95_edit_label?: string
  /** 小程序最近一次挂售使用的字段快照（修改信息表单回填） */
  wechat_mp_fields?: WechatMpListingFields
  /** 小程序是否允许修改信息（在售 / 已下架） */
  wechat_mp_editable?: boolean
  wechat_mp_edit_label?: string
  published_at?: string | null
  delisted_at?: string | null
  last_error?: string | null
  needs_sync?: boolean
  sync_fields?: string[]
  sync_marked_at?: string | null
  updated_at: string | null
}
type Listings = {
  items: Listing[]
  total: number
  page?: number
  page_size?: number
  platforms?: { code: string; name: string }[]
}
type ProductDetail = {
  id: number
  title: string
  product_no: string
  brand: string | null
  category?: string | null
  category_id?: number | null
  series?: string | null
  article_no?: string | null
  model_name?: string | null
  color?: string | null
  material?: string | null
  specification?: string | null
  condition?: string | null
  description?: string | null
  lifecycle_status: string
  images?: { id: number }[]
  skus?: { id: number; sale_price: string; cost_price: string; code?: string }[]
  fen95_properties?: Record<string, string>
  /** 已保存的 95分公共属性（成色/尺码/配件/货号等） */
  fen95_public?: Fen95PublicApi
  ebay_aspects?: Record<string, string[]>
}

type ListingDraft = {
  price: string
  titleZh: string
  titleEn: string
  descriptionEn: string
  descriptionZh: string
  brandEn: string
  listingImageUrls: string[]
  fen95Properties: Record<string, string>
  /** 95分公共属性草稿（成色/尺码/配件/货号等） */
  fen95Public: Fen95PublicValues
  ebayCategoryId: string
  ebayCategoryLabel: string
  ebayAspects: Record<string, string>
}

type Fen95PropertyRow = {
  id: number
  name: string
  property_type: number
  value_options: string
  is_required: number
}

type Fen95PropertyMeta = {
  loading: boolean
  error: string
  childCategoryId: number | null
  list: Fen95PropertyRow[]
  /** 当前类目业务线的成色候选 */
  qualities: Fen95QualityOption[]
}

type EbayAspectRow = {
  name: string
  name_zh?: string | null
  required: boolean
  usage: string
  data_type: string
  mode: string
  values: string[]
  values_zh?: Record<string, string> | null
  synced_at: string | null
  /** 属性对应的本地商品字段（系列/货号/型号/颜色/材质/规格/成色），用于挂售时预填 */
  local_field?: string | null
}

type EbayAspectMeta = {
  loading: boolean
  error: string
  list: EbayAspectRow[]
}

function aspectRowNeedsTranslation(row: EbayAspectRow) {
  return (
    !row.name_zh ||
    (Array.isArray(row.values) && row.values.some((value) => !(row.values_zh && row.values_zh[value])))
  )
}

function aspectsNeedTranslation(rows: EbayAspectRow[]) {
  return rows.some(aspectRowNeedsTranslation)
}

type EbayCategoryOptionRow = {
  category_id: string
  name: string
  name_zh?: string | null
  path: string
  path_zh?: string | null
  is_leaf: boolean
}

/** 本地类目 → 默认 eBay 类目映射（挂售表单自动预填） */
type EbayCategoryMappingRow = {
  ebay_category_id: string
  ebay_category_name: string
  ebay_category_name_zh?: string
  ebay_category_path?: string
  ebay_category_path_zh?: string
}

/** 上次挂售提交内容快照（再次挂售时回填表单） */
type PublishSnapshot = {
  account_id: number
  sku_id: number
  platform_product_id: number
  desired_status: string
  remote_status: string
  ebay_listing_id: string | null
  ebay_view_item_url: string | null
  title_en: string | null
  description_en: string | null
  description_html: string | null
  price: string | null
  category_id: string | null
  category_name: string | null
  category_name_zh: string | null
  aspects: Record<string, string[]> | null
  image_urls: string[] | null
}

const CJK_PATTERN = /[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff]/

const statusLabels: Record<string, string> = {
  draft: "草稿",
  publishing: "挂售中",
  active: "已挂售",
  sold: "已售",
  ordered: "已下单",
  inactive: "已下架",
  failed: "失败",
  unknown: "待核对",
  pending: "待同步",
  listed: "已挂售",
  delisted: "已下架",
}

function listingIsInactive(item: Listing) {
  return item.desired_status === "inactive" || item.remote_status === "inactive" || item.remote_status === "delisted"
}

function listingFen95Returned(item: Listing) {
  return (
    item.platform_code === "fen95" &&
    item.remote_status === "failed" &&
    String(item.fen95_audit?.status ?? "") === "3"
  )
}

function listingFen95FailedRejected(item: Listing) {
  return (
    item.platform_code === "fen95" &&
    item.remote_status === "failed" &&
    String(item.fen95_audit?.status ?? "") === "2"
  )
}

/** 95分平台状态文案：产品状态按 3.2（已上架/待定/已下架/已售出），审核状态按 3.3 */
function listingFen95StatusLabel(item: Listing): string {
  if (item.platform_code !== "fen95") return statusLabels[item.remote_status] || item.remote_status
  const auditStatus = String(item.fen95_audit?.status ?? item.fen95_remote_status?.audit_status ?? "")
  if (listingFen95Returned(item)) return "审核中退回修改"
  if (item.remote_status === "failed") {
    if (listingFen95FailedRejected(item)) return "审核不通过"
    return statusLabels[item.remote_status] || item.remote_status
  }
  if (item.remote_status === "publishing" || item.remote_status === "pending") {
    // 提交后在 95分 App 为「待上架」，约 24 小时审核通过后才变为已上架
    if (auditStatus === "1") return "待定"
    return "待审核"
  }
  if (item.remote_status === "active" || item.remote_status === "listed") return "已上架"
  if (item.remote_status === "inactive" || item.remote_status === "delisted") return "已下架"
  if (item.remote_status === "sold") return "已售出"
  if (item.remote_status === "ordered") return "已下单"
  return statusLabels[item.remote_status] || item.remote_status
}

/** 95分平台状态提示：展示 3.2 产品状态 / 3.3 审核状态快照 */
function listingFen95StatusHint(item: Listing): string | undefined {
  if (item.platform_code !== "fen95") return undefined
  const remote = item.fen95_remote_status
  const audit = item.fen95_audit
  // 审核状态优先展示 webhook 实时通知（fen95_audit），否则用定时核对快照
  const auditLabel = audit?.label || remote?.audit_status_label
  const auditCode = audit?.label ? audit.status : remote?.audit_status
  const parts: string[] = []
  if (remote) {
    if (remote.product_status_label) {
      parts.push(`产品状态：${remote.product_status_label}${remote.product_status !== undefined && remote.product_status !== null ? `（${remote.product_status}）` : ""}`)
    } else if (remote.goods_info_status_label) {
      parts.push(`产品状态：${remote.goods_info_status_label}`)
    }
  }
  if (auditLabel) {
    parts.push(`审核状态：${auditLabel}${auditCode !== undefined && auditCode !== null ? `（${auditCode}）` : ""}`)
  }
  if (remote?.synced_at) parts.push(`核对于 ${formatListingTime(remote.synced_at)}`)
  if (audit?.reason && (listingFen95Returned(item) || listingFen95FailedRejected(item))) {
    parts.push(`原因：${audit.reason}`)
  }
  return parts.length ? parts.join(" · ") : undefined
}

function listingFen95Editable(item: Listing) {
  if (item.platform_code !== "fen95") return false
  if (listingIsInactive(item) || listingFen95Returned(item)) return true
  return Boolean(item.fen95_editable)
}

function listingWechatMpEditable(item: Listing) {
  return item.platform_code === "wechat_mp" && Boolean(item.wechat_mp_editable)
}

function listingWechatMpEditLabel(item: Listing) {
  if (item.wechat_mp_edit_label) return item.wechat_mp_edit_label
  return listingIsInactive(item) ? "已下架" : "在售"
}

function listingFen95EditLabel(item: Listing) {
  if (listingFen95Returned(item)) return "审核中退回修改"
  if (listingIsInactive(item)) return "已下架"
  return item.fen95_edit_label || ""
}

function listingCanUnpublish(item: Listing) {
  if (listingIsInactive(item)) return false
  const remote = (item.remote_status || "").toLowerCase()
  return ["active", "pending", "failed", "unknown", "listed"].includes(remote)
}

function formatListingTime(value: string | null | undefined) {
  if (!value) return "—"
  return value.slice(0, 16).replace("T", " ")
}

const PLATFORM_HINT: Record<string, string> = {
  wechat_mp: "中文标题与 CNY 售价，同步至小程序店铺。",
  fen95: "自动带出商品 95分类目/品牌/成色（成色按类目业务线映射），价格自动调整为 9 结尾；需至少 2 张 https 图；挂售表单按类目自动加载商品属性（property_list，必填项需填写），可在商品属性 fen95_publish 覆盖其它字段。",
  ebay: "英文标题与描述、USD 售价；类目可在下方搜索选择（建议先到平台管理 → eBay 类目同步类目树并维护映射），必填属性会随类目自动加载。",
}

// 挂售可选平台；红布林暂不开放挂售（平台管理入口保留）
const SELL_PLATFORM_CODES = ["wechat_mp", "fen95", "ebay"] as const
const LIST_PLATFORM_OPTIONS = [
  { value: "all", label: "全部平台" },
  { value: "fen95", label: "95分" },
  { value: "wechat_mp", label: "微信小程序" },
  { value: "ebay", label: "eBay" },
] as const

function isSellPlatformCode(code: string): boolean {
  return (SELL_PLATFORM_CODES as readonly string[]).includes(code)
}

function draftKey(productId: number, accountId: number) {
  return `${productId}:${accountId}`
}

function emptyListingDraft(product: Product, partial?: Partial<ListingDraft>): ListingDraft {
  return {
    price: "",
    titleZh: product.title,
    titleEn: "",
    descriptionEn: "",
    descriptionZh: "",
    brandEn: ebayBrandFromProduct(product.brand),
    listingImageUrls: [],
    fen95Properties: { ...(product.fen95_properties ?? {}) },
    fen95Public: fen95PublicFromApi(product.fen95_public),
    ebayCategoryId: "",
    ebayCategoryLabel: "",
    ebayAspects: savedEbayAspects(product),
    ...partial,
  }
}

/** 已保存的 eBay 类目属性（{属性名: [值]}）→ 草稿的 {属性名: 值}，挂售时默认带出 */
function savedEbayAspects(product: Product): Record<string, string> {
  const result: Record<string, string> = {}
  for (const [name, values] of Object.entries(product.ebay_aspects ?? {})) {
    const text = (
      Array.isArray(values)
        ? values.map((value) => String(value ?? "").trim()).find(Boolean)
        : String(values ?? "").trim()
    ) || ""
    if (name.trim() && text) result[name] = text
  }
  return result
}

/** 本地商品字段 → 类目属性预填值（字段由后端按当前类目属性动态分配） */
function aspectLocalFieldValue(product: Product, field: string | null | undefined): string {
  switch (field) {
    case "articleNo":
      return (product.article_no || "").trim()
    case "modelName":
      return (product.model_name || "").trim()
    case "series":
      return (product.series || "").trim()
    case "color":
      return (product.color || "").trim()
    case "material":
      return (product.material || "").trim()
    case "specification":
      return (product.specification || "").trim()
    case "conditionGrade":
      return (product.condition || "").trim()
    default:
      return ""
  }
}

/** 本地字段值匹配到 eBay 属性可选值：英文精确 → 中文对应 → 包含取最短；无枚举时按原文 */
function matchAspectValue(row: EbayAspectRow, raw: string): string {
  const text = raw.trim()
  if (!text) return ""
  const options = Array.isArray(row.values) ? row.values : []
  if (!options.length) return text
  const lowered = text.toLowerCase()
  const exact = options.find((option) => option.toLowerCase() === lowered)
  if (exact) return exact
  const valuesZh = row.values_zh && typeof row.values_zh === "object" ? row.values_zh : {}
  const byZh = options.find((option) => (valuesZh[option] || "").trim() === text)
  if (byZh) return byZh
  const contained = options.filter((option) => option.toLowerCase().includes(lowered))
  if (contained.length) return contained.reduce((best, option) => (option.length < best.length ? option : best))
  return ""
}

function hasCjk(text: string) {
  return CJK_PATTERN.test(text)
}

/** 商品品牌 → eBay 英文品牌：拆分「CHANEL | 香奈儿」等多语言写法，优先取不含中文的片段 */
function ebayBrandFromProduct(brand: string | null | undefined): string {
  const raw = (brand || "").trim()
  if (!raw) return ""
  for (const part of raw.split(/[|｜/／、,，;；]+/)) {
    const text = part.trim()
    if (text && !hasCjk(text)) return text
  }
  // 无分隔符或全部含中文：剔除中文字符，保留拉丁字母
  return raw.replace(/[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff]+/g, " ").replace(/\s+/g, " ").trim()
}

function isEbayPlatform(code: string | undefined) {
  return code === "ebay"
}

function defaultProductPrice(product: Product) {
  for (const raw of [product.sale_price, product.cost_price]) {
    const text = raw?.trim()
    if (!text) continue
    const amount = Number(text)
    if (Number.isFinite(amount) && amount > 0) return text
  }
  return ""
}

/** 商品 CNY 售价 → eBay 美元定价：按 1 USD = rate CNY 换算，保留两位小数 */
function convertCnyToUsd(price: string, usdCnyRate: number): string {
  const amount = Number(price)
  if (!Number.isFinite(amount) || amount <= 0 || !Number.isFinite(usdCnyRate) || usdCnyRate <= 0) return ""
  return (amount / usdCnyRate).toFixed(2)
}

function formatProductReferencePrice(product: Product) {
  const price = defaultProductPrice(product)
  if (!price) return null
  const amount = Number(price)
  if (!Number.isFinite(amount)) return null
  return `CNY ${amount.toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 4 })}`
}

function productFromDetail(detail: ProductDetail): Product {
  const sku = detail.skus?.[0]
  return {
    id: detail.id,
    sku_id: sku?.id ?? null,
    title: detail.title,
    product_no: detail.product_no,
    brand: detail.brand,
    category: detail.category ?? null,
    category_id: detail.category_id ?? null,
    series: detail.series ?? null,
    article_no: detail.article_no ?? null,
    model_name: detail.model_name ?? null,
    color: detail.color ?? null,
    material: detail.material ?? null,
    specification: detail.specification ?? null,
    condition: detail.condition ?? null,
    sku_code: sku?.code ?? null,
    description: detail.description ?? null,
    has_image: Boolean(detail.images?.length),
    cost_price: sku?.cost_price ?? null,
    sale_price: sku?.sale_price ?? null,
    lifecycle_status: detail.lifecycle_status,
    fen95_properties: detail.fen95_properties ?? {},
    fen95_public: detail.fen95_public ?? {},
    ebay_aspects: detail.ebay_aspects ?? {},
  }
}

function productAttributeEntries(product: Product) {
  return [
    { label: "类目", value: product.category },
    { label: "品牌", value: product.brand },
    { label: "系列", value: product.series },
    { label: "颜色", value: product.color },
    { label: "材质", value: product.material },
    { label: "规格", value: product.specification },
    { label: "成色", value: product.condition },
    { label: "SKU", value: product.sku_code },
  ].filter((row): row is { label: string; value: string } => Boolean(row.value?.trim()))
}

function ProductAttributeChips({ product, className }: { product: Product; className?: string }) {
  const entries = productAttributeEntries(product)
  if (!entries.length) return null
  return (
    <div className={cn("flex flex-wrap gap-1.5", className)}>
      {entries.map((entry) => (
        <span
          key={entry.label}
          className="inline-flex max-w-full items-baseline gap-1 rounded-md border border-border/70 bg-muted/25 px-1.5 py-0.5 text-[11px] leading-snug"
        >
          <span className="shrink-0 text-muted-foreground">{entry.label}</span>
          <span className="wrap-break-word text-foreground">{entry.value}</span>
        </span>
      ))}
    </div>
  )
}

const PRODUCT_PAGE_SIZE = 20

function EbayCategorySearchSelect({
  value,
  selectedLabel,
  disabled,
  onSelect,
}: {
  value: string
  selectedLabel?: string
  disabled?: boolean
  onSelect: (value: string, label: string) => void
}) {
  const optionsRef = useRef<SearchableSelectOption[]>([])
  const loadOptions = useCallback(async (query: string): Promise<SearchableSelectOption[]> => {
    // scope=bags：挂售只允许选箱包业务类目（女包/钱包/包配饰/男包/行李箱）
    const params = new URLSearchParams({ limit: "20", zh: "1", scope: "bags" })
    if (query.trim()) params.set("q", query.trim())
    try {
      const response = await api<{ items: EbayCategoryOptionRow[] }>(`/platforms/ebay/categories/search?${params}`)
      if (response.code !== 0 || !response.data) return []
      const items = (Array.isArray(response.data.items) ? response.data.items : [])
        .filter((row) => row.is_leaf)
        .map((row) => {
          const zh = (row.name_zh || "").trim()
          const zhPath = (row.path_zh || "").trim()
          return {
            value: row.category_id,
            label: zh ? `${zh}｜${row.name}（${row.category_id}）` : `${row.name}（${row.category_id}）`,
            hint: [zhPath, row.path].filter(Boolean).join(" ｜ ") || undefined,
          }
        })
      optionsRef.current = items
      return items
    } catch {
      return []
    }
  }, [])
  return (
    <SearchableSelect
      value={value}
      selectedLabel={selectedLabel || undefined}
      disabled={disabled}
      placeholder="搜索箱包类目（可留空）"
      searchPlaceholder="输入类目名称，如 Handbags、Wallet、Luggage"
      emptyText="无匹配箱包类目；请先在「eBay 类目」页同步类目树"
      loadOptions={loadOptions}
      onValueChange={(next) => {
        const label = optionsRef.current.find((option) => option.value === next)?.label || ""
        onSelect(next, label)
      }}
    />
  )
}

function EbayAspectField({
  idBase,
  row,
  value,
  onChange,
  onOpen,
}: {
  idBase: string
  row: EbayAspectRow
  value: string
  onChange: (value: string) => void
  /** 下拉展开时回调，用于按需补译该属性的中文 */
  onOpen?: () => void
}) {
  const options = useMemo(() => (Array.isArray(row.values) ? row.values : []), [row.values])
  const valuesZh = useMemo(
    () => (row.values_zh && typeof row.values_zh === "object" ? row.values_zh : {}),
    [row.values_zh],
  )
  const nameZh = (row.name_zh || "").trim()
  const loadOptions = useCallback(
    async (query: string): Promise<SearchableSelectOption[]> => {
      const text = query.trim().toLowerCase()
      return options
        .filter((option) => {
          if (!text) return true
          return option.toLowerCase().includes(text) || (valuesZh[option] || "").toLowerCase().includes(text)
        })
        .slice(0, 200)
        .map((option) => {
          const optionZh = (valuesZh[option] || "").trim()
          return { value: option, label: optionZh ? `${optionZh}（${option}）` : option }
        })
    },
    [options, valuesZh],
  )
  const valueZh = (valuesZh[value] || "").trim()
  const selectedLabel = value ? (valueZh ? `${valueZh}（${value}）` : value) : undefined
  return (
    <div className="space-y-1.5">
      <Label htmlFor={idBase}>
        {nameZh ? `${nameZh}（${row.name}）` : row.name}
        {row.required ? <span className="ml-0.5 text-destructive">*</span> : null}
        <span className="ml-1 text-[10px] font-normal text-muted-foreground">
          {row.usage === "REQUIRED" ? "必填" : row.usage === "RECOMMENDED" ? "建议" : "可选"}
        </span>
      </Label>
      {options.length ? (
        <SearchableSelect
          id={idBase}
          value={value}
          selectedLabel={selectedLabel}
          placeholder="不填写"
          searchPlaceholder="输入中文或英文搜索"
          emptyText="无匹配选项"
          loadOptions={loadOptions}
          onValueChange={onChange}
          onOpenChange={(next) => {
            if (next) onOpen?.()
          }}
        />
      ) : (
        <Input id={idBase} value={value} onChange={(event) => onChange(event.target.value)} placeholder="填写属性值" />
      )}
    </div>
  )
}

function Step({ number, title, hint, children }: { number: number; title: string; hint: string; children: React.ReactNode }) {
  return (
    <section className="rounded-xl border bg-card shadow-xs">
      <div className="flex items-center gap-3 border-b bg-muted/20 px-5 py-4">
        <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-foreground text-sm font-semibold text-background">{number}</span>
        <div>
          <h2 className="text-sm font-semibold">{title}</h2>
          <p className="mt-0.5 text-xs text-muted-foreground">{hint}</p>
        </div>
      </div>
      <div className="p-5">{children}</div>
    </section>
  )
}

function PlatformLangBadge({ code }: { code: string }) {
  if (isEbayPlatform(code)) {
    return (
      <span className="inline-flex items-center gap-1 rounded-md border border-sky-200/80 bg-sky-50 px-2 py-0.5 text-[11px] font-medium text-sky-900 dark:border-sky-900/50 dark:bg-sky-950/50 dark:text-sky-100">
        <Globe className="size-3" />
        English
      </span>
    )
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-md border border-border bg-muted/40 px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
      <Languages className="size-3" />
      中文
    </span>
  )
}

/** 95分类目属性的 value_options：英文/中文逗号分隔的候选值 */
function fen95PropertyValueOptions(raw: string): string[] {
  return raw
    .replace(/，/g, ",")
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean)
}

/** 95分类目属性值输入：有候选值时下拉单选，否则自由输入（多个值英文逗号分隔） */
function Fen95PropertyValueField({
  row,
  id,
  value,
  onChange,
}: {
  row: Fen95PropertyRow
  id: string
  value: string
  onChange: (value: string) => void
}) {
  const options = useMemo(() => fen95PropertyValueOptions(row.value_options), [row.value_options])
  const loadOptions = useCallback(
    async (query: string): Promise<SearchableSelectOption[]> => {
      const text = query.trim().toLowerCase()
      return options
        .filter((option) => !text || option.toLowerCase().includes(text))
        .slice(0, 50)
        .map((option) => ({ value: option, label: option }))
    },
    [options],
  )
  if (!options.length) {
    return (
      <Input
        id={id}
        value={value}
        placeholder="多个值用英文逗号分隔"
        onChange={(event) => onChange(event.target.value)}
      />
    )
  }
  return (
    <SearchableSelect
      id={id}
      value={value}
      onValueChange={onChange}
      placeholder={`选择${row.name}`}
      searchPlaceholder="搜索选项"
      emptyText="无匹配选项"
      loadOptions={loadOptions}
    />
  )
}

export function PublishingWorkspace({ pathname }: { pathname: string }) {
  const router = useRouter()
  const searchParams = useSearchParams()
  const permissions = usePermissions()
  const confirm = useConfirm()
  const canUnpublish = permissions.includes("publishing.unpublish")
  const presetProductId = Number(searchParams.get("product_id") || "") || null
  const presetProductIds = useMemo(
    () => parsePublishProductIds(searchParams, presetProductId),
    [searchParams, presetProductId],
  )
  const presetPlatformRaw = (searchParams.get("platform") || searchParams.get("platform_code") || "").trim()
  // 已屏蔽的挂售平台（如红布林）不再作为预设选中
  const presetPlatform = isSellPlatformCode(presetPlatformRaw) ? presetPlatformRaw : ""
  const isRecords = pathname === "/publishing/records"
  const [overview, setOverview] = useState<Overview | null>(null)
  const [products, setProducts] = useState<Products | null>(null)
  const [listings, setListings] = useState<Listings | null>(null)
  const [query, setQuery] = useState("")
  const [debouncedQuery, setDebouncedQuery] = useState("")
  const [productPage, setProductPage] = useState(1)
  const [selectedPlatformCodes, setSelectedPlatformCodes] = useState<string[]>(() =>
    presetPlatform ? [presetPlatform] : [],
  )
  const [selectedProductMap, setSelectedProductMap] = useState<Record<number, Product>>({})
  const [selectedAccounts, setSelectedAccounts] = useState<number[]>([])
  const [drafts, setDrafts] = useState<Record<string, ListingDraft>>({})
  const [fen95PropertyMap, setFen95PropertyMap] = useState<Record<number, Fen95PropertyMeta>>({})
  const [ebayAspectMap, setEbayAspectMap] = useState<Record<string, EbayAspectMeta>>({})
  const [loading, setLoading] = useState(true)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState("")
  const [descriptionPreviewKey, setDescriptionPreviewKey] = useState<string | null>(null)
  const [templateLoadingKey, setTemplateLoadingKey] = useState<string | null>(null)
  const [listActingId, setListActingId] = useState<number | null>(null)
  const [fen95Edit, setFen95Edit] = useState<Fen95EditState | null>(null)
  const [fen95EditSaving, setFen95EditSaving] = useState(false)
  const [fen95EditUploading, setFen95EditUploading] = useState(false)
  const [fen95EditError, setFen95EditError] = useState("")
  const [fen95EditQualities, setFen95EditQualities] = useState<Fen95QualityOption[]>([])
  const [fen95EditPropertyRows, setFen95EditPropertyRows] = useState<Fen95PropertyRow[]>([])
  const [fen95EditPropertyLoading, setFen95EditPropertyLoading] = useState(false)
  const [fen95EditPropertyError, setFen95EditPropertyError] = useState("")
  const fen95EditRequestRef = useRef(0)
  const [wechatEdit, setWechatEdit] = useState<WechatMpEditState | null>(null)
  const [wechatEditSaving, setWechatEditSaving] = useState(false)
  const [wechatEditUploading, setWechatEditUploading] = useState(false)
  const [wechatEditError, setWechatEditError] = useState("")
  const [wechatEditSeries, setWechatEditSeries] = useState<MiniprogramSeriesResult | null>(null)
  const [wechatEditSeriesLoading, setWechatEditSeriesLoading] = useState(false)
  const wechatEditSeriesSeqRef = useRef(0)
  const [wechatEditCustomSpecOpen, setWechatEditCustomSpecOpen] = useState(false)
  const [wechatEditCustomSpecName, setWechatEditCustomSpecName] = useState("")
  const [listPage, setListPage] = useState(1)
  const [listPageSize, setListPageSize] = useState(10)
  const [listQuery, setListQuery] = useState("")
  const [listAppliedQuery, setListAppliedQuery] = useState("")
  const [platformFilter, setPlatformFilter] = useState("all")
  // eBay 美元定价折算汇率（1 USD = usdCnyRate CNY），由后端按 exchange_rates / 系统配置下发
  const [usdCnyRate, setUsdCnyRate] = useState<number | null>(null)

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedQuery(query.trim()), query.trim() ? 300 : 0)
    return () => window.clearTimeout(timer)
  }, [query])

  useEffect(() => {
    setProductPage(1)
  }, [debouncedQuery])

  const presetIdsKey = presetProductIds.join(",")

  const wechatEditOpen = Boolean(wechatEdit)
  const wechatEditBrandId = wechatEdit?.brandId || ""

  // 修改弹窗打开 / 品牌变化时加载品牌关联的小程序款式库，供选择商品款式
  useEffect(() => {
    const seq = wechatEditSeriesSeqRef.current + 1
    wechatEditSeriesSeqRef.current = seq
    const timer = window.setTimeout(() => {
      if (wechatEditSeriesSeqRef.current !== seq) return
      if (!wechatEditOpen || !wechatEditBrandId) {
        setWechatEditSeries(null)
        setWechatEditSeriesLoading(false)
        return
      }
      setWechatEditSeriesLoading(true)
      void api<MiniprogramSeriesResult>(
        `/procurements/miniprogram-series?brand_id=${encodeURIComponent(wechatEditBrandId)}`,
      )
        .then((result) => {
          if (wechatEditSeriesSeqRef.current !== seq) return
          setWechatEditSeries(result.code === 0 && result.data ? result.data : null)
        })
        .catch(() => {
          if (wechatEditSeriesSeqRef.current === seq) setWechatEditSeries(null)
        })
        .finally(() => {
          if (wechatEditSeriesSeqRef.current === seq) setWechatEditSeriesLoading(false)
        })
    }, 0)
    return () => window.clearTimeout(timer)
  }, [wechatEditOpen, wechatEditBrandId])

  const wechatEditSeriesOptions = useMemo(() => wechatEditSeries?.list ?? [], [wechatEditSeries])
  const wechatEditSeriesLoader = useCallback(
    async (query: string): Promise<SearchableSelectOption[]> => {
      const text = query.trim().toLowerCase()
      const items = wechatEditSeriesOptions
        .filter((item) => !text || item.name.toLowerCase().includes(text) || item.id.toLowerCase().includes(text))
        .slice(0, 50)
        .map((item) => ({ value: item.id, label: item.name }))
      // 未搜索或搜索命中时始终提供空值选项「暂不关联款式」
      if (!text || MP_SERIES_NONE_LABEL.includes(text)) {
        return [{ value: "", label: MP_SERIES_NONE_LABEL }, ...items]
      }
      return items
    },
    [wechatEditSeriesOptions],
  )

  // 小程序规格参数选项：预置规格 + 已添加的自定义规格
  const wechatEditSpecLabels = useMemo(() => {
    const labels: string[] = [...WECHAT_MP_PRESET_SPECS]
    for (const item of wechatEdit?.specs ?? []) {
      if (!labels.includes(item.label)) labels.push(item.label)
    }
    return labels
  }, [wechatEdit?.specs])

  const loadListings = useCallback(() => {
    const params = new URLSearchParams({ page: String(listPage), page_size: String(listPageSize) })
    if (listAppliedQuery.trim()) params.set("q", listAppliedQuery.trim())
    if (platformFilter !== "all") params.set("platform_code", platformFilter)
    return api<Listings>(`/platform-products?${params}`)
  }, [listPage, listPageSize, listAppliedQuery, platformFilter])

  useEffect(() => {
    if (isRecords) return
    let cancelled = false
    setLoading(true)
    Promise.all([
      api<Overview>("/publishing/overview"),
      api<Products>(
        `/products?status=available&origin=owned&page=${productPage}&q=${encodeURIComponent(debouncedQuery)}`,
      ),
    ])
      .then((results) => {
        if (cancelled) return
        const failure = results.find((result) => result.code !== 0)
        if (failure) {
          setError(failure.message)
          return
        }
        setOverview(results[0].data as Overview)
        setProducts(results[1].data as Products)
        setError("")
      })
      .catch(() => {
        if (!cancelled) setError("无法加载挂售数据，请检查服务连接。")
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [isRecords, debouncedQuery, productPage])

  useEffect(() => {
    // eBay 挂售价格按美元定价：加载 CNY→USD 折算汇率（后台可维护 exchange_rates / fx.usd_cny_rate）
    if (isRecords) return
    let cancelled = false
    api<{ base: string; quote: string; rate: string }>("/platforms/ebay/fx-rate")
      .then((result) => {
        if (cancelled || result.code !== 0 || !result.data) return
        const rate = Number(result.data.rate)
        if (Number.isFinite(rate) && rate > 0) setUsdCnyRate(rate)
      })
      .catch(() => {})
    return () => {
      cancelled = true
    }
  }, [isRecords])

  useEffect(() => {
    if (!isRecords) return
    let cancelled = false
    setLoading(true)
    loadListings()
      .then((result) => {
        if (cancelled) return
        if (result.code !== 0) {
          setError(result.message)
          return
        }
        const data = result.data as Listings
        setListings(data)
        setError("")
      })
      .catch(() => {
        if (!cancelled) setError("无法加载挂售任务，请检查服务连接。")
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [isRecords, loadListings])

  useEffect(() => {
    // 商品搜索防抖并回到第一页
    const timer = window.setTimeout(() => {
      setListPage(1)
      setListAppliedQuery(listQuery.trim())
    }, listQuery.trim() ? 300 : 0)
    return () => window.clearTimeout(timer)
  }, [listQuery])

  useEffect(() => {
    if (!isRecords) return
    const hasRunning = (listings?.items || []).some(
      (item) =>
        item.desired_status === "publishing" ||
        item.remote_status === "publishing" ||
        item.remote_status === "pending",
    )
    if (!hasRunning) return
    // 后台挂售任务执行期间自动刷新当前页，让状态从"挂售中"更新为成功/失败
    const timer = window.setInterval(() => {
      loadListings()
        .then((result) => {
          if (result.code === 0) setListings(result.data as Listings)
        })
        .catch(() => {})
    }, 5000)
    return () => window.clearInterval(timer)
  }, [isRecords, listings, loadListings])

  useEffect(() => {
    if (isRecords || !presetProductIds.length) return
    let cancelled = false
    Promise.all(presetProductIds.map((id) => api<ProductDetail>(`/products/${id}`)))
      .then((results) => {
        if (cancelled) return
        const preset: Record<number, Product> = {}
        for (const result of results) {
          if (result.code !== 0 || !result.data) continue
          const row = productFromDetail(result.data)
          preset[row.id] = row
        }
        if (!Object.keys(preset).length) return
        setSelectedProductMap((current) => ({ ...current, ...preset }))
      })
      .catch(() => {})
    return () => {
      cancelled = true
    }
  }, [isRecords, presetIdsKey])

  const activePlatforms = useMemo(() => {
    if (!overview) return []
    const sellable = overview.platforms.filter((platform) => isSellPlatformCode(platform.code))
    // 外部链接带入平台（?platform=xxx）时，只展示该平台的挂售卡片
    if (presetPlatform) {
      const matched = sellable.filter((platform) => platform.code === presetPlatform)
      if (matched.length) return matched
    }
    return sellable
  }, [overview, presetPlatform])

  const presetPlatformName = useMemo(
    () => activePlatforms.find((platform) => platform.code === presetPlatform)?.name || presetPlatform,
    [activePlatforms, presetPlatform],
  )

  useEffect(() => {
    if (!overview) return
    const rows = overview.platforms.filter((platform) => selectedPlatformCodes.includes(platform.code))
    const allowed = new Set(rows.flatMap((platform) => platform.accounts.map((account) => account.id)))
    const enabledIds = rows.flatMap((platform) =>
      platform.accounts.filter((account) => account.status === "enabled").map((account) => account.id),
    )
    setSelectedAccounts((current) => {
      const pruned = current.filter((id) => allowed.has(id))
      const next = [...new Set([...pruned, ...enabledIds])]
      if (next.length === current.length && next.every((id) => current.includes(id))) return current
      return next
    })
  }, [overview, selectedPlatformCodes])

  useEffect(() => {
    const items = products?.items
    if (!items?.length) return
    setSelectedProductMap((current) => {
      let changed = false
      const next = { ...current }
      for (const row of items) {
        if (!(row.id in next)) continue
        next[row.id] = { ...next[row.id], ...row }
        changed = true
      }
      return changed ? next : current
    })
  }, [products?.items])

  const selectedProductIds = useMemo(() => Object.keys(selectedProductMap).map((id) => Number(id)), [selectedProductMap])

  const setProductSelected = useCallback((product: Product, selected: boolean) => {
    setSelectedProductMap((current) => {
      if (selected) return { ...current, [product.id]: product }
      if (!(product.id in current)) return current
      const next = { ...current }
      delete next[product.id]
      return next
    })
  }, [])

  const productItems = useMemo(() => {
    const items = products?.items ?? []
    const listed = new Set(items.map((product) => product.id))
    const pinned = selectedProductIds
      .map((id) => selectedProductMap[id])
      .filter((product): product is Product => Boolean(product) && !listed.has(product.id))
    return [...pinned, ...items]
  }, [products?.items, selectedProductIds, selectedProductMap])

  const selectableOnPage = useMemo(() => productItems.filter((product) => (products?.items ?? []).some((row) => row.id === product.id)), [productItems, products?.items])

  const allPageSelected =
    selectableOnPage.length > 0 && selectableOnPage.every((product) => selectedProductIds.includes(product.id))

  const accountMap = useMemo(
    () =>
      new Map(
        (overview?.platforms || []).flatMap((platform) =>
          platform.accounts.map((account) => [account.id, { account, platform }] as const),
        ),
      ),
    [overview],
  )

  const chosen = useMemo(
    () => selectedProductIds.map((id) => selectedProductMap[id]).filter((product): product is Product => Boolean(product)),
    [selectedProductIds, selectedProductMap],
  )

  const fen95AccountId = useMemo(() => {
    if (!selectedPlatformCodes.includes("fen95")) return null
    return selectedAccounts.find((id) => accountMap.get(id)?.platform.code === "fen95") ?? null
  }, [selectedPlatformCodes, selectedAccounts, accountMap])

  const fen95RequestedRef = useRef<Set<number>>(new Set())
  /** 已尝试拉取默认 eBay 类目映射的 商品:账号 组合（每个只请求一次，不覆盖用户选择） */
  const categoryPrefillRef = useRef<Set<string>>(new Set())

  useEffect(() => {
    if (isRecords || fen95AccountId === null) return
    const pending = chosen.filter((product) => product.sku_id && !fen95RequestedRef.current.has(product.id))
    if (!pending.length) return
    for (const product of pending) fen95RequestedRef.current.add(product.id)
    let cancelled = false
    setFen95PropertyMap((current) => {
      const next = { ...current }
      for (const product of pending) {
        next[product.id] = { loading: true, error: "", childCategoryId: null, list: [], qualities: [] }
      }
      return next
    })
    Promise.all(
      pending.map(async (product): Promise<[number, Fen95PropertyMeta]> => {
        try {
          const result = await api<{ list: Fen95PropertyRow[]; child_category_id: number | null; qualities?: Fen95QualityOption[] }>(
            `/platforms/fen95/properties?account_id=${fen95AccountId}&sku_id=${product.sku_id}`,
          )
          if (result.code !== 0 || !result.data) {
            fen95RequestedRef.current.delete(product.id)
            return [
              product.id,
              { loading: false, error: result.message || "属性加载失败", childCategoryId: null, list: [], qualities: [] },
            ]
          }
          return [
            product.id,
            {
              loading: false,
              error: "",
              childCategoryId: result.data.child_category_id ?? null,
              list: Array.isArray(result.data.list) ? result.data.list : [],
              qualities: Array.isArray(result.data.qualities) ? result.data.qualities : [],
            },
          ]
        } catch {
          fen95RequestedRef.current.delete(product.id)
          return [product.id, { loading: false, error: "属性加载失败", childCategoryId: null, list: [], qualities: [] }]
        }
      }),
    ).then((pairs) => {
      if (cancelled) return
      setFen95PropertyMap((current) => {
        const next = { ...current }
        for (const [productId, meta] of pairs) next[productId] = meta
        return next
      })
    })
    return () => {
      cancelled = true
    }
  }, [isRecords, fen95AccountId, chosen])

  const ebayAspectRequestedRef = useRef<Set<string>>(new Set())

  useEffect(() => {
    if (isRecords) return
    const pending: Array<[string, number, string]> = []
    for (const product of chosen) {
      for (const accountId of selectedAccounts) {
        const target = accountMap.get(accountId)
        if (!target || !isEbayPlatform(target.platform.code)) continue
        const draft = drafts[draftKey(product.id, accountId)]
        const categoryId = draft?.ebayCategoryId?.trim()
        if (!categoryId) continue
        const key = `${accountId}:${categoryId}`
        if (ebayAspectRequestedRef.current.has(key)) continue
        ebayAspectRequestedRef.current.add(key)
        pending.push([key, accountId, categoryId])
      }
    }
    if (!pending.length) return
    void Promise.resolve()
      .then(() => {
        setEbayAspectMap((current) => {
          const next = { ...current }
          for (const [key] of pending) next[key] = { loading: true, error: "", list: [] }
          return next
        })
        return Promise.all(
          pending.map(async ([key, accountId, categoryId]): Promise<[string, EbayAspectMeta]> => {
            const aspectUrl = `/platforms/ebay/categories/aspects?account_id=${accountId}&category_id=${encodeURIComponent(categoryId)}`
            try {
              const response = await api<{ items: EbayAspectRow[] }>(aspectUrl)
              if (response.code !== 0 || !response.data) {
                ebayAspectRequestedRef.current.delete(key)
                return [key, { loading: false, error: response.message || "属性加载失败", list: [] }]
              }
              const list = Array.isArray(response.data.items) ? response.data.items : []
              if (aspectsNeedTranslation(list)) {
                // 中文翻译耗时较长，不阻塞首次渲染；后台分批续译后原地替换
                void (async () => {
                  for (let round = 0; round < 4; round += 1) {
                    try {
                      const translated = await api<{ items: EbayAspectRow[] }>(`${aspectUrl}&zh=1`)
                      if (translated.code !== 0 || !translated.data) return
                      const rows = Array.isArray(translated.data.items) ? translated.data.items : []
                      if (!rows.length) return
                      setEbayAspectMap((current) => ({
                        ...current,
                        [key]: { loading: false, error: "", list: rows },
                      }))
                      if (!aspectsNeedTranslation(rows)) return
                    } catch {
                      return
                    }
                  }
                })()
              }
              return [key, { loading: false, error: "", list }]
            } catch {
              ebayAspectRequestedRef.current.delete(key)
              return [key, { loading: false, error: "属性加载失败", list: [] }]
            }
          }),
        )
      })
      .then((pairs) => {
        // 依赖 drafts 的 effect 会因输入而重跑；结果始终写回，避免丢失后卡在加载中
        setEbayAspectMap((current) => {
          const next = { ...current }
          for (const [key, meta] of pairs) next[key] = meta
          return next
        })
      })
  }, [isRecords, accountMap, chosen, drafts, selectedAccounts])

  const ebayAspectTranslateRef = useRef<Set<string>>(new Set())

  // 展开某个属性下拉时只补译该属性的缺失中文，避免大类目全量翻译等待过久；剩余值自动续译
  const translateAspectOnDemand = useCallback((accountId: number, categoryId: string, aspectName: string) => {
    const key = `${accountId}:${categoryId}`
    const requestKey = `${key}:${aspectName}`
    if (ebayAspectTranslateRef.current.has(requestKey)) return
    ebayAspectTranslateRef.current.add(requestKey)
    void (async () => {
      try {
        for (let round = 0; round < 3; round += 1) {
          const url = `/platforms/ebay/categories/aspects?account_id=${accountId}&category_id=${encodeURIComponent(categoryId)}&zh=1&aspect=${encodeURIComponent(aspectName)}`
          const response = await api<{ items: EbayAspectRow[] }>(url)
          if (response.code !== 0 || !response.data) return
          const rows = Array.isArray(response.data.items) ? response.data.items : []
          if (!rows.length) return
          setEbayAspectMap((current) => {
            const meta = current[key]
            if (!meta || meta.loading) return current
            return { ...current, [key]: { ...meta, list: rows } }
          })
          const target = rows.find((row) => row.name === aspectName)
          if (!target || !aspectRowNeedsTranslation(target)) return
        }
      } catch {
        // 翻译失败时保留英文展示，不干扰表单填写；下次展开会重试
      } finally {
        ebayAspectTranslateRef.current.delete(requestKey)
      }
    })()
  }, [])

  useEffect(() => {
    if (!chosen.length || !selectedAccounts.length) return
    setDrafts((current) => {
      let changed = false
      const next = { ...current }
      for (const product of chosen) {
        for (const accountId of selectedAccounts) {
          const key = draftKey(product.id, accountId)
          const fallbackPrice = defaultProductPrice(product)
          // eBay 用美元定价：CNY 售价按汇率自动折算；汇率未就绪时留空等待，避免把人民币金额当美元提交
          const target = accountMap.get(accountId)
          const ebayAccount = target ? isEbayPlatform(target.platform.code) : false
          const initialPrice = ebayAccount
            ? usdCnyRate
              ? convertCnyToUsd(fallbackPrice, usdCnyRate)
              : ""
            : fallbackPrice
          const existing = next[key]
          if (!existing) {
            next[key] = {
              price: initialPrice,
              titleZh: product.title,
              titleEn: "",
              descriptionEn: "",
              descriptionZh: "",
              brandEn: ebayBrandFromProduct(product.brand),
              listingImageUrls: [],
              fen95Properties: { ...(product.fen95_properties ?? {}) },
              fen95Public: fen95PublicFromApi(product.fen95_public),
              ebayCategoryId: "",
              ebayCategoryLabel: "",
              ebayAspects: savedEbayAspects(product),
            }
            changed = true
            continue
          }
          if ((!existing.price || Number(existing.price) <= 0) && initialPrice) {
            next[key] = { ...existing, price: initialPrice }
            changed = true
          }
        }
      }
      return changed ? next : current
    })
  }, [accountMap, chosen, selectedAccounts, usdCnyRate])

  // 选中商品后，按商品本地类目的映射自动预填 eBay 类目（不覆盖用户已选/已清空的值）
  useEffect(() => {
    if (!chosen.length || !selectedAccounts.length) return
    for (const product of chosen) {
      const categoryId = product.category_id
      if (!categoryId) continue
      for (const accountId of selectedAccounts) {
        const target = accountMap.get(accountId)
        if (!target || !isEbayPlatform(target.platform.code)) continue
        const key = draftKey(product.id, accountId)
        if (categoryPrefillRef.current.has(key)) continue
        categoryPrefillRef.current.add(key)
        void api<{ mapping: EbayCategoryMappingRow | null }>(
          `/platforms/ebay/category-mapping?category_id=${categoryId}`,
        )
          .then((result) => {
            const mapping = result.data?.mapping
            if (result.code !== 0 || !mapping?.ebay_category_id) return
            const zh = (mapping.ebay_category_name_zh || "").trim()
            const label = zh
              ? `${zh}｜${mapping.ebay_category_name}（${mapping.ebay_category_id}）`
              : `${mapping.ebay_category_name}（${mapping.ebay_category_id}）`
            setDrafts((current) => {
              const row = current[key]
              if (!row || row.ebayCategoryId) return current
              return { ...current, [key]: { ...row, ebayCategoryId: mapping.ebay_category_id, ebayCategoryLabel: label } }
            })
          })
          .catch(() => {})
      }
    }
  }, [accountMap, chosen, selectedAccounts])

  const snapshotLoadedRef = useRef<Set<string>>(new Set())

  // 已挂售过的商品再次进入挂售页：拉取上次提交的表单内容回填（标题/描述/价格/类目/属性），不覆盖用户已编辑的字段
  useEffect(() => {
    if (isRecords || !chosen.length || !selectedAccounts.length) return
    const pending: Array<{ key: string; accountId: number; skuId: number; product: Product }> = []
    for (const product of chosen) {
      if (!product.sku_id) continue
      for (const accountId of selectedAccounts) {
        const target = accountMap.get(accountId)
        if (!target || !isEbayPlatform(target.platform.code)) continue
        const key = draftKey(product.id, accountId)
        if (snapshotLoadedRef.current.has(key)) continue
        snapshotLoadedRef.current.add(key)
        pending.push({ key, accountId, skuId: product.sku_id, product })
      }
    }
    if (!pending.length) return
    void api<{ items: PublishSnapshot[] }>("/platform-products/publish-snapshots", {
      method: "POST",
      body: JSON.stringify({
        items: pending.map((entry) => ({ account_id: entry.accountId, sku_id: entry.skuId })),
      }),
    })
      .then((result) => {
        const snapshots = result.code === 0 && result.data ? result.data.items : []
        if (!Array.isArray(snapshots) || !snapshots.length) return
        const byAccountSku = new Map(pending.map((entry) => [`${entry.accountId}:${entry.skuId}`, entry]))
        setDrafts((current) => {
          let changed = false
          const next = { ...current }
          for (const snapshot of snapshots) {
            const entry = byAccountSku.get(`${snapshot.account_id}:${snapshot.sku_id}`)
            if (!entry) continue
            const row = next[entry.key]
            if (!row) continue
            const patch: Partial<ListingDraft> = {}
            if (!row.titleEn.trim() && snapshot.title_en) patch.titleEn = snapshot.title_en
            if (!row.descriptionEn.trim()) {
              const description = (snapshot.description_html || snapshot.description_en || "").trim()
              if (description) patch.descriptionEn = description
            }
            if (!row.listingImageUrls.length && Array.isArray(snapshot.image_urls) && snapshot.image_urls.length) {
              patch.listingImageUrls = snapshot.image_urls
            }
            if (!row.ebayCategoryId && snapshot.category_id) {
              const zh = (snapshot.category_name_zh || "").trim()
              const name = (snapshot.category_name || "").trim()
              patch.ebayCategoryId = snapshot.category_id
              patch.ebayCategoryLabel = zh
                ? `${zh}｜${name}（${snapshot.category_id}）`
                : name
                  ? `${name}（${snapshot.category_id}）`
                  : snapshot.category_id
            }
            if (snapshot.aspects && typeof snapshot.aspects === "object") {
              const merged = { ...row.ebayAspects }
              let aspectChanged = false
              for (const [name, values] of Object.entries(snapshot.aspects)) {
                const text = (Array.isArray(values) ? String(values[0] ?? "") : String(values ?? "")).trim()
                if (name.trim() && text && !(merged[name] || "").trim()) {
                  merged[name] = text
                  aspectChanged = true
                }
              }
              if (aspectChanged) patch.ebayAspects = merged
              const brand = (merged.Brand || "").trim()
              if (brand && (!row.brandEn.trim() || hasCjk(row.brandEn))) patch.brandEn = brand
            }
            if (snapshot.price) {
              // 价格：仍为空或仍等于自动折算值时，用上次挂售价（用户手动改过则保留）
              const autoPrice = usdCnyRate ? convertCnyToUsd(defaultProductPrice(entry.product), usdCnyRate) : ""
              if (!row.price || row.price === autoPrice) patch.price = snapshot.price
            }
            if (Object.keys(patch).length) {
              next[entry.key] = { ...row, ...patch }
              changed = true
            }
          }
          return changed ? next : current
        })
      })
      .catch(() => {})
  }, [accountMap, chosen, selectedAccounts, usdCnyRate])

  const aspectPrefillRef = useRef<Set<string>>(new Set())

  // 类目属性加载完成后，用本地商品字段（品牌/颜色/材质/规格等）预填仍为空的属性；每个草稿+类目只预填一次
  useEffect(() => {
    if (isRecords) return
    const updates: Array<[string, Record<string, string>]> = []
    const brandEnFills: Record<string, string> = {}
    for (const product of chosen) {
      for (const accountId of selectedAccounts) {
        const target = accountMap.get(accountId)
        if (!target || !isEbayPlatform(target.platform.code)) continue
        const key = draftKey(product.id, accountId)
        const row = drafts[key]
        const categoryId = row?.ebayCategoryId?.trim()
        if (!row || !categoryId) continue
        const meta = ebayAspectMap[`${accountId}:${categoryId}`]
        if (!meta || meta.loading || !meta.list.length) continue
        // 中文候选值到位后再补一轮，提高本地中文值的匹配率
        const prefillKey = `${key}:${categoryId}:${aspectsNeedTranslation(meta.list) ? "en" : "zh"}`
        if (aspectPrefillRef.current.has(prefillKey)) continue
        aspectPrefillRef.current.add(prefillKey)
        const filled: Record<string, string> = {}
        const saved = savedEbayAspects(product)
        for (const aspectRow of meta.list) {
          const isBrand = aspectRow.name.trim().toLowerCase() === "brand"
          if ((row.ebayAspects?.[aspectRow.name] || "").trim()) continue
          // 采购/商品编辑时保存的属性值优先，其次用本地商品字段预填
          const savedBrand = isBrand ? ebayBrandFromProduct(saved[aspectRow.name]) : ""
          const fromSaved = isBrand ? matchAspectValue(aspectRow, savedBrand) || savedBrand : saved[aspectRow.name]
          if (fromSaved) {
            filled[aspectRow.name] = fromSaved
            continue
          }
          // Brand 优先按 eBay 品牌库匹配：英文品牌取官方写法，纯中文品牌用中文候选反查
          const raw = isBrand
            ? (ebayBrandFromProduct(row.brandEn) || ebayBrandFromProduct(product.brand) || row.brandEn || product.brand || "").trim()
            : aspectLocalFieldValue(product, aspectRow.local_field)
          if (!raw) continue
          const matched = matchAspectValue(aspectRow, raw)
          if (!matched) continue
          filled[aspectRow.name] = matched
          if (isBrand && (!(row.brandEn || "").trim() || hasCjk(row.brandEn || ""))) {
            // Brand 字段回写为 eBay 官方品牌（如 Chanel），避免中文进入 item specific
            brandEnFills[key] = matched
          }
        }
        if (Object.keys(filled).length || brandEnFills[key]) updates.push([key, filled])
      }
    }
    if (!updates.length) return
    setDrafts((current) => {
      let changed = false
      const next = { ...current }
      for (const [key, filled] of updates) {
        const row = next[key]
        if (!row) continue
        const aspects = { ...(row.ebayAspects || {}) }
        let touched = false
        for (const [name, value] of Object.entries(filled)) {
          if ((aspects[name] || "").trim()) continue
          aspects[name] = value
          touched = true
        }
        if (touched) {
          next[key] = { ...row, ebayAspects: aspects }
          changed = true
        }
      }
      for (const [key, brandEn] of Object.entries(brandEnFills)) {
        const row = next[key]
        if (!row || (row.brandEn || "").trim() === brandEn) continue
        next[key] = { ...next[key], brandEn }
        changed = true
      }
      return changed ? next : current
    })
  }, [accountMap, chosen, drafts, ebayAspectMap, isRecords, selectedAccounts])

  const listingIssues = useMemo(() => {
    const issues: string[] = []
    for (const product of chosen) {
      if (!product.sku_id) {
        issues.push(`「${product.title}」缺少 SKU`)
        continue
      }
      if (!product.has_image) {
        issues.push(`「${product.title}」缺少主图`)
      }
      for (const accountId of selectedAccounts) {
        const target = accountMap.get(accountId)
        if (!target) continue
        const key = draftKey(product.id, accountId)
        const draft = drafts[key]
        const label = `${target.platform.name} · ${target.account.name}`
        if (!draft?.price || Number(draft.price) <= 0) {
          issues.push(`${label}：请填写售价`)
          continue
        }
        if (isEbayPlatform(target.platform.code)) {
          const title = draft.titleEn?.trim() || ""
          const desc = stripHtmlText(draft.descriptionEn?.trim() || "")
          if (title.length < 5) issues.push(`${label}：英文标题至少 5 个字符`)
          else if (hasCjk(title)) issues.push(`${label}：英文标题不能含中文`)
          if (desc.length < 20) issues.push(`${label}：英文描述至少 20 个字符`)
          else if (hasCjk(desc)) issues.push(`${label}：英文描述不能含中文`)
          const brand = draft.brandEn?.trim() || ""
          if (!brand) issues.push(`${label}：请填写 Brand（eBay 类目必填）`)
          else if (hasCjk(brand)) issues.push(`${label}：Brand 不能含中文`)
          const categoryId = draft.ebayCategoryId?.trim() || ""
          if (categoryId) {
            const aspectMeta = ebayAspectMap[`${accountId}:${categoryId}`]
            if (aspectMeta?.error) issues.push(`${label}：eBay 类目属性加载失败（${aspectMeta.error}）`)
            for (const row of (aspectMeta?.list ?? []).filter((item) => item.required)) {
              if (row.name === "Brand") continue
              if (!draft.ebayAspects?.[row.name]?.trim()) {
                issues.push(`${label}：请填写 eBay 必填属性「${row.name}」`)
              }
            }
          }
        } else {
          if (!draft.titleZh?.trim()) issues.push(`${label}：请填写中文挂售标 题`)
          // 小程序 / 95分 挂售不使用商品详情（图文 HTML）；95分额外校验类目必填属性
          if (target.platform.code === "fen95") {
            for (const row of (fen95PropertyMap[product.id]?.list ?? []).filter((item) => item.is_required === 1)) {
              if (!draft.fen95Properties?.[String(row.id)]?.trim()) {
                issues.push(`${label}：请填写必填属性「${row.name}」`)
              }
            }
          }
        }
      }
    }
    return [...new Set(issues)]
  }, [accountMap, chosen, drafts, fen95PropertyMap, ebayAspectMap, selectedAccounts])

  const blockers = [
    selectedPlatformCodes.length === 0 ? "选择一个挂售平台" : null,
    selectedProductIds.length === 0 ? "选择至少一件商品" : null,
    selectedAccounts.length === 0 ? "所选平台需至少有一个已启用店铺" : null,
    ...listingIssues,
  ].filter(Boolean) as string[]

  const planCount = selectedProductIds.length * selectedAccounts.length
  const productTotal = products?.total ?? 0
  const productPageCount = Math.max(1, Math.ceil(productTotal / PRODUCT_PAGE_SIZE))
  const listTotal = listings?.total ?? 0
  const listTotalPages = Math.max(1, Math.ceil(listTotal / listPageSize))
  const hasListFilters = listAppliedQuery.trim() !== "" || platformFilter !== "all"

  function togglePlatform(code: string) {
    setSelectedPlatformCodes((current) =>
      current.includes(code) ? current.filter((selected) => selected !== code) : [...current, code],
    )
  }

  function toggleAccount(accountId: number, checked: boolean) {
    setSelectedAccounts((current) => (checked ? [...current, accountId] : current.filter((id) => id !== accountId)))
  }
  const canSubmit = planCount > 0 && blockers.length === 0

  async function applyListingTemplate(productId: number, accountId: number, lang: "en" | "zh") {
    const key = draftKey(productId, accountId)
    setTemplateLoadingKey(key)
    try {
      const result = await api<ListingTemplatePayload>(
        `/products/${productId}/listing-template?lang=${lang}${lang === "en" ? "&translate=1" : ""}`,
      )
      if (result.code !== 0 || !result.data) {
        setError(result.message || "无法生成图文模版")
        return
      }
      const data = result.data
      if (lang === "en") {
        updateDraft(productId, accountId, {
          descriptionEn: data.html,
          listingImageUrls: data.image_urls,
          ...(data.suggested_title_en ? { titleEn: data.suggested_title_en } : {}),
        })
      } else {
        updateDraft(productId, accountId, {
          descriptionZh: data.html,
          listingImageUrls: data.image_urls,
        })
      }
      if (data.needs_public_images && !data.image_urls.length) {
        setError("模版已生成，但缺少公网图片链接。请配置 cloudflare_tunnel.public_api_url 或手动补充 https 商品图。")
      } else if (lang === "en" && data.translation_error) {
        setError(`AI 翻译未生效：${data.translation_error}。已回退为省略含中文字段，请在系统设置中检查 AI 模型配置。`)
      } else if (lang === "en" && data.en_fields_omitted?.length) {
        setError(
          `英文模版缺少以下字段（无英文且 AI 未翻译）：${data.en_fields_omitted.join("、")}。可在商品 attributes.listing_en 中配置英文规格。`,
        )
      } else if (lang === "en" && data.contains_cjk) {
        setError("英文模版仍含中文，请检查并修改为纯英文后再提交 eBay。")
      } else {
        setError("")
      }
      setDescriptionPreviewKey(key)
    } catch {
      setError("无法生成图文模版")
    } finally {
      setTemplateLoadingKey(null)
    }
  }

  function updateDraft(productId: number, accountId: number, patch: Partial<ListingDraft>) {
    const key = draftKey(productId, accountId)
    setDrafts((current) => ({
      ...current,
      [key]: {
        ...(current[key] || {
          price: "",
          titleZh: "",
          titleEn: "",
          descriptionEn: "",
          descriptionZh: "",
          brandEn: "",
          listingImageUrls: [],
          fen95Properties: {},
          fen95Public: emptyFen95PublicValues(),
          ebayCategoryId: "",
          ebayCategoryLabel: "",
          ebayAspects: {},
        }),
        ...patch,
      },
    }))
  }

  function toggleAllOnPage() {
    if (!selectableOnPage.length) return
    if (allPageSelected) {
      setSelectedProductMap((current) => {
        const next = { ...current }
        for (const product of selectableOnPage) delete next[product.id]
        return next
      })
      return
    }
    setSelectedProductMap((current) => {
      const next = { ...current }
      for (const product of selectableOnPage) next[product.id] = product
      return next
    })
  }

  function clearSelectedProducts() {
    setSelectedProductMap({})
    setDrafts({})
    setFen95PropertyMap({})
    fen95RequestedRef.current.clear()
    setEbayAspectMap({})
    ebayAspectRequestedRef.current.clear()
    categoryPrefillRef.current.clear()
    snapshotLoadedRef.current.clear()
  }

  function applyBulkListPrices() {
    if (!chosen.length || !selectedAccounts.length) return
    setDrafts((current) => {
      const next = { ...current }
      for (const product of chosen) {
        const cnyPrice = defaultProductPrice(product)
        for (const accountId of selectedAccounts) {
          const target = accountMap.get(accountId)
          const ebayAccount = target ? isEbayPlatform(target.platform.code) : false
          // eBay 按美元定价：批量带入时同样按汇率折算
          const listPrice = ebayAccount
            ? usdCnyRate
              ? convertCnyToUsd(cnyPrice, usdCnyRate)
              : ""
            : cnyPrice
          const key = draftKey(product.id, accountId)
          const row = next[key] || emptyListingDraft(product)
          next[key] = { ...row, price: listPrice || row.price }
        }
      }
      return next
    })
  }

  function applyBulkZhTitles() {
    if (!chosen.length || !selectedAccounts.length) return
    setDrafts((current) => {
      const next = { ...current }
      for (const product of chosen) {
        for (const accountId of selectedAccounts) {
          const target = accountMap.get(accountId)
          if (target && isEbayPlatform(target.platform.code)) continue
          const key = draftKey(product.id, accountId)
          const row = next[key] || emptyListingDraft(product)
          next[key] = { ...row, titleZh: product.title }
        }
      }
      return next
    })
  }

  async function submitPublishing() {
    if (!canSubmit) return
    setSubmitting(true)
    setError("")
    const items = chosen.flatMap((product) =>
      selectedAccounts.map((accountId) => {
        const target = accountMap.get(accountId)!
        const draft = drafts[draftKey(product.id, accountId)]!
        const base = {
          account_id: accountId,
          sku_id: product.sku_id,
          price: draft.price,
        }
        if (isEbayPlatform(target.platform.code)) {
          const aspectValues: Record<string, string[]> = {}
          for (const [name, value] of Object.entries(draft.ebayAspects || {})) {
            const text = value?.trim()
            if (name && text) aspectValues[name] = [text]
          }
          return {
            ...base,
            ebay: {
              title_en: draft.titleEn.trim(),
              description_en: draft.descriptionEn.trim(),
              description_html: draft.descriptionEn.trim(),
              brand: draft.brandEn.trim(),
              category_id: draft.ebayCategoryId.trim() || undefined,
              aspects: Object.keys(aspectValues).length ? aspectValues : undefined,
              image_urls: draft.listingImageUrls.length ? draft.listingImageUrls : undefined,
              currency: target.account.currency || "USD",
            },
          }
        }
        if (target.platform.code === "fen95") {
          const propertyRows = fen95PropertyMap[product.id]?.list ?? []
          const propertyValues = draft.fen95Properties || {}
          return {
            ...base,
            title: draft.titleZh.trim(),
            // 95分 挂售不使用商品详情（图文 HTML），改为提交类目属性（property_list）
            fen95: {
              // 95分公共属性（成色/尺码/配件/货号/瑕疵/适合人群/还价）随挂售一并提交
              ...fen95PublicPayload(draft.fen95Public),
              property_list: propertyRows
                .map((row) => ({
                  id: row.id,
                  name: row.name,
                  property_type: row.property_type,
                  value: (propertyValues[String(row.id)] || "").trim(),
                }))
                .filter((row) => row.value),
            },
            image_urls: draft.listingImageUrls.length ? draft.listingImageUrls : undefined,
          }
        }
        // 小程序挂售不使用商品详情（图文 HTML）
        return {
          ...base,
          title: draft.titleZh.trim(),
          image_urls: draft.listingImageUrls.length ? draft.listingImageUrls : undefined,
        }
      }),
    )
    try {
      const result = await api<{ queued?: number; task_id?: string }>("/publishing/tasks", {
        method: "POST",
        body: JSON.stringify({ items }),
      })
      if (result.code !== 0) {
        setError(result.message || "挂售提交失败")
        return
      }
      const queued = result.data?.queued ?? items.length
      setSelectedProductMap({})
      setDrafts({})
      toast.success(`已提交 ${queued} 条挂售任务，正在后台处理`)
      router.push("/publishing/records")
    } catch {
      setError("无法提交挂售任务")
    } finally {
      setSubmitting(false)
    }
  }

  async function unpublishListing(item: Listing) {
    const confirmed = await confirm({
      title: "下架挂售",
      description: `确认下架「${item.product_title}」在 ${item.platform} 的挂售？`,
      confirmText: "确认下架",
    })
    if (!confirmed) return
    setListActingId(item.id)
    try {
      const result = await api<{ listing_id: number; remote_status: string }>("/platform-products/unpublish", {
        method: "POST",
        body: JSON.stringify({ listing_id: item.id }),
      })
      if (result.code !== 0) {
        toast.error(result.message || "下架失败")
        return
      }
      setListings((current) =>
        current
          ? {
              ...current,
              items: current.items.map((row) =>
                row.id === item.id
                  ? {
                      ...row,
                      desired_status: "inactive",
                      remote_status: result.data?.remote_status || "inactive",
                      delisted_at: new Date().toISOString(),
                      ...(row.platform_code === "fen95" ? { fen95_editable: true, fen95_edit_label: "已下架" } : {}),
                    }
                  : row,
              ),
            }
          : current,
      )
      toast.success("已下架")
    } catch {
      toast.error("下架失败，请检查网络连接")
    } finally {
      setListActingId(null)
    }
  }

  async function republishListing(item: Listing) {
    const confirmed = await confirm({
      title: "重新上架",
      description: `确认重新上架「${item.product_title}」到 ${item.platform}？`,
      confirmText: "重新上架",
    })
    if (!confirmed) return
    setListActingId(item.id)
    try {
      const result = await api<{ listing_id: number; remote_status: string }>("/platform-products/republish", {
        method: "POST",
        body: JSON.stringify({ listing_id: item.id }),
      })
      if (result.code !== 0) {
        toast.error(result.message || "重新上架失败")
        return
      }
      setListings((current) =>
        current
          ? {
              ...current,
              items: current.items.map((row) =>
                row.id === item.id
                  ? {
                      ...row,
                      desired_status: "active",
                      remote_status: result.data?.remote_status || "pending",
                      published_at: new Date().toISOString(),
                      delisted_at: null,
                      ...(row.platform_code === "fen95"
                        ? { fen95_editable: false, fen95_edit_label: "", fen95_audit: null, fen95_remote_status: null }
                        : {}),
                    }
                  : row,
              ),
            }
          : current,
      )
      toast.success(result.message || (item.platform_code === "fen95" ? "已提交重新上架审核" : "已重新上架"))
    } catch {
      toast.error("重新上架失败，请检查网络连接")
    } finally {
      setListActingId(null)
    }
  }

  async function deleteListing(item: Listing) {
    const confirmed = await confirm({
      title: "删除挂售任务",
      description: `确定删除「${item.product_title}」在 ${item.platform} 的挂售任务？删除后不可恢复。`,
      confirmText: "删除",
      destructive: true,
    })
    if (!confirmed) return
    setListActingId(item.id)
    try {
      const result = await api<{ listing_id: number }>(`/platform-products/${item.id}`, { method: "DELETE" })
      if (result.code !== 0) {
        toast.error(result.message || "删除失败")
        return
      }
      setListings((current) =>
        current
          ? { ...current, items: current.items.filter((row) => row.id !== item.id), total: Math.max(0, current.total - 1) }
          : current,
      )
      if (listings && listings.items.length === 1 && listPage > 1) setListPage(listPage - 1)
      toast.success("挂售任务已删除")
    } catch {
      toast.error("删除失败，请检查网络连接")
    } finally {
      setListActingId(null)
    }
  }

  function openFen95EditDialog(item: Listing) {
    const fields = item.fen95_fields || {}
    const rawImages = Array.isArray(fields.general_imgs)
      ? Array.from(new Set(fields.general_imgs.map((url) => String(url || "").trim()).filter(Boolean)))
      : []
    const priceValue = fields.price ?? Math.round(Number(item.price || 0))
    const savedProperties: Record<string, string> = {}
    if (Array.isArray(fields.property_list)) {
      for (const row of fields.property_list) {
        const id = row?.id
        const value = String(row?.value ?? "").trim()
        if (id !== undefined && id !== null && value) savedProperties[String(id)] = value
      }
    }
    const requestId = fen95EditRequestRef.current + 1
    fen95EditRequestRef.current = requestId
    setFen95Edit({
      listing: item,
      title: String(fields.title || item.product_title || ""),
      price: priceValue === null || priceValue === undefined || priceValue === "" ? "" : String(priceValue),
      firstImg: String(fields.first_img || rawImages[0] || ""),
      generalImgs: rawImages,
      publicValues: fen95PublicFromApi(fields),
      propertyValues: savedProperties,
    })
    setFen95EditError("")
    setFen95EditQualities([])
    setFen95EditPropertyRows([])
    setFen95EditPropertyError("")
    setFen95EditPropertyLoading(true)
    if (!item.account_id) {
      setFen95EditPropertyLoading(false)
      return
    }
    const categoryId = fields.l2_category_id ?? fields.l1_category_id
    const params = new URLSearchParams({ account_id: String(item.account_id) })
    if (categoryId !== null && categoryId !== undefined && categoryId !== "") {
      params.set("category_id", String(categoryId))
    } else if (item.sku_id) {
      params.set("sku_id", String(item.sku_id))
    } else {
      setFen95EditPropertyLoading(false)
      return
    }
    api<{ list?: Fen95PropertyRow[]; qualities?: Fen95QualityOption[] }>(
      `/platforms/fen95/properties?${params.toString()}`,
    )
      .then((result) => {
        if (fen95EditRequestRef.current !== requestId) return
        setFen95EditPropertyLoading(false)
        if (result.code === 0 && result.data) {
          if (Array.isArray(result.data.qualities)) {
            setFen95EditQualities(result.data.qualities)
          }
          setFen95EditPropertyRows(Array.isArray(result.data.list) ? result.data.list : [])
          setFen95EditPropertyError("")
          return
        }
        setFen95EditPropertyError(result.message || "属性加载失败")
      })
      .catch(() => {
        if (fen95EditRequestRef.current !== requestId) return
        setFen95EditPropertyLoading(false)
        setFen95EditPropertyError("属性加载失败")
      })
  }

  function closeFen95EditDialog() {
    if (fen95EditSaving || fen95EditUploading) return
    fen95EditRequestRef.current += 1
    setFen95Edit(null)
    setFen95EditPropertyRows([])
    setFen95EditPropertyLoading(false)
    setFen95EditPropertyError("")
  }

  async function uploadListingImage(file: File): Promise<string> {
    const formData = new FormData()
    formData.append("image", file)
    const response = await apiForm<{ key: string; url: string }>("/media/images", formData)
    if (response.code !== 0 || !response.data?.url) {
      throw new Error(response.message || "图片上传失败")
    }
    return response.data.url
  }

  async function handleFen95EditUpload(selected: File[], target: "first" | "general") {
    if (!fen95Edit || !selected.length || fen95EditUploading) return
    setFen95EditUploading(true)
    setFen95EditError("")
    try {
      if (target === "first") {
        const url = await uploadListingImage(selected[0])
        setFen95Edit((current) => (current ? { ...current, firstImg: url } : current))
        return
      }
      const remain = MAX_FEN95_LISTING_IMAGES - fen95Edit.generalImgs.length
      if (remain <= 0) {
        setFen95EditError(`轮播图最多 ${MAX_FEN95_LISTING_IMAGES} 张`)
        return
      }
      const batch = selected.slice(0, remain)
      const uploaded: string[] = []
      let failed = ""
      for (const file of batch) {
        try {
          uploaded.push(await uploadListingImage(file))
        } catch (exc) {
          failed = exc instanceof Error ? exc.message : "图片上传失败"
          break
        }
      }
      if (uploaded.length) {
        setFen95Edit((current) => {
          if (!current) return current
          const merged = Array.from(new Set([...current.generalImgs, ...uploaded])).slice(0, MAX_FEN95_LISTING_IMAGES)
          return { ...current, generalImgs: merged, firstImg: current.firstImg || merged[0] || "" }
        })
      }
      if (failed) {
        setFen95EditError(failed)
      } else if (selected.length > batch.length) {
        setFen95EditError(`轮播图最多 ${MAX_FEN95_LISTING_IMAGES} 张，已忽略多余的图片`)
      }
    } catch (exc) {
      setFen95EditError(exc instanceof Error ? exc.message : "图片上传失败")
    } finally {
      setFen95EditUploading(false)
    }
  }

  function removeFen95EditImage(index: number) {
    setFen95Edit((current) => {
      if (!current) return current
      const removed = current.generalImgs[index]
      const nextImgs = current.generalImgs.filter((_, cursor) => cursor !== index)
      return {
        ...current,
        generalImgs: nextImgs,
        firstImg: current.firstImg === removed ? nextImgs[0] || "" : current.firstImg,
      }
    })
  }

  function promoteFen95EditFirstImg(url: string) {
    setFen95Edit((current) => (current ? { ...current, firstImg: url } : current))
  }

  async function submitFen95Edit(event: FormEvent) {
    event.preventDefault()
    if (!fen95Edit || fen95EditSaving || fen95EditUploading) return
    const title = fen95Edit.title.trim()
    const price = Math.round(Number(fen95Edit.price))
    const validImages = Array.from(
      new Set(fen95Edit.generalImgs.map((url) => url.trim()).filter((url) => url.startsWith("https://"))),
    )
    const firstImg = fen95Edit.firstImg.trim() || validImages[0] || ""
    if (!title) {
      setFen95EditError("请填写挂售标题")
      return
    }
    if (!Number.isFinite(price) || price <= 0) {
      setFen95EditError("请填写有效的售价（元）")
      return
    }
    if (!firstImg.startsWith("https://")) {
      setFen95EditError("主图须为 https:// 开头")
      return
    }
    if (validImages.length < 2) {
      setFen95EditError("至少需要 2 张 https:// 轮播图")
      return
    }
    for (const row of fen95EditPropertyRows.filter((item) => item.is_required === 1)) {
      if (!fen95Edit.propertyValues?.[String(row.id)]?.trim()) {
        setFen95EditError(`请填写必填属性「${row.name}」`)
        return
      }
    }
    const publicPayload = fen95PublicPayload(fen95Edit.publicValues)
    const propertyList = fen95EditPropertyRows
      .map((row) => ({
        id: row.id,
        name: row.name,
        property_type: row.property_type,
        value: (fen95Edit.propertyValues?.[String(row.id)] || "").trim(),
      }))
      .filter((row) => row.value)
    setFen95EditSaving(true)
    setFen95EditError("")
    const listingId = fen95Edit.listing.id
    try {
      const result = await api<{ listing_id: number; remote_status: string; price?: string }>(
        "/platform-products/update-info",
        {
          method: "POST",
          body: JSON.stringify({
            listing_id: listingId,
            fen95: {
              title,
              price,
              first_img: firstImg,
              general_imgs: validImages,
              ...publicPayload,
              property_list: propertyList,
            },
          }),
        },
      )
      if (result.code !== 0) {
        setFen95EditError(result.message || "修改商品信息失败")
        return
      }
      setListings((current) =>
        current
          ? {
              ...current,
              items: current.items.map((row) =>
                row.id === listingId
                  ? {
                      ...row,
                      desired_status: "active",
                      remote_status: result.data?.remote_status || "publishing",
                      price: result.data?.price ?? row.price,
                      published_at: new Date().toISOString(),
                      delisted_at: null,
                      fen95_editable: false,
                      fen95_edit_label: "",
                      fen95_audit: null,
                      fen95_remote_status: null,
                      fen95_fields: {
                        ...(row.fen95_fields || {}),
                        title,
                        price,
                        first_img: firstImg,
                        general_imgs: validImages,
                        ...publicPayload,
                        property_list: propertyList.length
                          ? propertyList
                          : (row.fen95_fields?.property_list ?? []),
                      },
                    }
                  : row,
              ),
            }
          : current,
      )
      fen95EditRequestRef.current += 1
      setFen95Edit(null)
      toast.success(result.message || "商品信息已提交，等待平台处理")
    } catch {
      setFen95EditError("修改商品信息失败，请检查网络连接")
    } finally {
      setFen95EditSaving(false)
    }
  }

  function openWechatMpEditDialog(item: Listing) {
    const fields = item.wechat_mp_fields || {}
    const rawImages = Array.isArray(fields.images)
      ? Array.from(
          new Set(
            fields.images
              .map((url) => String(url || "").trim())
              .filter((url) => url.startsWith("https://")),
          ),
        )
      : []
    const rawCover = String(fields.cover || "").trim()
    const cover = rawCover.startsWith("https://") ? rawCover : rawImages[0] || ""
    const images = cover && !rawImages.includes(cover) ? [cover, ...rawImages] : rawImages
    const priceRaw = fields.price ?? (item.price ?? "")
    const priceNumber = Number(priceRaw)
    const price =
      priceRaw !== "" && priceRaw !== null && Number.isFinite(priceNumber) ? String(priceNumber) : ""
    const specs = (Array.isArray(fields.specs) ? fields.specs : [])
      .map((entry) => ({ label: String(entry?.label ?? "").trim(), value: String(entry?.value ?? "").trim() }))
      .filter((entry) => entry.label && entry.value)
    const brandIdValue = fields.brand_id
    setWechatEdit({
      listing: item,
      title: String(fields.title || item.product_title || ""),
      price,
      cover,
      images: images.slice(0, MAX_WECHAT_MP_LISTING_IMAGES),
      brandId:
        brandIdValue !== null && brandIdValue !== undefined && String(brandIdValue).trim() !== ""
          ? String(brandIdValue)
          : "",
      brandName: String(fields.brand_name || "").trim(),
      categoryName: String(fields.category_name || "").trim(),
      seriesId: String(fields.series_id || "").trim(),
      seriesName: String(fields.series_name || "").trim(),
      condition: String(fields.condition || "").trim(),
      specs,
      accessories: String(fields.accessories || "").trim(),
      careNote: String(fields.care_note || "").trim(),
      defects: String(fields.defects || "").trim(),
      material: String(fields.material || "").trim(),
      size: String(fields.size || "").trim(),
    })
    setWechatEditCustomSpecOpen(false)
    setWechatEditCustomSpecName("")
    setWechatEditError("")
  }

  function closeWechatEditDialog() {
    if (wechatEditSaving || wechatEditUploading) return
    setWechatEdit(null)
    setWechatEditError("")
    setWechatEditCustomSpecOpen(false)
    setWechatEditCustomSpecName("")
  }

  async function handleWechatEditUpload(selected: File[], target: "cover" | "images") {
    if (!wechatEdit || !selected.length || wechatEditUploading) return
    setWechatEditUploading(true)
    setWechatEditError("")
    try {
      if (target === "cover") {
        const url = await uploadListingImage(selected[0])
        setWechatEdit((current) => (current ? { ...current, cover: url } : current))
        return
      }
      const remain = MAX_WECHAT_MP_LISTING_IMAGES - wechatEdit.images.length
      if (remain <= 0) {
        setWechatEditError(`商品图最多 ${MAX_WECHAT_MP_LISTING_IMAGES} 张`)
        return
      }
      const batch = selected.slice(0, remain)
      const uploaded: string[] = []
      let failed = ""
      for (const file of batch) {
        try {
          uploaded.push(await uploadListingImage(file))
        } catch (exc) {
          failed = exc instanceof Error ? exc.message : "图片上传失败"
          break
        }
      }
      if (uploaded.length) {
        setWechatEdit((current) => {
          if (!current) return current
          const merged = Array.from(new Set([...current.images, ...uploaded])).slice(
            0,
            MAX_WECHAT_MP_LISTING_IMAGES,
          )
          return { ...current, images: merged, cover: current.cover || merged[0] || "" }
        })
      }
      if (failed) {
        setWechatEditError(failed)
      } else if (selected.length > batch.length) {
        setWechatEditError(`商品图最多 ${MAX_WECHAT_MP_LISTING_IMAGES} 张，已忽略多余的图片`)
      }
    } catch (exc) {
      setWechatEditError(exc instanceof Error ? exc.message : "图片上传失败")
    } finally {
      setWechatEditUploading(false)
    }
  }

  function removeWechatEditImage(index: number) {
    setWechatEdit((current) => {
      if (!current) return current
      const removed = current.images[index]
      const nextImages = current.images.filter((_, cursor) => cursor !== index)
      return {
        ...current,
        images: nextImages,
        cover: current.cover === removed ? nextImages[0] || "" : current.cover,
      }
    })
  }

  function promoteWechatEditCover(url: string) {
    setWechatEdit((current) => (current ? { ...current, cover: url } : current))
  }

  // 小程序规格参数：勾选 / 取消规格与填写规格值
  function toggleWechatEditSpec(label: string) {
    setWechatEdit((current) => {
      if (!current) return current
      if (current.specs.some((item) => item.label === label)) {
        return { ...current, specs: current.specs.filter((item) => item.label !== label) }
      }
      return { ...current, specs: [...current.specs, { label, value: "" }] }
    })
  }

  // 顶部「材质」「尺寸」与规格参数同名项同义：改一边时同步另一边，避免小程序顶部卡片与规格参数展示不一致
  function updateWechatEditAttr(key: "material" | "size", value: string) {
    const label = key === "material" ? "材质" : "尺寸"
    setWechatEdit((current) => {
      if (!current) return current
      return {
        ...current,
        [key]: value,
        specs: current.specs.map((item) => (item.label === label ? { ...item, value } : item)),
      }
    })
  }

  function updateWechatEditSpecValue(label: string, value: string) {
    setWechatEdit((current) => {
      if (!current) return current
      const next = {
        ...current,
        specs: current.specs.map((item) => (item.label === label ? { ...item, value } : item)),
      }
      if (label === "材质") next.material = value
      if (label === "尺寸") next.size = value
      return next
    })
  }

  function addWechatEditCustomSpec() {
    const label = wechatEditCustomSpecName.trim()
    if (!label) return
    setWechatEdit((current) => {
      if (!current) return current
      if (current.specs.some((item) => item.label === label)) return current
      return { ...current, specs: [...current.specs, { label, value: "" }] }
    })
    setWechatEditCustomSpecName("")
    setWechatEditCustomSpecOpen(false)
  }

  async function submitWechatEdit(event: FormEvent) {
    event.preventDefault()
    if (!wechatEdit || wechatEditSaving || wechatEditUploading) return
    const title = wechatEdit.title.trim()
    const priceNumber = Number(wechatEdit.price)
    const validImages = Array.from(
      new Set(wechatEdit.images.map((url) => url.trim()).filter((url) => url.startsWith("https://"))),
    )
    const cover = wechatEdit.cover.trim() || validImages[0] || ""
    if (!title) {
      setWechatEditError("请填写挂售标题")
      return
    }
    if (!Number.isFinite(priceNumber) || priceNumber <= 0) {
      setWechatEditError("请填写有效的售价（元）")
      return
    }
    if (!cover.startsWith("https://")) {
      setWechatEditError("主图须为 https:// 开头")
      return
    }
    const orderedImages = Array.from(new Set([cover, ...validImages]))
    if (orderedImages.length > MAX_WECHAT_MP_LISTING_IMAGES) {
      setWechatEditError(`商品图最多 ${MAX_WECHAT_MP_LISTING_IMAGES} 张`)
      return
    }
    const price = Math.round(priceNumber * 100) / 100
    const normalizedSpecs = wechatEdit.specs
      .map((item) => ({ label: item.label.trim(), value: item.value.trim() }))
      .filter((item) => item.label && item.value)
    setWechatEditSaving(true)
    setWechatEditError("")
    const listingId = wechatEdit.listing.id
    try {
      const result = await api<{
        listing_id: number
        remote_status: string
        price?: string
        title?: string
        wechat_mp_fields?: WechatMpListingFields
      }>("/platform-products/update-info", {
        method: "POST",
        body: JSON.stringify({
          listing_id: listingId,
          title,
          price,
          cover,
          images: orderedImages,
          condition: wechatEdit.condition,
          material: wechatEdit.material.trim(),
          size: wechatEdit.size.trim(),
          defects: wechatEdit.defects.trim(),
          accessories: wechatEdit.accessories.trim(),
          care_note: wechatEdit.careNote.trim(),
          specs: normalizedSpecs,
          series_id: wechatEdit.seriesId,
          series_name: wechatEdit.seriesId ? wechatEdit.seriesName : "",
        }),
      })
      if (result.code !== 0) {
        setWechatEditError(result.message || "修改商品信息失败")
        return
      }
      const currentListing = wechatEdit.listing
      const nextStatus = result.data?.remote_status || currentListing.remote_status
      const editableStatus = ["active", "inactive", "delisted", "listed"].includes(nextStatus)
      const nextPrice = result.data?.price ?? String(price)
      const nextTitle = result.data?.title || title
      const savedFields = result.data?.wechat_mp_fields
      const nextFields: WechatMpListingFields =
        savedFields && typeof savedFields === "object"
          ? savedFields
          : {
              ...(currentListing.wechat_mp_fields || {}),
              title: nextTitle,
              price: nextPrice,
              cover,
              images: orderedImages,
              condition: wechatEdit.condition,
              specs: normalizedSpecs,
              accessories: wechatEdit.accessories.trim(),
              care_note: wechatEdit.careNote.trim(),
              defects: wechatEdit.defects.trim(),
              material: wechatEdit.material.trim(),
              size: wechatEdit.size.trim(),
              series_id: wechatEdit.seriesId,
              series_name: wechatEdit.seriesId ? wechatEdit.seriesName : "",
            }
      setListings((current) =>
        current
          ? {
              ...current,
              items: current.items.map((row) =>
                row.id === listingId
                  ? {
                      ...row,
                      remote_status: nextStatus,
                      price: nextPrice,
                      last_error: null,
                      needs_sync: false,
                      sync_fields: [],
                      sync_marked_at: null,
                      wechat_mp_fields: nextFields,
                      wechat_mp_editable: editableStatus,
                      wechat_mp_edit_label:
                        nextStatus === "inactive" || nextStatus === "delisted"
                          ? "已下架"
                          : editableStatus
                            ? "在售"
                            : "",
                    }
                  : row,
              ),
            }
          : current,
      )
      setWechatEdit(null)
      setWechatEditCustomSpecOpen(false)
      setWechatEditCustomSpecName("")
      toast.success(result.message || "小程序商品信息已修改并同步")
    } catch {
      setWechatEditError("修改商品信息失败，请检查网络连接")
    } finally {
      setWechatEditSaving(false)
    }
  }

  function renderListingActions(item: Listing) {
    const busy = listActingId === item.id
    const inactive = listingIsInactive(item)
    const fen95Returned = listingFen95Returned(item)
    const editButton = listingFen95Editable(item) ? (
      <Button
        type="button"
        size="sm"
        variant="outline"
        disabled={busy}
        onClick={() => openFen95EditDialog(item)}
      >
        修改信息
      </Button>
    ) : listingWechatMpEditable(item) ? (
      <Button
        type="button"
        size="sm"
        variant="outline"
        disabled={busy}
        onClick={() => openWechatMpEditDialog(item)}
      >
        修改信息
      </Button>
    ) : null
    if (inactive) {
      return (
        <div className="flex flex-wrap items-center gap-2">
          {editButton}
          <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => void republishListing(item)}>
            重新上架
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            className="text-destructive hover:text-destructive"
            disabled={busy}
            onClick={() => void deleteListing(item)}
          >
            删除
          </Button>
        </div>
      )
    }
    if (fen95Returned) {
      return (
        <div className="flex flex-wrap items-center gap-2">
          {editButton}
          <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => void republishListing(item)}>
            重新上架
          </Button>
        </div>
      )
    }
    if (canUnpublish && listingCanUnpublish(item)) {
      return (
        <div className="flex flex-wrap items-center gap-2">
          {editButton}
          <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => void unpublishListing(item)}>
            下架
          </Button>
        </div>
      )
    }
    return editButton ?? <span className="text-xs text-muted-foreground">—</span>
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="text-xs font-medium tracking-wide text-muted-foreground uppercase">渠道挂售</p>
          <h1 className="mt-1 font-serif text-2xl font-medium tracking-tight">{isRecords ? "挂售任务" : "多平台挂售"}</h1>
          {/* <p className="mt-2 max-w-2xl text-sm text-muted-foreground">
            {isRecords
              ? "按店铺查看各渠道挂售状态与远端结果。"
              : "为每件商品按店铺分别配置文案与售价。国内渠道使用中文，eBay 须使用英文标题与描述。"}
          </p> */}
        </div>
        {!isRecords ? (
          <Link
            href="/publishing/records"
            className="inline-flex items-center gap-1.5 rounded-lg border bg-card px-3 py-2 text-sm hover:bg-muted"
          >
            查看挂售任务
            <ChevronRight className="size-4" />
          </Link>
        ) : null}
      </div>

      {error ? <div className="rounded-lg border border-destructive/30 bg-destructive/5 p-4 text-sm text-destructive">{error}</div> : null}

      {loading ? (
        <p className="rounded-xl border bg-card p-10 text-center text-sm text-muted-foreground">正在加载…</p>
      ) : isRecords ? (
        <section className="overflow-hidden rounded-xl border bg-card">
          <div className="border-b px-5 py-4">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <h2 className="text-sm font-semibold">全部挂售任务</h2>
                {/* <p className="mt-1 text-xs text-muted-foreground">期望状态与平台实际状态分列展示。</p> */}
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <div className="relative">
                  <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
                  <Input
                    value={listQuery}
                    onChange={(event) => setListQuery(event.target.value)}
                    placeholder="搜索商品名称或编号"
                    className="h-9 w-60 pl-9"
                  />
                </div>
                <FilterSelect
                  label="平台"
                  value={platformFilter}
                  onValueChange={(value) => {
                    setPlatformFilter(value)
                    setListPage(1)
                  }}
                  options={LIST_PLATFORM_OPTIONS}
                  highlight={platformFilter !== "all"}
                />
              </div>
            </div>
          </div>
          {listings?.items.length ? (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[1080px] text-left text-sm">
                <thead className="border-b bg-muted/30 text-xs text-muted-foreground">
                  <tr>
                    {["商品", "平台 / 店铺", "期望状态", "平台状态", "价格", "上架时间", "下架时间", "平台刊登 ID", "操作"].map((name) => (
                      <th key={name} className="px-5 py-3 font-medium">
                        {name}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {listings.items.map((item) => (
                    <tr key={item.id}>
                      <td className="px-5 py-3">
                        <div className="flex items-center gap-3">
                          <ProductThumbnail id={item.product_id} hasImage={Boolean(item.has_image)} />
                          <div className="min-w-0">
                            <Link href={`/products/${item.product_id}`} className="font-medium hover:underline">
                              {item.product_title}
                            </Link>
                            <p className="text-xs text-muted-foreground">{item.product_no}</p>
                          </div>
                        </div>
                      </td>
                      <td className="px-5 py-3">
                        {item.platform}
                        <p className="text-xs text-muted-foreground">{item.shop}</p>
                      </td>
                      <td className="px-5 py-3">{statusLabels[item.desired_status] || item.desired_status}</td>
                      <td className="px-5 py-3">
                        <div className="flex flex-col gap-1">
                          <span
                            className={cn((item.remote_status === "failed" || item.desired_status === "failed") && "text-destructive")}
                            title={listingFen95StatusHint(item)}
                          >
                            {listingFen95StatusLabel(item)}
                          </span>
                          {item.needs_sync ? (
                            <span
                              title={listingSyncHint(item.sync_fields, item.platform_code)}
                              className="inline-flex w-fit items-center rounded-md border border-amber-200/80 bg-amber-50 px-1.5 py-0.5 text-[11px] font-medium leading-none text-amber-900 dark:border-amber-900/50 dark:bg-amber-950/40 dark:text-amber-100"
                            >
                              待同步
                            </span>
                          ) : null}
                          {(item.remote_status === "failed" || item.desired_status === "failed") && (item.fen95_audit?.reason || item.last_error) ? (
                            <p className="max-w-[200px] truncate text-xs text-destructive" title={item.fen95_audit?.reason || item.last_error || undefined}>
                              {listingFen95Returned(item) ? item.fen95_audit?.reason || item.last_error : item.last_error}
                            </p>
                          ) : null}
                        </div>
                      </td>
                      <td className="px-5 py-3 tabular-nums">
                        {item.currency} {Number(item.price).toFixed(2)}
                      </td>
                      <td className="px-5 py-3 text-xs text-muted-foreground">{formatListingTime(item.published_at)}</td>
                      <td className="px-5 py-3 text-xs text-muted-foreground">{formatListingTime(item.delisted_at)}</td>
                      <td className="px-5 py-3 text-muted-foreground">
                        {item.platform_code === "ebay" || item.ebay_listing_id || item.ebay_view_item_url ? (
                          <div className="space-y-1 text-xs">
                            {item.ebay_listing_id ? (
                              <p>
                                Item{" "}
                                {item.ebay_view_item_url ? (
                                  <a href={item.ebay_view_item_url} target="_blank" rel="noreferrer" className="font-mono text-sky-700 underline dark:text-sky-400">
                                    {item.ebay_listing_id}
                                  </a>
                                ) : (
                                  <span className="font-mono">{item.ebay_listing_id}</span>
                                )}
                              </p>
                            ) : null}
                            {item.ebay_offer_id || item.external_listing_id ? (
                              <p className="text-muted-foreground">Offer {item.ebay_offer_id || item.external_listing_id}</p>
                            ) : null}
                            {item.external_sku ? <p className="text-muted-foreground">SKU {item.external_sku}</p> : null}
                          </div>
                        ) : (
                          item.external_listing_id || "—"
                        )}
                      </td>
                      <td className="px-5 py-3">{renderListingActions(item)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="flex min-h-56 flex-col items-center justify-center text-center">
              <Store className="size-7 text-muted-foreground" />
              <p className="mt-3 text-sm font-medium">{hasListFilters ? "没有符合条件的挂售任务" : "暂无挂售任务"}</p>
              <p className="mt-1 text-xs text-muted-foreground">
                {hasListFilters ? "试试调整搜索关键词或平台筛选。" : "完成店铺接入后，可在多平台挂售工作台提交挂售。"}
              </p>
            </div>
          )}
          {listTotal > 0 ? (
            <div className="flex flex-wrap items-center justify-between gap-3 border-t px-5 py-3 text-sm">
              <span className="text-muted-foreground">共 {listTotal} 条</span>
              <div className="flex flex-wrap items-center gap-3">
                <button
                  type="button"
                  disabled={listPage <= 1 || loading}
                  onClick={() => setListPage(listPage - 1)}
                  className="rounded border px-3 py-1 disabled:opacity-40"
                >
                  上一页
                </button>
                <span className="tabular-nums">
                  {listPage} / {listTotalPages}
                </span>
                <button
                  type="button"
                  disabled={listPage >= listTotalPages || loading}
                  onClick={() => setListPage(listPage + 1)}
                  className="rounded border px-3 py-1 disabled:opacity-40"
                >
                  下一页
                </button>
                <FilterSelect
                  label="每页条数"
                  value={String(listPageSize)}
                  highlight={false}
                  onValueChange={(value) => {
                    setListPageSize(Number(value))
                    setListPage(1)
                  }}
                  className="h-8 min-w-24"
                  options={[10, 20, 50].map((size) => ({ value: String(size), label: `${size} 条/页` }))}
                />
              </div>
            </div>
          ) : null}
        </section>
      ) : (
        <>
          <div className="grid gap-5 xl:grid-cols-[minmax(0,1.2fr)_minmax(320px,0.8fr)] xl:items-start">
            <div className="min-w-0 space-y-5">
              <Step
                number={1}
                title="选择挂售平台与店铺"
                hint={presetPlatform
                  ? `已默认选择「${presetPlatformName}」，可继续选择其他平台；各平台店铺和售价分别配置。`
                  : "可同时选择多个平台；选择平台后默认勾选其下已启用店铺，多店铺时可单独取消。eBay 使用英文刊登。"}
              >
                <div className="grid gap-3 sm:grid-cols-2">
                  {activePlatforms.map((platform) => {
                    const selected = selectedPlatformCodes.includes(platform.code)
                    const enabledAccounts = platform.accounts.filter((account) => account.status === "enabled")
                    return (
                      <div
                        key={platform.id}
                        className={cn(
                          "rounded-xl border p-4 transition-colors",
                          selected ? "border-foreground/30 bg-muted/30 ring-1 ring-foreground/10" : "",
                          presetPlatform === platform.code && selected && "border-primary/40",
                        )}
                      >
                        <button
                          type="button"
                          onClick={() => togglePlatform(platform.code)}
                          className={cn("w-full text-left", !selected && "hover:opacity-90")}
                        >
                          <div className="flex items-start justify-between gap-2">
                            <p className="font-medium">{platform.name}</p>
                            <PlatformLangBadge code={platform.code} />
                          </div>
                          <p className="mt-2 text-xs leading-relaxed text-muted-foreground">{PLATFORM_HINT[platform.code]}</p>
                          {!selected && (
                            <p className="mt-3 text-xs text-muted-foreground">
                              {enabledAccounts.length ? `${enabledAccounts.length} 个可用店铺` : "暂无已启用店铺"}
                            </p>
                          )}
                        </button>
                        {selected && (
                          <div className="mt-3 space-y-2 border-t border-border/60 pt-3">
                            {platform.accounts.length ? (
                              platform.accounts.map((account) => (
                                <label
                                  key={account.id}
                                  className="flex cursor-pointer items-center gap-2 rounded-md border bg-background/60 px-3 py-2 text-sm"
                                >
                                  <input
                                    type="checkbox"
                                    disabled={account.status !== "enabled"}
                                    checked={selectedAccounts.includes(account.id)}
                                    onChange={(event) => toggleAccount(account.id, event.target.checked)}
                                    className="size-4 accent-foreground"
                                  />
                                  <span className="flex-1">{account.name}</span>
                                  <span className="text-xs text-muted-foreground">
                                    {account.status === "enabled" ? account.currency || "已连接" : "未启用"}
                                  </span>
                                </label>
                              ))
                            ) : (
                              <p className="rounded-md bg-muted/50 px-3 py-3 text-xs text-muted-foreground">尚未连接店铺</p>
                            )}
                          </div>
                        )}
                      </div>
                    )
                  })}
                </div>
                <Link href="/platforms" className="mt-4 inline-flex items-center gap-1.5 text-sm font-medium underline underline-offset-4">
                  店铺接入与授权
                  <ExternalLink className="size-3.5" />
                </Link>
              </Step>

              <Step
                number={2}
                title="选择商品"
                hint="可多选、跨页保留已选；支持从商品库批量带入。仅自有可售商品可挂售。"
              >
                <div className="flex flex-wrap items-center gap-3">
                  <div className="relative min-w-[240px] flex-1 max-w-md">
                    <Search className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
                    <input
                      value={query}
                      onChange={(event) => {
                        setQuery(event.target.value)
                        setLoading(true)
                      }}
                      placeholder="搜索商品名称或编号"
                      aria-label="搜索待挂售商品"
                      className="h-9 w-full rounded-md border bg-background pr-3 pl-9 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
                    />
                  </div>
                  <span className="text-xs text-muted-foreground">
                    已选 <span className="font-medium text-foreground">{selectedProductIds.length}</span> 件
                    {selectedProductIds.length ? (
                      <button type="button" onClick={clearSelectedProducts} className="ml-2 underline underline-offset-2">
                        清空
                      </button>
                    ) : null}
                  </span>
                </div>
                {selectableOnPage.length ? (
                  <label className="mt-3 flex cursor-pointer items-center gap-2 text-sm text-muted-foreground">
                    <input
                      type="checkbox"
                      checked={allPageSelected}
                      onChange={toggleAllOnPage}
                      className="size-4 accent-foreground"
                    />
                    本页全选（{selectableOnPage.length} 件）
                  </label>
                ) : null}
                <div className="mt-3 max-h-[min(28rem,55vh)] overflow-y-auto overscroll-y-contain rounded-lg border [scrollbar-gutter:stable]">
                  {productItems.length ? (
                    <div className="divide-y">
                      {productItems.map((product) => (
                        <label
                          key={product.id}
                          className="flex cursor-pointer items-start gap-3 px-3 py-3 hover:bg-muted/40"
                        >
                          <input
                            type="checkbox"
                            checked={selectedProductIds.includes(product.id)}
                            onChange={(event) => setProductSelected(product, event.target.checked)}
                            className="mt-4 size-4 shrink-0 accent-foreground"
                          />
                          <ProductThumbnail id={product.id} hasImage={product.has_image} className="size-14" />
                          <span className="min-w-0 flex-1 py-0.5">
                            <span className="block text-sm font-medium leading-snug wrap-break-word line-clamp-3">
                              {product.title?.trim() || "（无标题）"}
                            </span>
                            <span className="mt-1.5 block font-mono text-xs text-muted-foreground wrap-break-word">
                              {product.product_no}
                            </span>
                            <ProductAttributeChips product={product} className="mt-2" />
                          </span>
                          <span
                            className={cn(
                              "mt-0.5 shrink-0 self-start rounded-md border px-2 py-1 text-xs",
                              product.has_image ? "text-emerald-700 dark:text-emerald-400" : "text-amber-700 dark:text-amber-400",
                            )}
                          >
                            {product.has_image ? "主图齐全" : "缺少主图"}
                          </span>
                        </label>
                      ))}
                    </div>
                  ) : (
                    <p className="p-8 text-center text-sm text-muted-foreground">暂无符合条件的自有可售商品</p>
                  )}
                </div>
                {productTotal > PRODUCT_PAGE_SIZE ? (
                  <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-sm">
                    <span className="text-muted-foreground">
                      共 {productTotal} 件 · 第 {productPage} / {productPageCount} 页
                    </span>
                    <div className="flex items-center gap-2">
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        disabled={productPage <= 1 || loading}
                        onClick={() => {
                          setProductPage((page) => Math.max(1, page - 1))
                          setLoading(true)
                        }}
                      >
                        上一页
                      </Button>
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        disabled={productPage >= productPageCount || loading}
                        onClick={() => {
                          setProductPage((page) => page + 1)
                          setLoading(true)
                        }}
                      >
                        下一页
                      </Button>
                    </div>
                  </div>
                ) : null}
              </Step>

              <Step
                number={3}
                title="渠道文案与售价"
                hint="售价按每件商品分别填写（默认取自商品库标价）。批量操作仅同步标题，不会对所有商品使用同一价格。"
              >
                {chosen.length && selectedAccounts.length ? (
                  <div className="space-y-6">
                    {chosen.length > 1 ? (
                      <div className="flex flex-wrap items-center gap-2 rounded-lg border bg-muted/15 px-4 py-3">
                        <p className="text-xs text-muted-foreground">
                          已选 {chosen.length} 件商品，各件标价不同；挂售售价在下方按商品单独维护。
                        </p>
                        <Button type="button" variant="secondary" size="sm" onClick={applyBulkListPrices}>
                          按商品标价刷新售价
                        </Button>
                        <Button type="button" variant="secondary" size="sm" onClick={applyBulkZhTitles}>
                          中文标题用商品名
                        </Button>
                      </div>
                    ) : null}
                    {chosen.map((product) => {
                      const referencePrice = formatProductReferencePrice(product)
                      return (
                      <div key={product.id} className="overflow-hidden rounded-lg border">
                        <div className="flex items-center gap-3 border-b bg-muted/15 px-4 py-3">
                          <ProductThumbnail id={product.id} hasImage={product.has_image} className="size-12" />
                          <div className="min-w-0 flex-1">
                            <p className="text-sm font-medium leading-snug wrap-break-word line-clamp-2">{product.title}</p>
                            <p className="mt-1 font-mono text-xs text-muted-foreground wrap-break-word">{product.product_no}</p>
                            <ProductAttributeChips product={product} className="mt-2" />
                            {referencePrice ? (
                              <p className="mt-2 text-xs tabular-nums text-muted-foreground">商品标价 {referencePrice}</p>
                            ) : null}
                          </div>
                        </div>
                        <div className="divide-y">
                          {selectedAccounts.map((accountId) => {
                            const target = accountMap.get(accountId)
                            if (!target) return null
                            const key = draftKey(product.id, accountId)
                            const draft = drafts[key] || emptyListingDraft(product)
                            const ebay = isEbayPlatform(target.platform.code)
                            const fen95Meta = fen95PropertyMap[product.id]
                            const ebayAspectMeta = draft.ebayCategoryId
                              ? ebayAspectMap[`${accountId}:${draft.ebayCategoryId}`]
                              : undefined
                            return (
                              <div key={accountId} className={cn("p-4", ebay && "bg-sky-50/40 dark:bg-sky-950/15")}>
                                <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                                  <p className="text-sm font-medium">
                                    {target.platform.name} · {target.account.name}
                                  </p>
                                  <PlatformLangBadge code={target.platform.code} />
                                </div>
                                {ebay ? (
                                  <div className="grid gap-3">
                                    <div className="space-y-1.5">
                                      <Label htmlFor={`${key}-title-en`}>Listing title (English)</Label>
                                      <Input
                                        id={`${key}-title-en`}
                                        value={draft.titleEn}
                                        onChange={(event) => updateDraft(product.id, accountId, { titleEn: event.target.value })}
                                        placeholder="e.g. Chanel Classic Flap Bag Medium Black Caviar"
                                        className="font-mono text-sm"
                                      />
                                      <p className="text-xs text-muted-foreground">至少 5 个字符，勿使用中文。</p>
                                    </div>
                                    <div className="space-y-1.5">
                                      <Label htmlFor={`${key}-brand-en`}>Brand (item specific)</Label>
                                      <Input
                                        id={`${key}-brand-en`}
                                        value={draft.brandEn}
                                        onChange={(event) => updateDraft(product.id, accountId, { brandEn: event.target.value })}
                                        placeholder="e.g. Chanel"
                                        className="font-mono text-sm"
                                      />
                                    </div>
                                    <div className="space-y-1.5">
                                      <Label>eBay 类目（叶子）</Label>
                                      <EbayCategorySearchSelect
                                        value={draft.ebayCategoryId}
                                        selectedLabel={draft.ebayCategoryLabel}
                                        onSelect={(next, label) => {
                                          const switched = next !== draft.ebayCategoryId
                                          if (switched) {
                                            // 换类目后允许对新类目重新预填
                                            for (const refKey of aspectPrefillRef.current) {
                                              if (refKey.startsWith(`${key}:`)) aspectPrefillRef.current.delete(refKey)
                                            }
                                          }
                                          updateDraft(product.id, accountId, {
                                            ebayCategoryId: next,
                                            ebayCategoryLabel: label,
                                            // 类目属性随叶子类目变化，切换后清空旧值并重新预填
                                            ...(switched ? { ebayAspects: {} } : {}),
                                          })
                                        }}
                                      />
                                      <p className="text-xs text-muted-foreground">
                                        {draft.ebayCategoryId
                                          ? `已选叶子类目 ID ${draft.ebayCategoryId}，必填属性在下方填写。`
                                          : "留空时使用本地类目映射或店铺 config 的默认类目；可到「平台管理 → eBay 类目」同步类目树与维护映射。"}
                                      </p>
                                    </div>
                                    {draft.ebayCategoryId ? (
                                      <div className="space-y-3 rounded-lg border bg-muted/20 p-3">
                                        <div className="flex flex-wrap items-center justify-between gap-2">
                                          <Label>eBay 商品属性（aspects）</Label>
                                          <span className="text-xs text-muted-foreground">
                                            {ebayAspectMeta?.loading ? "加载中…" : `${ebayAspectMeta?.list.length ?? 0} 项`}
                                          </span>
                                        </div>
                                        {ebayAspectMeta?.error ? (
                                          <p className="text-xs text-amber-700 dark:text-amber-300">{ebayAspectMeta.error}</p>
                                        ) : ebayAspectMeta?.loading ? (
                                          <p className="text-xs text-muted-foreground">属性加载中…</p>
                                        ) : !ebayAspectMeta || !ebayAspectMeta.list.length ? (
                                          <p className="text-xs text-muted-foreground">
                                            该类目暂无属性定义（Brand 使用上方 Brand 字段，提交时后端会自动补齐必填项）。
                                          </p>
                                        ) : (
                                          <div className="grid gap-3 sm:grid-cols-2">
                                            {ebayAspectMeta.list.map((row, index) => (
                                              <EbayAspectField
                                                key={row.name}
                                                idBase={`${key}-aspect-${index}`}
                                                row={row}
                                                value={draft.ebayAspects?.[row.name] ?? ""}
                                                onOpen={() => {
                                                  if (!aspectRowNeedsTranslation(row)) return
                                                  translateAspectOnDemand(accountId, draft.ebayCategoryId, row.name)
                                                }}
                                                onChange={(value) =>
                                                  updateDraft(product.id, accountId, {
                                                    ebayAspects: { ...draft.ebayAspects, [row.name]: value },
                                                  })
                                                }
                                              />
                                            ))}
                                          </div>
                                        )}
                                      </div>
                                    ) : null}
                                    <div className="space-y-1.5">
                                      <div className="flex flex-wrap items-center justify-between gap-2">
                                        <Label htmlFor={`${key}-desc-en`}>Item description（图文 HTML）</Label>
                                        <div className="flex flex-wrap gap-2">
                                          <Button
                                            type="button"
                                            size="sm"
                                            variant="secondary"
                                            disabled={templateLoadingKey === key}
                                            onClick={() => void applyListingTemplate(product.id, accountId, "en")}
                                          >
                                            {templateLoadingKey === key ? "翻译生成中…" : "AI 翻译生成英文模版"}
                                          </Button>
                                          <Button
                                            type="button"
                                            size="sm"
                                            variant="outline"
                                            disabled={!draft.descriptionEn}
                                            onClick={() => setDescriptionPreviewKey(descriptionPreviewKey === key ? null : key)}
                                          >
                                            {descriptionPreviewKey === key ? "收起预览" : "预览"}
                                          </Button>
                                        </div>
                                      </div>
                                      <textarea
                                        id={`${key}-desc-en`}
                                        value={draft.descriptionEn}
                                        onChange={(event) => updateDraft(product.id, accountId, { descriptionEn: event.target.value })}
                                        rows={8}
                                        placeholder="可点击「套用英文图文模版」自动生成规格表 + 图集 HTML…"
                                        className="w-full rounded-md border bg-background px-3 py-2 font-mono text-xs outline-none focus-visible:ring-2 focus-visible:ring-ring"
                                      />
                                      {draft.listingImageUrls.length ? (
                                        <p className="text-xs text-muted-foreground">
                                          图文模版含 {draft.listingImageUrls.length} 张图（至少 5 张展示），将一并提交给 eBay。
                                        </p>
                                      ) : null}
                                      {descriptionPreviewKey === key && draft.descriptionEn ? (
                                        <div
                                          className="prose prose-sm max-w-none rounded-md border bg-white p-4 dark:bg-background"
                                          dangerouslySetInnerHTML={{ __html: draft.descriptionEn }}
                                        />
                                      ) : null}
                                    </div>
                                    <div className="max-w-xs space-y-1.5">
                                      <Label htmlFor={`${key}-price`}>Price ({target.account.currency || "USD"})</Label>
                                      <Input
                                        id={`${key}-price`}
                                        type="number"
                                        min="0.01"
                                        step="0.01"
                                        value={draft.price}
                                        onChange={(event) => updateDraft(product.id, accountId, { price: event.target.value })}
                                      />
                                      {usdCnyRate && defaultProductPrice(product) ? (
                                        <p className="text-xs text-muted-foreground">
                                          售价 CNY{" "}
                                          {Number(defaultProductPrice(product)).toLocaleString("zh-CN", {
                                            minimumFractionDigits: 2,
                                            maximumFractionDigits: 2,
                                          })}{" "}
                                          已按 1 USD = {usdCnyRate} CNY 自动换算
                                        </p>
                                      ) : null}
                                    </div>
                                  </div>
                                ) : (
                                  <div className="grid gap-3 sm:grid-cols-2">
                                    <div className="space-y-1.5 sm:col-span-2">
                                      <Label htmlFor={`${key}-title-zh`}>挂售标题（中文）</Label>
                                      <Input
                                        id={`${key}-title-zh`}
                                        value={draft.titleZh}
                                        onChange={(event) => updateDraft(product.id, accountId, { titleZh: event.target.value })}
                                        placeholder={product.title}
                                      />
                                    </div>
                                    {target.platform.code === "fen95" ? (
                                    <div className="space-y-3 rounded-lg border bg-muted/20 p-3 sm:col-span-2">
                                      <div className="flex flex-wrap items-baseline justify-between gap-2">
                                        <Label>95分属性</Label>
                                        <span className="text-xs text-muted-foreground">
                                          {fen95Meta?.childCategoryId ? `类目 ${fen95Meta.childCategoryId} · ` : ""}
                                          {fen95Meta?.loading ? "加载中…" : `${fen95Meta?.list.length ?? 0} 项`}
                                        </span>
                                      </div>
                                      <div className="grid gap-3 sm:grid-cols-2">
                                        <Fen95PublicFieldItems
                                          values={draft.fen95Public ?? emptyFen95PublicValues()}
                                          onChange={(next) =>
                                            updateDraft(product.id, accountId, { fen95Public: next })
                                          }
                                          qualities={fen95Meta?.qualities ?? []}
                                          idPrefix={`${key}-fen95`}
                                        />
                                        {fen95Meta?.error ? (
                                          <p className="text-xs text-amber-700 dark:text-amber-300 sm:col-span-2">
                                            {fen95Meta.error}
                                          </p>
                                        ) : fen95Meta?.loading ? (
                                          <p className="text-xs text-muted-foreground sm:col-span-2">属性加载中…</p>
                                        ) : !fen95Meta || !fen95Meta.list.length ? (
                                          <p className="text-xs text-muted-foreground sm:col-span-2">
                                            该类目暂无属性（可直接提交）
                                          </p>
                                        ) : (
                                          fen95Meta.list.map((row) => (
                                            <div key={row.id} className="space-y-1.5">
                                              <Label htmlFor={`${key}-prop-${row.id}`}>
                                                {row.name}
                                                {row.is_required === 1 ? (
                                                  <span className="ml-0.5 text-destructive">*</span>
                                                ) : null}
                                                <span className="ml-1 text-[10px] font-normal text-muted-foreground">
                                                  {row.property_type === 0 ? "销售属性" : "基础属性"}
                                                </span>
                                              </Label>
                                              <Fen95PropertyValueField
                                                id={`${key}-prop-${row.id}`}
                                                row={row}
                                                value={draft.fen95Properties?.[String(row.id)] ?? ""}
                                                onChange={(value) =>
                                                  updateDraft(product.id, accountId, {
                                                    fen95Properties: {
                                                      ...draft.fen95Properties,
                                                      [String(row.id)]: value,
                                                    },
                                                  })
                                                }
                                              />
                                            </div>
                                          ))
                                        )}
                                      </div>
                                    </div>
                                    ) : null}
                                    <div className="space-y-1.5">
                                      <div className="flex flex-wrap items-baseline justify-between gap-2">
                                        <Label htmlFor={`${key}-price-zh`}>售价 ({target.account.currency || "CNY"})</Label>
                                        {referencePrice ? (
                                          <button
                                            type="button"
                                            className="text-xs text-muted-foreground underline underline-offset-2"
                                            onClick={() =>
                                              updateDraft(product.id, accountId, { price: defaultProductPrice(product) })
                                            }
                                          >
                                            填入商品标价
                                          </button>
                                        ) : null}
                                      </div>
                                      <Input
                                        id={`${key}-price-zh`}
                                        type="number"
                                        min="0.01"
                                        step="0.01"
                                        value={draft.price}
                                        onChange={(event) => updateDraft(product.id, accountId, { price: event.target.value })}
                                      />
                                    </div>
                                  </div>
                                )}
                              </div>
                            )
                          })}
                        </div>
                      </div>
                    )})}
                  </div>
                ) : (
                  <div className="flex min-h-32 items-center justify-center rounded-lg border border-dashed text-sm text-muted-foreground">
                    选择平台、商品与店铺后，在此填写各渠道文案与售价
                  </div>
                )}
              </Step>
            </div>

            <div className="space-y-5">
              <section className="rounded-xl border bg-card p-5 xl:sticky xl:top-5">
                <div className="flex items-center gap-2">
                  <CircleHelp className="size-4 text-muted-foreground" />
                  <h2 className="text-sm font-semibold">挂售前核对</h2>
                </div>
                <p className="mt-2 text-xs text-muted-foreground">
                  {selectedProductIds.length} 件商品 × {selectedAccounts.length} 个店铺 = {planCount} 条挂售计划
                </p>
                <div className="mt-5 max-h-64 space-y-3 overflow-y-auto">
                  {blockers.length ? (
                    blockers.map((blocker) => (
                      <div key={blocker} className="flex gap-2 text-sm text-amber-800 dark:text-amber-300">
                        <AlertCircle className="mt-0.5 size-4 shrink-0" />
                        <span>{blocker}</span>
                      </div>
                    ))
                  ) : (
                    <div className="flex gap-2 text-sm text-emerald-700 dark:text-emerald-400">
                      <Check className="size-4 shrink-0" />
                      文案、售价与店铺已就绪，可以提交
                    </div>
                  )}
                </div>
                <div className="mt-5 border-t pt-5 text-xs leading-relaxed text-muted-foreground">
                  <p>小程序 / 95分：走接口挂售；95分 自动使用商品类目、品牌与成色（按类目业务线映射），挂售表单按类目自动加载属性（必填项需填写），可在商品属性 fen95_publish 覆盖尺码/配件/货号/留言/还价/瑕疵等。</p>
                  <p className="mt-2">eBay：仅接受英文标题与描述；类目可在表单搜索选择（留空时按本地类目映射或店铺默认类目）；必填属性会随类目自动加载并在提交前校验。</p>
                </div>
                <Button type="button" className="mt-4 w-full" disabled={!canSubmit || submitting} onClick={() => void submitPublishing()}>
                  {submitting ? "提交中…" : `提交 ${planCount || ""} 条挂售任务`}
                </Button>
              </section>
            </div>
          </div>
        </>
      )}

      <Dialog
        open={Boolean(fen95Edit)}
        onOpenChange={(open) => {
          if (!open) closeFen95EditDialog()
        }}
      >
        <DialogContent className="max-w-2xl gap-0 p-0">
          {fen95Edit ? (
            <>
              <DialogHeader className="border-b p-5 pr-10 pb-4">
                <DialogTitle>修改 95分 商品信息</DialogTitle>
                <DialogDescription>
                  商品「{fen95Edit.listing.product_title}」当前为「{listingFen95EditLabel(fen95Edit.listing) || "可修改"}」，提交后将重新进入 95分 异步处理/内审并重新上架。
                </DialogDescription>
              </DialogHeader>
              <form onSubmit={submitFen95Edit} className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto p-5">
                {listingFen95Returned(fen95Edit.listing) && (fen95Edit.listing.fen95_audit?.reason || fen95Edit.listing.last_error) ? (
                  <div className="rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-xs text-destructive">
                    退回原因：{fen95Edit.listing.fen95_audit?.reason || fen95Edit.listing.last_error}
                  </div>
                ) : null}
                {fen95EditError ? (
                  <div className="rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-xs text-destructive">
                    {fen95EditError}
                  </div>
                ) : null}
                <div className="grid gap-4 sm:grid-cols-2">
                  <div className="space-y-1.5 sm:col-span-2">
                    <Label htmlFor="fen95-edit-title">挂售标题</Label>
                    <Input
                      id="fen95-edit-title"
                      value={fen95Edit.title}
                      maxLength={128}
                      placeholder="95分挂售标题"
                      onChange={(event) => setFen95Edit((current) => (current ? { ...current, title: event.target.value } : current))}
                    />
                    <p className="text-[11px] text-muted-foreground">
                      不超过 128 个字符；商品编号 {fen95Edit.listing.external_listing_id || "—"}
                    </p>
                  </div>
                  <div className="space-y-1.5">
                    <Label htmlFor="fen95-edit-price">售价（元）</Label>
                    <Input
                      id="fen95-edit-price"
                      type="number"
                      min="1"
                      step="1"
                      value={fen95Edit.price}
                      onChange={(event) => setFen95Edit((current) => (current ? { ...current, price: event.target.value } : current))}
                    />
                    <p className="text-[11px] text-muted-foreground">提交时自动调整为 9 结尾价格</p>
                  </div>
                  <div className="space-y-1.5 sm:col-span-2">
                    <Label>主图</Label>
                    <div className="flex flex-wrap items-center gap-2">
                      {fen95Edit.firstImg ? (
                        <div className="size-24 overflow-hidden rounded-lg border bg-white">
                          <Image
                            src={fen95Edit.firstImg}
                            alt="主图"
                            width={96}
                            height={96}
                            unoptimized
                            className="size-full object-cover"
                          />
                        </div>
                      ) : (
                        <div className="flex size-24 items-center justify-center rounded-lg border border-dashed text-xs text-muted-foreground">
                          未设置
                        </div>
                      )}
                      <label
                        className={cn(
                          "flex size-24 cursor-pointer flex-col items-center justify-center gap-1 rounded-lg border border-dashed bg-muted/20 text-xs text-muted-foreground hover:bg-muted/40",
                          fen95EditUploading && "pointer-events-none opacity-50",
                        )}
                      >
                        {fen95EditUploading ? <Loader2 className="size-5 animate-spin" /> : <ImagePlus className="size-5" />}
                        <span>{fen95Edit.firstImg ? "替换主图" : "上传主图"}</span>
                        <input
                          type="file"
                          accept="image/jpeg,image/png,image/webp"
                          className="sr-only"
                          disabled={fen95EditUploading}
                          onChange={(event) => {
                            const file = event.target.files?.[0]
                            event.target.value = ""
                            if (file) void handleFen95EditUpload([file], "first")
                          }}
                        />
                      </label>
                    </div>
                    <p className="text-[11px] text-muted-foreground">须为 https:// 公网可访问图片；可从下方轮播图中点「设为主图」</p>
                  </div>
                  <div className="space-y-1.5 sm:col-span-2">
                    <div className="flex flex-wrap items-baseline justify-between gap-2">
                      <Label>轮播图</Label>
                      <span className="text-[11px] text-muted-foreground">
                        {fen95Edit.generalImgs.length}/{MAX_FEN95_LISTING_IMAGES}
                      </span>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      {fen95Edit.generalImgs.map((url, index) => {
                        const isFirst = url === fen95Edit.firstImg
                        return (
                          <div key={`${url}-${index}`} className="relative size-20 overflow-hidden rounded-lg border bg-white">
                            <Image
                              src={url}
                              alt={`轮播图 ${index + 1}`}
                              width={80}
                              height={80}
                              unoptimized
                              className="size-full object-cover"
                            />
                            {isFirst ? (
                              <span className="absolute left-0 top-0 bg-black/70 px-1.5 py-0.5 text-[10px] leading-none text-white">
                                主图
                              </span>
                            ) : null}
                            <button
                              type="button"
                              aria-label={`移除轮播图 ${index + 1}`}
                              disabled={fen95EditUploading}
                              className="absolute right-0.5 top-0.5 flex size-4 items-center justify-center rounded-full bg-black/60 text-[10px] leading-none text-white disabled:opacity-40"
                              onClick={() => removeFen95EditImage(index)}
                            >
                              ×
                            </button>
                            {!isFirst ? (
                              <button
                                type="button"
                                className="absolute inset-x-0 bottom-0 bg-black/60 py-0.5 text-[10px] leading-none text-white hover:bg-black/75"
                                onClick={() => promoteFen95EditFirstImg(url)}
                              >
                                设为主图
                              </button>
                            ) : null}
                          </div>
                        )
                      })}
                      <label
                        className={cn(
                          "flex size-20 cursor-pointer flex-col items-center justify-center gap-1 rounded-lg border border-dashed bg-muted/20 text-xs text-muted-foreground hover:bg-muted/40",
                          (fen95EditUploading || fen95Edit.generalImgs.length >= MAX_FEN95_LISTING_IMAGES) &&
                            "pointer-events-none opacity-50",
                        )}
                      >
                        {fen95EditUploading ? <Loader2 className="size-5 animate-spin" /> : <ImagePlus className="size-5" />}
                        <span>上传</span>
                        <input
                          type="file"
                          accept="image/jpeg,image/png,image/webp"
                          multiple
                          className="sr-only"
                          disabled={fen95EditUploading || fen95Edit.generalImgs.length >= MAX_FEN95_LISTING_IMAGES}
                          onChange={(event) => {
                            const files = event.target.files ? Array.from(event.target.files) : []
                            event.target.value = ""
                            void handleFen95EditUpload(files, "general")
                          }}
                        />
                      </label>
                    </div>
                    <p className="text-[11px] text-muted-foreground">
                      至少 2 张、最多 {MAX_FEN95_LISTING_IMAGES} 张 https 图片；支持上传 JPG、PNG、WebP（可多选）
                    </p>
                  </div>
                </div>
                <div className="grid gap-3 rounded-lg border bg-muted/20 p-3 sm:grid-cols-2">
                  <div className="flex flex-wrap items-baseline justify-between gap-2 sm:col-span-2">
                    <Label>95分公共属性</Label>
                    <span className="text-xs text-muted-foreground">
                      {fen95EditQualities.length ? "成色可按类目业务线选择" : "成色可直接填写 ID"}
                    </span>
                  </div>
                  <Fen95PublicFieldItems
                    values={fen95Edit.publicValues}
                    onChange={(next) => setFen95Edit((current) => (current ? { ...current, publicValues: next } : current))}
                    qualities={fen95EditQualities}
                    idPrefix="fen95-edit"
                  />
                </div>
                <div className="grid gap-3 rounded-lg border bg-muted/20 p-3 sm:grid-cols-2">
                  <div className="flex flex-wrap items-baseline justify-between gap-2 sm:col-span-2">
                    <Label>95分类目属性（销售属性 / 基础属性）</Label>
                    <span className="text-xs text-muted-foreground">
                      {fen95EditPropertyLoading ? "加载中…" : `${fen95EditPropertyRows.length} 项`}
                    </span>
                  </div>
                  {fen95EditPropertyLoading ? (
                    <p className="text-xs text-muted-foreground sm:col-span-2">属性加载中…</p>
                  ) : fen95EditPropertyError ? (
                    <p className="text-xs text-amber-700 dark:text-amber-300 sm:col-span-2">{fen95EditPropertyError}</p>
                  ) : fen95EditPropertyRows.length === 0 ? (
                    <p className="text-xs text-muted-foreground sm:col-span-2">
                      该类目暂无销售属性/基础属性（可直接提交）
                    </p>
                  ) : (
                    fen95EditPropertyRows.map((row) => (
                      <div key={row.id} className="space-y-1.5">
                        <Label htmlFor={`fen95-edit-prop-${row.id}`}>
                          {row.name}
                          {row.is_required === 1 ? <span className="ml-0.5 text-destructive">*</span> : null}
                          <span className="ml-1 text-[10px] font-normal text-muted-foreground">
                            {row.property_type === 0 ? "销售属性" : "基础属性"}
                          </span>
                        </Label>
                        <Fen95PropertyValueField
                          id={`fen95-edit-prop-${row.id}`}
                          row={row}
                          value={fen95Edit.propertyValues?.[String(row.id)] ?? ""}
                          onChange={(value) =>
                            setFen95Edit((current) =>
                              current
                                ? {
                                    ...current,
                                    propertyValues: {
                                      ...current.propertyValues,
                                      [String(row.id)]: value,
                                    },
                                  }
                                : current,
                            )
                          }
                        />
                      </div>
                    ))
                  )}
                </div>
                <DialogFooter className="flex-row gap-2 border-t pt-4 sm:justify-end">
                  <Button type="button" variant="outline" onClick={closeFen95EditDialog} disabled={fen95EditSaving || fen95EditUploading}>
                    取消
                  </Button>
                  <Button type="submit" disabled={fen95EditSaving || fen95EditUploading}>
                    {fen95EditSaving ? "提交中…" : "提交修改并重新上架"}
                  </Button>
                </DialogFooter>
              </form>
            </>
          ) : null}
        </DialogContent>
      </Dialog>

      <Dialog
        open={Boolean(wechatEdit)}
        onOpenChange={(open) => {
          if (!open) closeWechatEditDialog()
        }}
      >
        <DialogContent className="max-w-2xl gap-0 p-0">
          {wechatEdit ? (
            <>
              <DialogHeader className="border-b p-5 pr-10 pb-4">
                <DialogTitle>修改小程序商品信息</DialogTitle>
                <DialogDescription>
                  商品「{wechatEdit.listing.product_title}」当前为「
                  {listingWechatMpEditLabel(wechatEdit.listing) || "在售"}
                  」，提交后同步更新到微信小程序商城，不改变商品上下架状态。
                </DialogDescription>
              </DialogHeader>
              <form onSubmit={submitWechatEdit} className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto p-5">
                {wechatEditError ? (
                  <div className="rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-xs text-destructive">
                    {wechatEditError}
                  </div>
                ) : null}
                <div className="grid gap-4 sm:grid-cols-2">
                  <div className="space-y-1.5 sm:col-span-2">
                    <Label htmlFor="wechat-edit-title">挂售标题</Label>
                    <Input
                      id="wechat-edit-title"
                      value={wechatEdit.title}
                      maxLength={255}
                      placeholder="小程序挂售标题"
                      onChange={(event) =>
                        setWechatEdit((current) => (current ? { ...current, title: event.target.value } : current))
                      }
                    />
                    <p className="text-[11px] text-muted-foreground">
                      不超过 255 个字符；商品编号 {wechatEdit.listing.external_listing_id || "—"}
                    </p>
                  </div>
                  <div className="space-y-1.5">
                    <Label htmlFor="wechat-edit-price">售价（元）</Label>
                    <Input
                      id="wechat-edit-price"
                      type="number"
                      min="0.01"
                      step="0.01"
                      value={wechatEdit.price}
                      onChange={(event) =>
                        setWechatEdit((current) => (current ? { ...current, price: event.target.value } : current))
                      }
                    />
                    <p className="text-[11px] text-muted-foreground">单位元，支持两位小数；同步时按分提交</p>
                  </div>
                  <div className="space-y-1.5 sm:col-span-2">
                    <Label>主图</Label>
                    <div className="flex flex-wrap items-center gap-2">
                      {wechatEdit.cover ? (
                        <div className="size-24 overflow-hidden rounded-lg border bg-white">
                          <Image
                            src={wechatEdit.cover}
                            alt="主图"
                            width={96}
                            height={96}
                            unoptimized
                            className="size-full object-cover"
                          />
                        </div>
                      ) : (
                        <div className="flex size-24 items-center justify-center rounded-lg border border-dashed text-xs text-muted-foreground">
                          未设置
                        </div>
                      )}
                      <label
                        className={cn(
                          "flex size-24 cursor-pointer flex-col items-center justify-center gap-1 rounded-lg border border-dashed bg-muted/20 text-xs text-muted-foreground hover:bg-muted/40",
                          wechatEditUploading && "pointer-events-none opacity-50",
                        )}
                      >
                        {wechatEditUploading ? <Loader2 className="size-5 animate-spin" /> : <ImagePlus className="size-5" />}
                        <span>{wechatEdit.cover ? "替换主图" : "上传主图"}</span>
                        <input
                          type="file"
                          accept="image/jpeg,image/png,image/webp"
                          className="sr-only"
                          disabled={wechatEditUploading}
                          onChange={(event) => {
                            const file = event.target.files?.[0]
                            event.target.value = ""
                            if (file) void handleWechatEditUpload([file], "cover")
                          }}
                        />
                      </label>
                    </div>
                    <p className="text-[11px] text-muted-foreground">
                      须为 https:// 公网可访问图片；可从下方商品图中点「设为主图」
                    </p>
                  </div>
                  <div className="space-y-1.5 sm:col-span-2">
                    <div className="flex flex-wrap items-baseline justify-between gap-2">
                      <Label>商品图</Label>
                      <span className="text-[11px] text-muted-foreground">
                        {wechatEdit.images.length}/{MAX_WECHAT_MP_LISTING_IMAGES}
                      </span>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      {wechatEdit.images.map((url, index) => {
                        const isCover = url === wechatEdit.cover
                        return (
                          <div key={`${url}-${index}`} className="relative size-20 overflow-hidden rounded-lg border bg-white">
                            <Image
                              src={url}
                              alt={`商品图 ${index + 1}`}
                              width={80}
                              height={80}
                              unoptimized
                              className="size-full object-cover"
                            />
                            {isCover ? (
                              <span className="absolute left-0 top-0 bg-black/70 px-1.5 py-0.5 text-[10px] leading-none text-white">
                                主图
                              </span>
                            ) : null}
                            <button
                              type="button"
                              aria-label={`移除商品图 ${index + 1}`}
                              disabled={wechatEditUploading}
                              className="absolute right-0.5 top-0.5 flex size-4 items-center justify-center rounded-full bg-black/60 text-[10px] leading-none text-white disabled:opacity-40"
                              onClick={() => removeWechatEditImage(index)}
                            >
                              ×
                            </button>
                            {!isCover ? (
                              <button
                                type="button"
                                className="absolute inset-x-0 bottom-0 bg-black/60 py-0.5 text-[10px] leading-none text-white hover:bg-black/75"
                                onClick={() => promoteWechatEditCover(url)}
                              >
                                设为主图
                              </button>
                            ) : null}
                          </div>
                        )
                      })}
                      <label
                        className={cn(
                          "flex size-20 cursor-pointer flex-col items-center justify-center gap-1 rounded-lg border border-dashed bg-muted/20 text-xs text-muted-foreground hover:bg-muted/40",
                          (wechatEditUploading || wechatEdit.images.length >= MAX_WECHAT_MP_LISTING_IMAGES) &&
                            "pointer-events-none opacity-50",
                        )}
                      >
                        {wechatEditUploading ? <Loader2 className="size-5 animate-spin" /> : <ImagePlus className="size-5" />}
                        <span>上传</span>
                        <input
                          type="file"
                          accept="image/jpeg,image/png,image/webp"
                          multiple
                          className="sr-only"
                          disabled={wechatEditUploading || wechatEdit.images.length >= MAX_WECHAT_MP_LISTING_IMAGES}
                          onChange={(event) => {
                            const files = event.target.files ? Array.from(event.target.files) : []
                            event.target.value = ""
                            void handleWechatEditUpload(files, "images")
                          }}
                        />
                      </label>
                    </div>
                    <p className="text-[11px] text-muted-foreground">
                      最多 {MAX_WECHAT_MP_LISTING_IMAGES} 张 https 图片；第一张作为封面；支持上传 JPG、PNG、WebP（可多选）
                    </p>
                  </div>
                </div>
                <div className="space-y-4 rounded-lg border bg-muted/20 p-4">
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <h3 className="text-sm font-semibold">商品属性</h3>
                    <span className="text-[11px] text-muted-foreground">
                      修改后随商品信息一并同步到小程序商城
                    </span>
                  </div>
                  <div className="grid gap-4 sm:grid-cols-2">
                    {wechatEdit.brandName || wechatEdit.categoryName ? (
                      <div className="space-y-1 sm:col-span-2">
                        <Label>品牌 / 类目</Label>
                        <p className="text-sm text-muted-foreground">
                          {[wechatEdit.brandName, wechatEdit.categoryName].filter(Boolean).join(" · ") || "—"}
                        </p>
                      </div>
                    ) : null}
                    <div className="space-y-1.5 sm:col-span-2">
                      <Label htmlFor="wechat-edit-series">商品款式</Label>
                      <SearchableSelect
                        id="wechat-edit-series"
                        value={wechatEdit.seriesId}
                        selectedLabel={wechatEdit.seriesName || undefined}
                        emptyOptionLabel={wechatEdit.brandId ? MP_SERIES_NONE_LABEL : undefined}
                        disabled={!wechatEdit.brandId || wechatEditSeriesLoading}
                        placeholder={wechatEdit.brandId ? "搜索并选择品牌关联的款式" : "商品未关联品牌，无法选择款式"}
                        searchPlaceholder="输入款式名称搜索"
                        emptyText={wechatEditSeriesLoading ? "加载中…" : "该品牌暂无关联款式"}
                        loadOptions={wechatEditSeriesLoader}
                        onValueChange={(value) => {
                          const matched = wechatEditSeriesOptions.find((item) => item.id === value)
                          setWechatEdit((current) =>
                            current
                              ? {
                                  ...current,
                                  seriesId: value,
                                  seriesName: value ? matched?.name ?? current.seriesName : "",
                                }
                              : current,
                          )
                        }}
                      />
                      {!wechatEdit.brandId ? (
                        <p className="text-[11px] leading-snug text-muted-foreground">
                          款式数据来自商品品牌关联的小程序款式库，商品未关联品牌时不可选
                        </p>
                      ) : wechatEditSeriesLoading ? (
                        <p className="flex items-center gap-1.5 text-[11px] leading-snug text-muted-foreground">
                          <Loader2 className="size-3 animate-spin" aria-hidden />
                          正在加载品牌款式…
                        </p>
                      ) : wechatEditSeries?.warning ? (
                        <p className="text-[11px] leading-snug text-amber-600">{wechatEditSeries.warning}</p>
                      ) : wechatEditSeriesOptions.length ? (
                        <p className="text-[11px] leading-snug text-muted-foreground">
                          {wechatEditSeries?.miniprogram_brand?.name
                            ? `来自小程序品牌「${wechatEditSeries.miniprogram_brand.name}」，共 ${wechatEditSeriesOptions.length} 个款式`
                            : `共 ${wechatEditSeriesOptions.length} 个款式`}
                        </p>
                      ) : wechatEditSeries?.miniprogram_brand ? (
                        <p className="text-[11px] leading-snug text-muted-foreground">
                          小程序品牌「{wechatEditSeries.miniprogram_brand.name || wechatEditSeries.miniprogram_brand.id}」暂无款式，可在小程序后台品牌款式库维护
                        </p>
                      ) : null}
                    </div>
                    <div className="space-y-1.5">
                      <Label htmlFor="wechat-edit-condition">成色等级</Label>
                      <FilterSelect
                        id="wechat-edit-condition"
                        label="成色等级"
                        value={wechatEdit.condition}
                        onValueChange={(value) =>
                          setWechatEdit((current) => (current ? { ...current, condition: value } : current))
                        }
                        className="w-full"
                        options={[
                          { value: "", label: "选择成色等级" },
                          ...WECHAT_MP_CONDITION_OPTIONS.map((value) => ({ value, label: value })),
                        ]}
                      />
                      <p className="text-[11px] leading-snug text-muted-foreground">与小程序商城成色等级一致</p>
                    </div>
                    <div className="space-y-1.5">
                      <Label htmlFor="wechat-edit-material">材质</Label>
                      <Input
                        id="wechat-edit-material"
                        value={wechatEdit.material}
                        maxLength={128}
                        placeholder="如：小牛皮"
                        onChange={(event) => updateWechatEditAttr("material", event.target.value)}
                      />
                    </div>
                    <div className="space-y-1.5">
                      <Label htmlFor="wechat-edit-size">尺寸</Label>
                      <Input
                        id="wechat-edit-size"
                        value={wechatEdit.size}
                        maxLength={128}
                        placeholder="如：25cm"
                        onChange={(event) => updateWechatEditAttr("size", event.target.value)}
                      />
                    </div>
                    <div className="space-y-3 rounded-md border bg-background/60 p-3 sm:col-span-2">
                      <div className="space-y-1">
                        <Label>规格参数</Label>
                        <p className="text-[11px] leading-snug text-muted-foreground">选择要填写的规格</p>
                      </div>
                      <div className="flex flex-wrap gap-x-5 gap-y-2">
                        {wechatEditSpecLabels.map((label) => (
                          <label key={label} className="flex cursor-pointer items-center gap-2 text-sm">
                            <input
                              type="checkbox"
                              checked={wechatEdit.specs.some((item) => item.label === label)}
                              onChange={() => toggleWechatEditSpec(label)}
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
                          onClick={() => setWechatEditCustomSpecOpen((current) => !current)}
                        >
                          {wechatEditCustomSpecOpen ? "▾" : "▸"} 添加自定义规格
                        </button>
                        {wechatEditCustomSpecOpen ? (
                          <div className="mt-2 flex flex-wrap items-center gap-2">
                            <Input
                              aria-label="规格名称"
                              value={wechatEditCustomSpecName}
                              maxLength={32}
                              placeholder="规格名称，如：配件清单"
                              className="max-w-[240px]"
                              onChange={(event) => setWechatEditCustomSpecName(event.target.value)}
                              onKeyDown={(event) => {
                                if (event.key === "Enter") {
                                  event.preventDefault()
                                  addWechatEditCustomSpec()
                                }
                              }}
                            />
                            <Button type="button" variant="outline" size="sm" onClick={addWechatEditCustomSpec}>
                              添加
                            </Button>
                          </div>
                        ) : null}
                      </div>
                      {wechatEdit.specs.length ? (
                        <div className="grid gap-3 sm:grid-cols-2">
                          {wechatEdit.specs.map((item) => (
                            <div key={item.label} className="space-y-1.5">
                              <Label htmlFor={`wechat-edit-spec-${item.label}`}>{item.label}</Label>
                              <Input
                                id={`wechat-edit-spec-${item.label}`}
                                value={item.value}
                                maxLength={512}
                                placeholder={`请输入${item.label}`}
                                onChange={(event) => updateWechatEditSpecValue(item.label, event.target.value)}
                              />
                            </div>
                          ))}
                        </div>
                      ) : null}
                    </div>
                    <div className="space-y-1.5 sm:col-span-2">
                      <Label htmlFor="wechat-edit-accessories">配件清单</Label>
                      <textarea
                        id="wechat-edit-accessories"
                        value={wechatEdit.accessories}
                        maxLength={1000}
                        placeholder="多个配件用逗号或换行分隔，如：防尘袋、肩带、原装盒"
                        className={ENTRY_TEXTAREA_CLASS}
                        onChange={(event) =>
                          setWechatEdit((current) =>
                            current ? { ...current, accessories: event.target.value } : current,
                          )
                        }
                      />
                    </div>
                    <div className="space-y-1.5 sm:col-span-2">
                      <Label htmlFor="wechat-edit-defects">瑕疵说明</Label>
                      <textarea
                        id="wechat-edit-defects"
                        value={wechatEdit.defects}
                        maxLength={1000}
                        placeholder="写明位置与程度，例如：内袋边缘轻微磨损"
                        className={ENTRY_TEXTAREA_CLASS}
                        onChange={(event) =>
                          setWechatEdit((current) => (current ? { ...current, defects: event.target.value } : current))
                        }
                      />
                    </div>
                    <div className="space-y-1.5 sm:col-span-2">
                      <Label htmlFor="wechat-edit-care-note">保养说明</Label>
                      <textarea
                        id="wechat-edit-care-note"
                        value={wechatEdit.careNote}
                        maxLength={1000}
                        placeholder="如：避免暴晒、定期护理"
                        className={ENTRY_TEXTAREA_CLASS}
                        onChange={(event) =>
                          setWechatEdit((current) => (current ? { ...current, careNote: event.target.value } : current))
                        }
                      />
                    </div>
                  </div>
                </div>
                <DialogFooter className="flex-row gap-2 border-t pt-4 sm:justify-end">
                  <Button
                    type="button"
                    variant="outline"
                    onClick={closeWechatEditDialog}
                    disabled={wechatEditSaving || wechatEditUploading}
                  >
                    取消
                  </Button>
                  <Button type="submit" disabled={wechatEditSaving || wechatEditUploading}>
                    {wechatEditSaving ? "提交中…" : "提交修改"}
                  </Button>
                </DialogFooter>
              </form>
            </>
          ) : null}
        </DialogContent>
      </Dialog>
    </div>
  )
}
