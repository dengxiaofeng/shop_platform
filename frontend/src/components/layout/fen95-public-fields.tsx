"use client"

import { useState } from "react"
import Image from "next/image"
import { ImagePlus, Loader2 } from "lucide-react"

import { FilterSelect } from "@/components/ui/filter-select"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { ENTRY_TEXTAREA_CLASS } from "@/components/layout/product-entry-ui"
import { apiForm } from "@/lib/api"
import { cn } from "@/lib/utils"

/** 95分成色候选（按类目业务线，来自 fen95-base-data） */
export type Fen95QualityOption = { id: number; name: string }

/** 95分公共属性表单值（全部用字符串承载，提交时再规范化） */
export type Fen95PublicValues = {
  quality: string
  size: string
  parts: string
  code: string
  remark: string
  flaw_desc: string
  flaw_imgs: string
  fit_id: string
  support_bargain: string
}

/** 商品接口返回的 95分公共属性（attributes.fen95_publish 的公共字段） */
export type Fen95PublicApi = {
  quality?: number | string
  size?: string
  parts?: string
  code?: string
  remark?: string
  flaw_desc?: string
  flaw_imgs?: string[]
  fit_id?: number | string
  support_bargain?: number | string
}

export const FEN95_PUBLIC_TEXT_FIELDS = [
  { key: "size", label: "尺码 size", placeholder: "如 均码 / 35 / 38.5", maxLength: 128, multiline: false },
  { key: "parts", label: "配件 parts", placeholder: "如 防尘袋、肩带", maxLength: 32, multiline: false },
  { key: "code", label: "货号 code", placeholder: "自动生成 N 开头货号，可修改", maxLength: 64, multiline: false },
  { key: "remark", label: "卖家说明 remark", placeholder: "给买家的补充说明，可多行输入", maxLength: 64, multiline: true },
  { key: "flaw_desc", label: "瑕疵信息 flaw_desc", placeholder: "如 内衬轻微磨损，可多行描述", maxLength: 64, multiline: true },
] as const

const MAX_FLAW_IMAGES = 15

/** 生成 95分货号（N 开头：N + 日期 + 6 位随机数字）；code 为空时自动预填 */
export function generateFen95Code(): string {
  const now = new Date()
  const stamp = `${now.getFullYear()}${String(now.getMonth() + 1).padStart(2, "0")}${String(now.getDate()).padStart(2, "0")}`
  const random = String(Math.floor(Math.random() * 1_000_000)).padStart(6, "0")
  return `N${stamp}${random}`
}

/** 按行/逗号拆分瑕疵图地址（表单值与提交 payload 共用） */
const splitFlawImages = (raw: string) =>
  raw
    .split(/[\n,，]+/)
    .map((item) => item.trim())
    .filter(Boolean)

const FIT_OPTIONS = [
  { value: "1", label: "通用" },
  { value: "2", label: "男" },
  { value: "3", label: "女" },
  { value: "4", label: "儿童" },
  { value: "5", label: "婴童" },
  { value: "6", label: "中童" },
  { value: "7", label: "大童" },
]
const BARGAIN_OPTIONS = [
  { value: "1", label: "开启" },
  { value: "0", label: "不开启" },
]
const FIT_LABELS: Record<string, string> = Object.fromEntries(FIT_OPTIONS.map((item) => [item.value, item.label]))

/** 已保存的 95分公共属性 → 展示项（默认只列有值的字段；includeEmpty 时全部列出，空值由调用方显示占位） */
export function fen95PublicDisplayEntries(
  raw: Fen95PublicApi | undefined | null,
  qualities: Fen95QualityOption[] = [],
  includeEmpty = false,
): { label: string; value: string }[] {
  const quality = raw?.quality != null && raw.quality !== "" ? String(raw.quality) : ""
  const qualityLabel = quality
    ? qualities.find((item) => String(item.id) === quality)?.name ?? `ID ${quality}`
    : ""
  const fit = raw?.fit_id != null && raw.fit_id !== "" ? String(raw.fit_id) : ""
  const bargain = raw?.support_bargain != null && raw.support_bargain !== "" ? String(raw.support_bargain) : ""
  const entries = [
    { label: "95分成色", value: qualityLabel },
    { label: "尺码", value: raw?.size ?? "" },
    { label: "配件", value: raw?.parts ?? "" },
    { label: "货号", value: raw?.code ?? "" },
    { label: "卖家说明", value: raw?.remark ?? "" },
    { label: "瑕疵信息", value: raw?.flaw_desc ?? "" },
    { label: "瑕疵图", value: Array.isArray(raw?.flaw_imgs) ? raw.flaw_imgs.filter(Boolean).join("，") : "" },
    { label: "适合人群", value: fit ? FIT_LABELS[fit] ?? `ID ${fit}` : "" },
    { label: "开启还价", value: bargain ? (bargain === "1" ? "开启" : "不开启") : "" },
  ]
  return includeEmpty ? entries : entries.filter((item) => item.value)
}

