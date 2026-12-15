"use client"

import Link from "next/link"
import { useRouter } from "next/navigation"
import { useEffect, useMemo, useState, type FormEvent } from "react"
import { ImagePlus, Loader2, X } from "lucide-react"
import { toast } from "sonner"

import { usePermissions } from "@/components/layout/permissions-context"
import { BrandSearchSelect } from "@/components/layout/brand-search-select"
import { BAG_CATEGORY_ROOT_CODE, CategorySearchSelect } from "@/components/layout/category-search-select"
import {
  EBAY_CONDITION_OPTIONS,
  ENTRY_TEXTAREA_CLASS,
  EntryChecklist,
} from "@/components/layout/product-entry-ui"
import { Button } from "@/components/ui/button"
import { FilterSelect } from "@/components/ui/filter-select"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { api } from "@/lib/api"

type ManualProductDraft = {
  title: string
  category_id: string
  brand_id: string
  series: string
  article_no: string
  model_name: string
  color: string
  material: string
  specification: string
  condition_grade: string
  defects: string
  description: string
  cost_price: string
  sale_price: string
  currency: string
  on_hand: string
}

type CreateProductResult = {
  id: number
  product_no: string
  title: string
  review_status: string
}

const initialDraft: ManualProductDraft = {
  title: "",
  category_id: "",
  brand_id: "",
  series: "",
  article_no: "",
  model_name: "",
  color: "",
  material: "",
  specification: "",
  condition_grade: "",
  defects: "",
  description: "",
  cost_price: "",
  sale_price: "",
  currency: "CNY",
  on_hand: "1",
}

function FormSection({
  index,
  title,
  description,
  children,
}: {
  index: number
  title: string
  description: string
  children: React.ReactNode
}) {
  return (
    <section id={`manual-step-${index}`} className="scroll-mt-20 overflow-hidden rounded-xl border bg-card shadow-xs">
      <div className="border-b px-5 py-4">
        <h2 className="text-sm font-semibold">{title}</h2>
        <p className="mt-1 text-xs text-muted-foreground">{description}</p>
      </div>
      <div className="grid gap-4 p-5 md:grid-cols-2">{children}</div>
    </section>
  )
}

function Field({
  label,
  htmlFor,
  hint,
  required,
  className,
  children,
}: {
  label: string
  htmlFor: string
  hint?: string
  required?: boolean
  className?: string
  children: React.ReactNode
}) {
  return (
    <div className={className}>
      <Label htmlFor={htmlFor} className="mb-1.5">
        {label}
        {required ? <span className="text-destructive"> *</span> : null}
      </Label>
      {children}
      {hint ? <p className="mt-1.5 text-xs text-muted-foreground">{hint}</p> : null}
    </div>
  )
}

