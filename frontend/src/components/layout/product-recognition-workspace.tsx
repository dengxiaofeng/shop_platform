"use client"

import Link from "next/link"
import Image from "next/image"
import { useRouter } from "next/navigation"
import { useCallback, useEffect, useMemo, useState } from "react"
import {
  AlertTriangle,
  ArrowRight,
  Check,
  ImagePlus,
  Loader2,
  RefreshCw,
  Upload,
  X,
} from "lucide-react"
import { toast } from "sonner"

import { usePermissions } from "@/components/layout/permissions-context"
import { BAG_CATEGORY_ROOT_CODE, CategorySearchSelect } from "@/components/layout/category-search-select"
import {
  ENTRY_TEXTAREA_CLASS,
  EntryChecklist,
  confidenceText,
} from "@/components/layout/product-entry-ui"
import { Button } from "@/components/ui/button"
import { FilterSelect } from "@/components/ui/filter-select"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { api, apiForm } from "@/lib/api"
import { cn } from "@/lib/utils"
import { readSession } from "@/lib/session"

type RecognitionImage = { id: number; sort_order: number; mime_type: string; size_bytes: number }
type RecognitionField = {
  code: string
  suggested_value: string | null
  confirmed_value: string | null
  confidence: number | null
  source: string
  review_required: boolean
  evidence_image_id: number | null
}
type SimilarProduct = { id: number; title: string; product_no: string; score: number | null }
type RecognitionResult = {
  id: number
  task_id: number
  attempt_no: number
  status: string
  provider: string | null
  model_version: string | null
  image_quality: string | null
  latency_ms: number | null
  review_required: boolean
  provider_mode: string
  error: string | null
  images: RecognitionImage[]
  fields: RecognitionField[]
  defects: unknown[]
  similar_products: SimilarProduct[]
}
type ConfirmProductResult = {
  product_id: number
  product_no: string
  title: string
  review_status: string
}

type LocalImage = { id: string; file: File; preview: string }

const fieldLabels: Record<string, string> = {
  title: "商品标题",
  brand: "品牌",
  category: "类目",
  series: "系列",
  model_name: "型号",
  article_no: "货号",
  color: "主颜色",
  secondary_color: "辅助颜色",
  material: "材质",
  pattern: "图案",
  style: "款式",
  structure: "结构",
  size_mark: "尺寸标识",
  specification: "规格",
  condition_grade: "成色",
  defects: "可见瑕疵",
  logo_visible: "Logo",
  brand_features: "品牌特征",
  description: "商品介绍",
}

const conditionChoices = [
  { value: "S", label: "S · 全新或未使用" },
  { value: "A", label: "A · 近全新" },
  { value: "B", label: "B · 轻微使用痕迹" },
  { value: "C", label: "C · 明显使用痕迹" },
  { value: "D", label: "D · 严重磨损或损坏" },
]

const sourceLabels: Record<string, string> = {
  vision: "视觉观察",
  inference: "推测",
  ocr: "标识文字",
  vector: "向量",
  rule: "规则",
  manual: "人工",
}

function asFieldText(value: unknown) {
  if (value == null || value === "") return ""
  return String(value)
}