export function emptyFen95PublicValues(): Fen95PublicValues {
  return {
    quality: "",
    size: "",
    parts: "",
    code: generateFen95Code(),
    remark: "",
    flaw_desc: "",
    flaw_imgs: "",
    fit_id: "",
    support_bargain: "",
  }
}

/** 接口里的 95分公共属性 → 表单字符串值（瑕疵图数组按行拼接） */
export function fen95PublicFromApi(raw: Fen95PublicApi | undefined | null): Fen95PublicValues {
  const pick = (value: unknown) => (value == null ? "" : String(value))
  return {
    quality: pick(raw?.quality),
    size: pick(raw?.size),
    parts: pick(raw?.parts),
    code: pick(raw?.code) || generateFen95Code(),
    remark: pick(raw?.remark),
    flaw_desc: pick(raw?.flaw_desc),
    flaw_imgs: Array.isArray(raw?.flaw_imgs) ? raw.flaw_imgs.filter(Boolean).join("\n") : "",
    fit_id: pick(raw?.fit_id),
    support_bargain: pick(raw?.support_bargain),
  }
}

/** 表单值 → 提交给后端的 fen95_public（去空字段；数字字段转数字；瑕疵图按行/逗号拆分） */
export function fen95PublicPayload(
  values: Fen95PublicValues | undefined | null,
): Record<string, string | number | string[]> {
  const payload: Record<string, string | number | string[]> = {}
  if (!values) return payload
  for (const field of FEN95_PUBLIC_TEXT_FIELDS) {
    const text = values[field.key].trim()
    if (text) payload[field.key] = text
  }
  for (const key of ["quality", "fit_id", "support_bargain"] as const) {
    const text = values[key].trim()
    if (/^\d+$/.test(text)) payload[key] = Number(text)
  }
  const imgs = splitFlawImages(values.flaw_imgs).filter((item) => item.startsWith("https://"))
  if (imgs.length) payload.flaw_imgs = Array.from(new Set(imgs)).slice(0, MAX_FLAW_IMAGES)
  return payload
}