export function ProductManualEntry() {
  const router = useRouter()
  const permissions = usePermissions()
  const canCreate = permissions.includes("product.create")
  const [draft, setDraft] = useState<ManualProductDraft>(initialDraft)
  const [saving, setSaving] = useState(false)
  const [imagePreviews, setImagePreviews] = useState<{ id: string; name: string; url: string }[]>([])

  useEffect(() => {
    return () => {
      for (const preview of imagePreviews) URL.revokeObjectURL(preview.url)
    }
  }, [imagePreviews])

  const checklist = useMemo(
    () => [
      { id: "title", label: "商品名称", done: Boolean(draft.title.trim()) },
      { id: "category", label: "商品类目", done: Boolean(draft.category_id) },
      { id: "condition", label: "成色等级", done: Boolean(draft.condition_grade) },
      { id: "price", label: "成本价", done: draft.cost_price.trim() !== "" && Number(draft.cost_price) >= 0 },
      { id: "images", label: "商品图片", done: imagePreviews.length > 0 },
    ],
    [draft, imagePreviews.length],
  )

  const completedCount = checklist.filter((item) => item.done).length

  function updateField<K extends keyof ManualProductDraft>(key: K, value: ManualProductDraft[K]) {
    setDraft((current) => ({ ...current, [key]: value }))
  }

  function handleImages(event: React.ChangeEvent<HTMLInputElement>) {
    const files = Array.from(event.target.files ?? [])
    if (!files.length) return
    const next = files.slice(0, 12).map((file) => ({
      id: `${file.name}-${file.lastModified}-${Math.random().toString(36).slice(2, 8)}`,
      name: file.name,
      url: URL.createObjectURL(file),
    }))
    setImagePreviews((current) => [...current, ...next].slice(0, 12))
    event.target.value = ""
  }

  function removeImage(id: string) {
    setImagePreviews((current) => {
      const target = current.find((item) => item.id === id)
      if (target) URL.revokeObjectURL(target.url)
      return current.filter((item) => item.id !== id)
    })
  }

  async function saveProduct(submitReview: boolean) {
    if (!canCreate) {
      toast.error("没有新建商品权限")
      return
    }
    if (!draft.title.trim()) {
      toast.error("请填写商品名称")
      return
    }
    if (submitReview && !draft.category_id) {
      toast.error("提交审核前请选择类目")
      return
    }
    setSaving(true)
    try {
      const result = await api<CreateProductResult>("/products", {
        method: "POST",
        body: JSON.stringify({
          title: draft.title.trim(),
          category_id: draft.category_id ? Number(draft.category_id) : null,
          brand_id: draft.brand_id ? Number(draft.brand_id) : null,
          series: draft.series.trim() || null,
          article_no: draft.article_no.trim() || null,
          model_name: draft.model_name.trim() || null,
          color: draft.color.trim() || null,
          material: draft.material.trim() || null,
          specification: draft.specification.trim() || null,
          condition_grade: draft.condition_grade || null,
          defects: draft.defects.trim() || null,
          description: draft.description.trim() || null,
          cost_price: draft.cost_price.trim() === "" ? 0 : Number(draft.cost_price),
          sale_price: draft.sale_price.trim() === "" ? 0 : Number(draft.sale_price),
          currency: draft.currency,
          on_hand: Number(draft.on_hand || "0"),
          submit_review: submitReview,
        }),
      })
      if (result.code !== 0 || !result.data) {
        toast.error(result.message || "保存失败")
        return
      }
      toast.success(submitReview ? "已保存并提交审核" : "草稿已保存")
      router.push(`/products/${result.data.id}`)
    } catch {
      toast.error("保存失败，请检查网络连接")
    } finally {
      setSaving(false)
    }
  }

  function handleSubmit(event: FormEvent) {
    event.preventDefault()
    void saveProduct(false)
  }

  return (
    <form className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_280px]" onSubmit={handleSubmit}>
      <div className="space-y-5">
        <FormSection index={1} title="基础信息" description="名称和类目是后续审核、发布的基础。">
          <Field label="商品名称" htmlFor="manual-title" required className="md:col-span-2">
            <Input
              id="manual-title"
              value={draft.title}
              onChange={(event) => updateField("title", event.target.value)}
              placeholder="品牌 + 系列 + 关键规格，例如：LOUIS VUITTON Neverfull MM 老花"
              maxLength={255}
            />
          </Field>
          <Field label="商品类目" htmlFor="manual-category" hint="支持按名称搜索；提交审核前必选">
            <CategorySearchSelect
              id="manual-category"
              value={draft.category_id}
              required
              rootCode={BAG_CATEGORY_ROOT_CODE}
              onValueChange={(next) => updateField("category_id", next)}
            />
          </Field>
          <Field label="品牌" htmlFor="manual-brand" hint="支持按名称搜索">
            <BrandSearchSelect
              id="manual-brand"
              value={draft.brand_id}
              onValueChange={(next) => updateField("brand_id", next)}
            />
          </Field>
          <Field label="系列" htmlFor="manual-series">
            <Input id="manual-series" value={draft.series} onChange={(event) => updateField("series", event.target.value)} placeholder="例如：Neverfull" />
          </Field>
          <Field label="货号" htmlFor="manual-article">
            <Input id="manual-article" value={draft.article_no} onChange={(event) => updateField("article_no", event.target.value)} placeholder="吊牌或包身可见编号" />
          </Field>
          <Field label="型号" htmlFor="manual-model">
            <Input id="manual-model" value={draft.model_name} onChange={(event) => updateField("model_name", event.target.value)} placeholder="例如：M41177" />
          </Field>
        </FormSection>

        <FormSection index={2} title="外观与成色" description="无法确认时留空，不要编造序列号或真伪结论。">
          <Field label="颜色" htmlFor="manual-color">
            <Input id="manual-color" value={draft.color} onChange={(event) => updateField("color", event.target.value)} placeholder="例如：老花 / 黑色" />
          </Field>
          <Field label="材质" htmlFor="manual-material">
            <Input id="manual-material" value={draft.material} onChange={(event) => updateField("material", event.target.value)} placeholder="例如：涂层帆布" />
          </Field>
          <Field label="规格" htmlFor="manual-spec" className="md:col-span-2">
            <Input id="manual-spec" value={draft.specification} onChange={(event) => updateField("specification", event.target.value)} placeholder="尺寸、容量等可见规格" />
          </Field>
          <Field label="成色等级" htmlFor="manual-condition" hint="eBay Condition 标准成色">
            <FilterSelect
              id="manual-condition"
              label="成色等级"
              value={draft.condition_grade}
              onValueChange={(value) => updateField("condition_grade", value)}
              className="w-full"
              options={[
                { value: "", label: "选择成色" },
                ...EBAY_CONDITION_OPTIONS.map((option) => ({ value: option.value, label: option.label })),
              ]}
            />
          </Field>
          <Field label="瑕疵说明" htmlFor="manual-defects" className="md:col-span-2" hint="对应 eBay Condition Description（二手/配件成色刊登时使用）">
            <textarea
              id="manual-defects"
              value={draft.defects}
              onChange={(event) => updateField("defects", event.target.value)}
              placeholder="写明位置与程度，例如：内袋边缘轻微磨损"
              className={ENTRY_TEXTAREA_CLASS}
            />
          </Field>
          <Field label="商品描述" htmlFor="manual-desc" className="md:col-span-2">
            <textarea
              id="manual-desc"
              value={draft.description}
              onChange={(event) => updateField("description", event.target.value)}
              placeholder="补充配件、购入渠道、使用场景等说明"
              className={ENTRY_TEXTAREA_CLASS}
            />
          </Field>
        </FormSection>

        <FormSection index={3} title="价格与库存" description="成本价仅对有权限的用户可见；发布前再核对各平台售价。">
          <Field label="成本价" htmlFor="manual-cost">
            <Input
              id="manual-cost"
              type="number"
              min="0"
              step="0.01"
              value={draft.cost_price}
              onChange={(event) => updateField("cost_price", event.target.value)}
              placeholder="0.00"
            />
          </Field>
          <Field label="参考售价" htmlFor="manual-sale">
            <Input
              id="manual-sale"
              type="number"
              min="0"
              step="0.01"
              value={draft.sale_price}
              onChange={(event) => updateField("sale_price", event.target.value)}
              placeholder="0.00"
            />
          </Field>
          <Field label="币种" htmlFor="manual-currency">
            <FilterSelect
              id="manual-currency"
              label="币种"
              value={draft.currency}
              highlight={false}
              onValueChange={(value) => updateField("currency", value)}
              className="w-full"
              options={[
                { value: "CNY", label: "CNY" },
                { value: "USD", label: "USD" },
                { value: "EUR", label: "EUR" },
              ]}
            />
          </Field>
          <Field label="可售库存" htmlFor="manual-stock" hint="二手单品通常为 1">
            <Input
              id="manual-stock"
              type="number"
              min="0"
              step="1"
              value={draft.on_hand}
              onChange={(event) => updateField("on_hand", event.target.value)}
            />
          </Field>
        </FormSection>

        <FormSection index={4} title="商品图片" description="至少一张主图才能发布；当前先本地预览，保存后可继续在详情页上传。">
          <label
            htmlFor="manual-images"
            className="md:col-span-2 flex min-h-40 cursor-pointer flex-col items-center justify-center rounded-lg border border-dashed bg-muted/15 px-4 text-center transition-colors hover:bg-muted/30"
          >
            <ImagePlus className="size-6 text-muted-foreground" />
            <span className="mt-3 text-sm font-medium">选择图片</span>
            <span className="mt-1 text-xs text-muted-foreground">JPG、PNG、WebP，单张不超过 10 MB，最多 12 张</span>
            <input
              id="manual-images"
              type="file"
              accept="image/jpeg,image/png,image/webp"
              multiple
              onChange={handleImages}
              className="sr-only"
            />
          </label>
          {imagePreviews.length > 0 ? (
            <div className="md:col-span-2 grid grid-cols-3 gap-3 sm:grid-cols-4">
              {imagePreviews.map((preview, index) => (
                <div key={preview.id} className="group relative overflow-hidden rounded-lg border bg-white">
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img src={preview.url} alt={preview.name} className="aspect-square w-full object-contain" />
                  <button
                    type="button"
                    aria-label={`移除第 ${index + 1} 张图片`}
                    onClick={() => removeImage(preview.id)}
                    className="absolute right-1.5 top-1.5 rounded-full bg-black/70 p-1 text-white opacity-0 transition-opacity group-hover:opacity-100"
                  >
                    <X className="size-3.5" />
                  </button>
                  <p className="truncate px-2 py-1 text-[11px] text-muted-foreground">{index === 0 ? "主图候选" : preview.name}</p>
                </div>
              ))}
            </div>
          ) : (
            <p className="md:col-span-2 text-sm text-muted-foreground">还未选择图片。保存草稿后可在商品详情继续补充。</p>
          )}
        </FormSection>
      </div>

      <aside className="order-first lg:order-none lg:sticky lg:top-4 lg:self-start">
        <section className="rounded-xl border bg-card p-5 shadow-xs">
          <EntryChecklist
            title="录入进度"
            completed={completedCount}
            total={checklist.length}
            items={checklist}
            hint="类目与主图在提交审核前建议补全。"
          />
          <div className="my-5 border-t" aria-hidden />
          <p className="text-sm font-semibold">保存</p>
          <p className="mt-1 text-xs leading-5 text-muted-foreground">草稿可随时回来继续编辑。</p>
          <div className="mt-4 grid gap-2">
            <Button type="submit" disabled={saving || !canCreate} className="w-full gap-2">
              {saving ? <Loader2 className="size-4 animate-spin" /> : null}
              {saving ? "保存中" : "保存草稿"}
            </Button>
            <Button
              type="button"
              variant="outline"
              disabled={saving || !canCreate}
              className="w-full"
              onClick={() => void saveProduct(true)}
            >
              保存并提交审核
            </Button>
            <Button type="button" variant="ghost" className="w-full" render={<Link href="/products" />}>
              取消
            </Button>
          </div>
          {!canCreate ? <p className="mt-3 text-xs text-destructive">当前账号没有「新建商品」权限。</p> : null}
        </section>
      </aside>
    </form>
  )
}