function useRecognitionImageUrl(imageId: number | null) {
  const [url, setUrl] = useState("")
  useEffect(() => {
    if (!imageId) {
      setUrl("")
      return
    }
    const controller = new AbortController()
    let objectUrl = ""
    const token = readSession()?.access_token
    fetch(`/api/v1/ai/recognition-images/${imageId}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
      signal: controller.signal,
    })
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
  }, [imageId])
  return url
}

function RecognitionThumb({ imageId, active, onClick }: { imageId: number; active: boolean; onClick: () => void }) {
  const url = useRecognitionImageUrl(imageId)
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      className={cn(
        "aspect-square overflow-hidden rounded-lg border bg-white transition-colors",
        active ? "border-foreground/70 ring-1 ring-foreground/20" : "hover:border-foreground/40",
      )}
    >
      {url ? (
        <Image src={url} alt="" width={120} height={120} unoptimized className="size-full object-contain" />
      ) : (
        <span className="flex size-full items-center justify-center text-xs text-muted-foreground">加载中</span>
      )}
    </button>
  )
}

export function ProductRecognitionWorkspace() {
  const router = useRouter()
  const permissions = usePermissions()
  const canRecognize = permissions.includes("menu.ai.recognition")
  const canCreate = permissions.includes("product.create")
  const [phase, setPhase] = useState<"upload" | "review">("upload")
  const [localImages, setLocalImages] = useState<LocalImage[]>([])
  const [recognizing, setRecognizing] = useState(false)
  const [result, setResult] = useState<RecognitionResult | null>(null)
  const [formValues, setFormValues] = useState<Record<string, string>>({})
  const [categoryId, setCategoryId] = useState("")
  const [activeImageId, setActiveImageId] = useState<number | null>(null)
  const [focusedField, setFocusedField] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    return () => {
      for (const image of localImages) URL.revokeObjectURL(image.preview)
    }
  }, [localImages])

  const applyResult = useCallback((payload: RecognitionResult) => {
    setResult(payload)
    const next: Record<string, string> = {}
    for (const field of payload.fields) {
      const value = field.confirmed_value ?? field.suggested_value
      if (value != null && value !== "") next[field.code] = asFieldText(value)
    }
    setFormValues(next)
    setActiveImageId(payload.images[0]?.id ?? null)
    setPhase("review")
  }, [])

  function addLocalFiles(files: FileList | File[]) {
    const list = Array.from(files).slice(0, 20 - localImages.length)
    if (!list.length) return
    setLocalImages((current) => [
      ...current,
      ...list.map((file) => ({
        id: `${file.name}-${file.lastModified}-${Math.random().toString(36).slice(2, 8)}`,
        file,
        preview: URL.createObjectURL(file),
      })),
    ])
  }

  function removeLocalImage(id: string) {
    setLocalImages((current) => {
      const target = current.find((item) => item.id === id)
      if (target) URL.revokeObjectURL(target.preview)
      return current.filter((item) => item.id !== id)
    })
  }

  async function startRecognition() {
    if (!canRecognize) {
      toast.error("没有图片识别权限")
      return
    }
    if (!localImages.length) {
      toast.error("请先上传本组商品图片")
      return
    }
    const formData = new FormData()
    for (const image of localImages) formData.append("images", image.file)
    setRecognizing(true)
    try {
      const response = await apiForm<RecognitionResult>("/ai/product-recognition", formData)
      if (response.code !== 0 || !response.data) {
        toast.error(response.message || "识别失败")
        return
      }
      applyResult(response.data)
      if (response.data.error) toast.error(response.data.error)
      else if (response.data.provider_mode === "mock") toast.message("模型未启用，当前为演示识别")
      else toast.success("识别完成，请人工确认字段")
    } catch {
      toast.error("识别失败，请检查网络连接")
    } finally {
      setRecognizing(false)
    }
  }

  async function retryRecognition() {
    if (!result) return
    setRecognizing(true)
    try {
      const response = await api<RecognitionResult>(`/ai/results/${result.id}/retry`, { method: "POST" })
      if (response.code !== 0 || !response.data) {
        toast.error(response.message || "重新识别失败")
        return
      }
      applyResult(response.data)
      toast.success("已生成新的识别建议")
    } catch {
      toast.error("重新识别失败")
    } finally {
      setRecognizing(false)
    }
  }

  function acceptField(code: string, value: unknown) {
    setFormValues((current) => ({ ...current, [code]: asFieldText(value) }))
  }

  function acceptAllSuggestions() {
    if (!result) return
    const next = { ...formValues }
    let count = 0
    for (const field of result.fields) {
      if (field.suggested_value != null && field.suggested_value !== "") {
        next[field.code] = asFieldText(field.suggested_value)
        count += 1
      }
    }
    setFormValues(next)
    if (count > 0) toast.success(`已采纳 ${count} 项字段建议`)
  }

  async function confirmDraft(submitReview: boolean) {
    if (!result || !canCreate) {
      toast.error("无法生成商品草稿")
      return
    }
    if (!formValues.title?.trim()) {
      toast.error("请确认商品名称")
      return
    }
    if (submitReview && !categoryId) {
      toast.error("提交审核前请选择类目")
      return
    }
    const fields = {
      ...formValues,
      category_id: categoryId ? Number(categoryId) : undefined,
    }
    setSaving(true)
    try {
      await api(`/ai/results/${result.id}`, {
        method: "PUT",
        body: JSON.stringify({ fields }),
      })
      const response = await api<ConfirmProductResult>(`/ai/results/${result.id}/confirm`, {
        method: "POST",
        body: JSON.stringify({ fields, submit_review: submitReview }),
      })
      if (response.code !== 0 || !response.data) {
        toast.error(response.message || "生成草稿失败")
        return
      }
      toast.success(submitReview ? "已生成商品并提交审核" : "商品草稿已生成")
      router.push(`/products/${response.data.product_id}`)
    } catch {
      toast.error("生成草稿失败")
    } finally {
      setSaving(false)
    }
  }

  const confirmChecklist = useMemo(() => {
    if (!result) return []
    return [
      { id: "title", label: "商品名称", done: Boolean(formValues.title?.trim()) },
      { id: "category", label: "商品类目", done: Boolean(categoryId) },
      {
        id: "fields",
        label: "关键字段",
        done: result.fields.filter((field) => field.review_required).every((field) => Boolean(formValues[field.code]?.trim())),
      },
      { id: "images", label: "原图已上传", done: result.images.length > 0 },
    ]
  }, [categoryId, formValues, result])

  const confirmedCount = confirmChecklist.filter((item) => item.done).length

  if (phase === "upload") {
    return (
      <section className="overflow-hidden rounded-xl border bg-card shadow-xs">
          <div className="border-b px-5 py-4">
            <h2 className="text-sm font-semibold">上传本组商品图片</h2>
            <p className="mt-1 text-sm text-muted-foreground">
              每组代表一件商品，1–20 张、单张不超过 10 MB。识别结果仅供建议，须人工确认后再保存。
            </p>
          </div>
          <label
            htmlFor="recognition-upload"
            className="m-5 flex min-h-52 cursor-pointer flex-col items-center justify-center rounded-lg border border-dashed bg-muted/15 px-6 text-center transition-colors hover:bg-muted/25"
            onDragOver={(event) => event.preventDefault()}
            onDrop={(event) => {
              event.preventDefault()
              addLocalFiles(event.dataTransfer.files)
            }}
          >
            <Upload className="size-7 text-muted-foreground" />
            <span className="mt-3 text-sm font-medium">拖拽图片到此处，或点击选择</span>
            <span className="mt-1 text-xs text-muted-foreground">JPG / PNG / WebP</span>
            <input
              id="recognition-upload"
              type="file"
              accept="image/jpeg,image/png,image/webp"
              multiple
              className="sr-only"
              onChange={(event) => addLocalFiles(event.target.files ?? [])}
            />
          </label>
          {localImages.length > 0 ? (
            <div className="grid grid-cols-3 gap-3 border-t px-5 py-4 sm:grid-cols-5 lg:grid-cols-8">
              {localImages.map((image, index) => (
                <div className="group relative overflow-hidden rounded-lg border bg-white" key={image.id}>
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img src={image.preview} alt={image.file.name} className="aspect-square w-full object-contain" />
                  <button
                    type="button"
                    aria-label={`移除第 ${index + 1} 张图片`}
                    onClick={() => removeLocalImage(image.id)}
                    className="absolute right-1.5 top-1.5 rounded-full bg-black/70 p-1 text-white opacity-0 transition-opacity group-hover:opacity-100"
                  >
                    <X className="size-3.5" />
                  </button>
                  <p className="truncate px-2 py-1 text-[11px] text-muted-foreground">{index === 0 ? "主图候选" : image.file.name}</p>
                </div>
              ))}
            </div>
          ) : null}
          <div className="flex flex-wrap items-center justify-between gap-3 border-t px-5 py-4 text-sm">
            <span className="text-muted-foreground">已选择 {localImages.length} / 20 张</span>
            <div className="flex flex-wrap gap-2">
              <Button type="button" variant="outline" render={<Link href="/products/new" />}>
                转为手工录入
              </Button>
              <Button
                type="button"
                disabled={!localImages.length || recognizing || !canRecognize}
                onClick={() => void startRecognition()}
                className="gap-2"
              >
                {recognizing ? <Loader2 className="size-4 animate-spin" /> : <ImagePlus className="size-4" />}
                {recognizing ? "识别中" : "开始识别"}
              </Button>
            </div>
          </div>
      </section>
    )
  }

  if (!result) return null

  const evidenceId = focusedField
    ? result.fields.find((field) => field.code === focusedField)?.evidence_image_id
    : null

  const previewImageId = evidenceId ?? activeImageId

  return (
    <div className="space-y-4">
      <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted-foreground">
        <AlertTriangle className="size-4 shrink-0" aria-hidden />
        <span>
          演示识别 · {result.provider_mode} / {result.model_version ?? "recognition-v0"} · 第 {result.attempt_no} 次 · 图片质量{" "}
          {result.image_quality ?? "未知"}
        </span>
      </p>

      <div className="grid gap-4 xl:grid-cols-[220px_minmax(0,1fr)_minmax(260px,300px)]">
        <section className="rounded-xl border bg-card p-4 shadow-xs xl:sticky xl:top-4 xl:self-start">
          <h3 className="text-sm font-semibold">原图</h3>
          <p className="mt-1 text-xs text-muted-foreground">{result.images.length} 张</p>
          <div className="mt-3 grid grid-cols-2 gap-2">
            {result.images.map((image) => (
              <RecognitionThumb
                key={image.id}
                imageId={image.id}
                active={previewImageId === image.id}
                onClick={() => {
                  setActiveImageId(image.id)
                  setFocusedField(null)
                }}
              />
            ))}
          </div>
        </section>

        <section className="overflow-hidden rounded-xl border bg-card shadow-xs">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b px-5 py-4">
            <div>
              <h3 className="text-sm font-semibold">字段建议</h3>
              <p className="mt-1 text-xs text-muted-foreground">点击「采纳」写入右侧表单；悬停可高亮对应原图。</p>
            </div>
            <Button type="button" size="sm" variant="outline" onClick={acceptAllSuggestions}>
              全部采纳
            </Button>
          </div>
          <div className="divide-y">
            {result.fields.map((field) => {
              const adopted = Boolean(formValues[field.code]?.trim())
              return (
                <div
                  className={cn("px-5 py-3", focusedField === field.code && "bg-muted/25")}
                  key={field.code}
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="min-w-0">
                      <p className="text-sm font-medium">{fieldLabels[field.code] ?? field.code}</p>
                      <p className="mt-1 text-xs text-muted-foreground">
                        {sourceLabels[field.source] ?? field.source} · {confidenceText(field.confidence)}
                      </p>
                    </div>
                    <div className="flex items-center gap-2">
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        disabled={field.suggested_value == null || field.suggested_value === ""}
                        onClick={() => acceptField(field.code, field.suggested_value)}
                      >
                        采纳
                      </Button>
                      {adopted ? <Check className="size-4 text-emerald-600" aria-label="已写入表单" /> : null}
                    </div>
                  </div>
                  <p
                    className="mt-2 text-sm leading-6 text-foreground/90"
                    onMouseEnter={() => {
                      setFocusedField(field.code)
                      if (field.evidence_image_id) setActiveImageId(field.evidence_image_id)
                    }}
                  >
                    {field.suggested_value == null || field.suggested_value === "" ? (
                      <span className="text-muted-foreground">建议留空</span>
                    ) : (
                      asFieldText(field.suggested_value)
                    )}
                  </p>
                </div>
              )
            })}
          </div>
          {result.similar_products.length > 0 ? (
            <div className="border-t px-5 py-4">
              <h4 className="text-xs font-medium text-muted-foreground">相似商品</h4>
              <ul className="mt-3 space-y-2">
                {result.similar_products.map((item) => (
                  <li key={item.id}>
                    <Link href={`/products/${item.id}`} className="flex items-center justify-between gap-2 text-sm hover:text-primary">
                      <span className="truncate">{item.title}</span>
                      <ArrowRight className="size-3.5 shrink-0" />
                    </Link>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
          {result.defects.length > 0 ? (
            <div className="border-t px-5 py-4">
              <h4 className="text-xs font-medium text-muted-foreground">瑕疵检查</h4>
              <ul className="mt-3 space-y-1.5 text-sm">
                {result.defects.map((item) => {
                  const row = item as { item?: string; status?: string; detail?: string | null }
                  return (
                    <li key={row.item || String(item)} className="flex justify-between gap-3">
                      <span>{row.item || "检查项"}</span>
                      <span className="text-muted-foreground">{row.detail ? `${row.status} · ${row.detail}` : row.status || "未检查"}</span>
                    </li>
                  )
                })}
              </ul>
            </div>
          ) : null}
        </section>

        <aside className="xl:sticky xl:top-4 xl:self-start">
          <section className="rounded-xl border bg-card p-5 shadow-xs">
          <EntryChecklist
            title="确认进度"
            completed={confirmedCount}
            total={confirmChecklist.length}
            items={confirmChecklist}
            hint="生成草稿后可在商品详情继续完善，不可直接发布。"
          />
          <div className="my-5 border-t" aria-hidden />
          <h3 className="text-sm font-semibold">确认表单</h3>
          <div className="mt-4 space-y-3">
            <div>
              <Label htmlFor="confirm-title">商品名称 *</Label>
              <Input id="confirm-title" className="mt-1.5" value={formValues.title ?? ""} onChange={(event) => setFormValues((current) => ({ ...current, title: event.target.value }))} />
            </div>
            <div>
              <Label htmlFor="confirm-category">商品类目</Label>
              <div className="mt-1.5">
                <CategorySearchSelect id="confirm-category" value={categoryId} required rootCode={BAG_CATEGORY_ROOT_CODE} onValueChange={setCategoryId} />
              </div>
            </div>
            <p className="pt-1 text-xs text-muted-foreground">基础与外观</p>
            {["brand", "series", "model_name", "article_no", "color", "secondary_color", "material", "pattern", "style", "structure", "size_mark"].map((code) => (
              <div key={code}>
                <Label htmlFor={`confirm-${code}`}>{fieldLabels[code]}</Label>
                <Input
                  id={`confirm-${code}`}
                  className="mt-1.5"
                  value={formValues[code] ?? ""}
                  onChange={(event) => setFormValues((current) => ({ ...current, [code]: event.target.value }))}
                />
              </div>
            ))}
            <div>
              <Label htmlFor="confirm-condition">成色</Label>
              <FilterSelect
                id="confirm-condition"
                label="成色"
                value={formValues.condition_grade ?? ""}
                onValueChange={(value) => setFormValues((current) => ({ ...current, condition_grade: value }))}
                className="mt-1.5 w-full"
                options={[
                  { value: "", label: "无法判断" },
                  ...conditionChoices.map((grade) => ({ value: grade.value, label: grade.label })),
                ]}
              />
            </div>
            <div>
              <Label htmlFor="confirm-defects">瑕疵</Label>
              <textarea
                id="confirm-defects"
                value={formValues.defects ?? ""}
                onChange={(event) => setFormValues((current) => ({ ...current, defects: event.target.value }))}
                className={`mt-1.5 ${ENTRY_TEXTAREA_CLASS}`}
              />
            </div>
            <div>
              <Label htmlFor="confirm-description">描述</Label>
              <textarea
                id="confirm-description"
                value={formValues.description ?? ""}
                onChange={(event) => setFormValues((current) => ({ ...current, description: event.target.value }))}
                className={`mt-1.5 ${ENTRY_TEXTAREA_CLASS}`}
              />
            </div>
          </div>
          <div className="mt-5 grid gap-2 border-t pt-4">
            <Button type="button" variant="outline" disabled={recognizing} onClick={() => void retryRecognition()} className="gap-2">
              <RefreshCw className="size-4" />
              重新识别
            </Button>
            <Button type="button" disabled={saving || !canCreate} onClick={() => void confirmDraft(false)} className="gap-2">
              {saving ? <Loader2 className="size-4 animate-spin" /> : null}
              确认生成草稿
            </Button>
            <Button type="button" variant="secondary" disabled={saving || !canCreate} onClick={() => void confirmDraft(true)}>
              生成并提交审核
            </Button>
            <Button type="button" variant="ghost" onClick={() => setPhase("upload")}>
              返回重新上传
            </Button>
          </div>
          </section>
        </aside>
      </div>
    </div>
  )
}