/** 95分公共属性字段片段：供调用方与类目属性（销售属性/基础属性）合并到同一个网格中渲染 */
export function Fen95PublicFieldItems({
  values,
  onChange,
  qualities = [],
  idPrefix,
}: {
  values: Fen95PublicValues
  onChange: (next: Fen95PublicValues) => void
  qualities?: Fen95QualityOption[]
  idPrefix: string
}) {
  const set = (key: keyof Fen95PublicValues, value: string) => onChange({ ...values, [key]: value })

  const [flawUploading, setFlawUploading] = useState(false)
  const [flawUploadError, setFlawUploadError] = useState("")
  const flawImages = splitFlawImages(values.flaw_imgs)
  const flawFull = flawImages.length >= MAX_FLAW_IMAGES

  // 复用草稿图上传接口：返回对象存储 https 公网直链，直接写入 flaw_imgs
  async function uploadFlawImage(file: File) {
    const formData = new FormData()
    formData.append("image", file)
    const response = await apiForm<{ key: string; url: string }>("/media/images", formData)
    if (response.code !== 0 || !response.data?.url) {
      throw new Error(response.message || "图片上传失败")
    }
    return response.data.url
  }

  async function handleFlawUpload(selected: File[]) {
    if (!selected.length) return
    const remain = MAX_FLAW_IMAGES - flawImages.length
    if (remain <= 0) {
      setFlawUploadError(`最多上传 ${MAX_FLAW_IMAGES} 张瑕疵图`)
      return
    }
    const batch = selected.slice(0, remain)
    setFlawUploading(true)
    setFlawUploadError("")
    const uploaded: string[] = []
    let failed = ""
    for (const file of batch) {
      try {
        uploaded.push(await uploadFlawImage(file))
      } catch (exc) {
        failed = exc instanceof Error ? exc.message : "图片上传失败"
        break
      }
    }
    if (uploaded.length) {
      const merged = Array.from(new Set([...flawImages, ...uploaded])).slice(0, MAX_FLAW_IMAGES)
      set("flaw_imgs", merged.join("\n"))
    }
    setFlawUploading(false)
    if (failed) {
      setFlawUploadError(failed)
    } else if (selected.length > batch.length) {
      setFlawUploadError(`最多 ${MAX_FLAW_IMAGES} 张瑕疵图，已忽略多余的图片`)
    }
  }

  function removeFlawImage(index: number) {
    set(
      "flaw_imgs",
      flawImages
        .filter((_, cursor) => cursor !== index)
        .join("\n"),
    )
    setFlawUploadError("")
  }

  return (
    <>
      <div className="space-y-1.5">
        <Label htmlFor={`${idPrefix}-public-quality`}>成色 quality</Label>
        {qualities.length ? (
          <FilterSelect
            id={`${idPrefix}-public-quality`}
            label="成色"
            value={values.quality}
            onValueChange={(value) => set("quality", value)}
            className="w-full"
            options={[
              { value: "", label: "按商品成色自动映射" },
              ...qualities.map((item) => ({ value: String(item.id), label: `${item.name}（ID ${item.id}）` })),
            ]}
          />
        ) : (
          <Input
            id={`${idPrefix}-public-quality`}
            value={values.quality}
            inputMode="numeric"
            placeholder="95分成色 ID（留空按商品成色自动映射）"
            onChange={(event) => set("quality", event.target.value.replace(/\D/g, ""))}
          />
        )}
      </div>
      <div className="space-y-1.5">
        <Label htmlFor={`${idPrefix}-public-fit`}>适合人群 fit_id</Label>
        <FilterSelect
          id={`${idPrefix}-public-fit`}
          label="适合人群"
          value={values.fit_id}
          onValueChange={(value) => set("fit_id", value)}
          className="w-full"
          options={[{ value: "", label: "未设置（默认通用）" }, ...FIT_OPTIONS]}
        />
      </div>
      <div className="space-y-1.5">
        <Label htmlFor={`${idPrefix}-public-bargain`}>是否开启还价 support_bargain</Label>
        <FilterSelect
          id={`${idPrefix}-public-bargain`}
          label="是否开启还价"
          value={values.support_bargain}
          onValueChange={(value) => set("support_bargain", value)}
          className="w-full"
          options={[{ value: "", label: "未设置（默认开启）" }, ...BARGAIN_OPTIONS]}
        />
      </div>
      {FEN95_PUBLIC_TEXT_FIELDS.map((field) => (
        <div key={field.key} className={cn("space-y-1.5", field.multiline && "sm:col-span-2")}>
          <Label htmlFor={`${idPrefix}-public-${field.key}`}>{field.label}</Label>
          {field.multiline ? (
            <textarea
              id={`${idPrefix}-public-${field.key}`}
              value={values[field.key]}
              maxLength={field.maxLength}
              rows={3}
              placeholder={field.placeholder}
              className={ENTRY_TEXTAREA_CLASS}
              onChange={(event) => set(field.key, event.target.value)}
            />
          ) : (
            <Input
              id={`${idPrefix}-public-${field.key}`}
              value={values[field.key]}
              maxLength={field.maxLength}
              placeholder={field.placeholder}
              onChange={(event) => set(field.key, event.target.value)}
            />
          )}
          <p className="text-[11px] leading-snug text-muted-foreground">
            长度不超过 {field.maxLength} 个字符
            {field.key === "code" ? "；为空时自动生成 N 开头货号，可手动修改" : ""}
            {field.key === "remark" ? "；95分「卖家说明」由尺码、配件、瑕疵信息、卖家说明换行拼接展示" : ""}
          </p>
        </div>
      ))}
      <div className="space-y-1.5 sm:col-span-2">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <Label>瑕疵图 flaw_imgs</Label>
          <span className="text-[11px] text-muted-foreground">
            {flawImages.length}/{MAX_FLAW_IMAGES}
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {flawImages.map((url, index) => (
            <div key={`${url}-${index}`} className="relative size-20 overflow-hidden rounded-lg border bg-white">
              <Image src={url} alt={`瑕疵图 ${index + 1}`} width={80} height={80} unoptimized className="size-full object-cover" />
              <button
                type="button"
                aria-label={`移除瑕疵图 ${index + 1}`}
                disabled={flawUploading}
                className="absolute right-0.5 top-0.5 flex size-4 items-center justify-center rounded-full bg-black/60 text-[10px] leading-none text-white disabled:opacity-40"
                onClick={() => removeFlawImage(index)}
              >
                ×
              </button>
            </div>
          ))}
          <label
            className={cn(
              "flex size-20 cursor-pointer items-center justify-center rounded-lg border border-dashed bg-muted/20 hover:bg-muted/40",
              (flawUploading || flawFull) && "pointer-events-none opacity-50",
            )}
          >
            {flawUploading ? (
              <Loader2 className="size-5 animate-spin text-muted-foreground" />
            ) : (
              <ImagePlus className="size-5 text-muted-foreground" />
            )}
            <input
              type="file"
              accept="image/jpeg,image/png,image/webp"
              multiple
              className="sr-only"
              disabled={flawUploading || flawFull}
              onChange={(event) => {
                const files = event.target.files ? Array.from(event.target.files) : []
                event.target.value = ""
                void handleFlawUpload(files)
              }}
            />
          </label>
        </div>
        {flawUploadError ? (
          <p className="text-xs text-destructive">{flawUploadError}</p>
        ) : null}
        <p className="text-[11px] leading-snug text-muted-foreground">
          上传 JPG、PNG、WebP 图片（可多选），最多 {MAX_FLAW_IMAGES} 张；留空时挂售自动使用商品瑕疵图
        </p>
      </div>
    </>
  )
}
