"use client"

import Link from "next/link"
import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react"
import { ChevronRight, FolderTree, Loader2, Pencil, Plus, Search, Tag, Upload } from "lucide-react"
import { toast } from "sonner"

import { CategorySearchSelect } from "@/components/layout/category-search-select"
import { usePermissions } from "@/components/layout/permissions-context"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { FilterSelect, toolbarFieldClass } from "@/components/ui/filter-select"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { SearchableSelect } from "@/components/ui/searchable-select"
import { api, apiForm } from "@/lib/api"
import { readSession } from "@/lib/session"
import { cn } from "@/lib/utils"

type TaxonomySummary = { enabled: number; disabled: number }

type BrandRow = {
  id: number
  name: string
  normalized_name: string
  miniprogram_brand_id?: string | null
  fen95_brand_id?: number | null
  status: string
  product_count: number
  has_logo?: boolean
  fen95_ids?: number[]
  fen95_categories?: string
}

type CategoryRow = {
  id: number
  name: string
  code: string
  parent_id: number | null
  parent_name: string | null
  sort_order: number
  status: string
  product_count: number
}

type BrandList = { items: BrandRow[]; total: number; page?: number | null; page_size?: number | null; summary?: TaxonomySummary }

const TAXONOMY_PAGE_SIZE = 20
type CategoryList = {
  items: CategoryRow[]
  total: number
  page?: number | null
  page_size?: number | null
  summary?: TaxonomySummary
}

const statusLabel: Record<string, string> = { enabled: "已启用", disabled: "已停用" }

const statusFilters = [
  { value: "all", label: "全部状态", dot: "neutral" },
  { value: "enabled", label: "已启用", dot: "success" },
  { value: "disabled", label: "已停用", dot: "muted" },
] as const

function BrandLogo({ id, hasLogo, name, className }: { id: number; hasLogo: boolean; name: string; className?: string }) {
  const [url, setUrl] = useState("")

  useEffect(() => {
    if (!hasLogo) {
      queueMicrotask(() => setUrl(""))
      return
    }
    const controller = new AbortController()
    let objectUrl = ""
    const token = readSession()?.access_token
    fetch(`/api/v1/brands/${id}/logo`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
      signal: controller.signal,
    })
      .then((response) => {
        if (!response.ok) throw new Error("Logo unavailable")
        return response.blob()
      })
      .then((blob) => {
        if (!controller.signal.aborted) {
          objectUrl = URL.createObjectURL(blob)
          setUrl(objectUrl)
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) setUrl("")
      })
    return () => {
      controller.abort()
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [id, hasLogo])

  if (url) {
    return (
      // eslint-disable-next-line @next/next/no-img-element
      <img src={url} alt={`${name} Logo`} className={cn("size-8 shrink-0 rounded-md border bg-background object-contain", className)} />
    )
  }
  return <Tag className={cn("size-4 shrink-0 text-muted-foreground", className)} />
}

const BRAND_LOGO_ACCEPT = ["image/jpeg", "image/png", "image/webp"] as const

function BrandLogoUploadField({
  inputId,
  logoFile,
  logoPreviewUrl,
  editingBrand,
  showExistingLogo,
  hasExistingLogo,
  onSelectFile,
  onClearNewFile,
  onRemoveExisting,
}: {
  inputId: string
  logoFile: File | null
  logoPreviewUrl: string
  editingBrand: BrandRow | null
  showExistingLogo: boolean
  hasExistingLogo: boolean
  onSelectFile: (file: File) => void
  onClearNewFile: () => void
  onRemoveExisting: () => void
}) {
  const inputRef = useRef<HTMLInputElement>(null)
  const showPreview = Boolean(logoPreviewUrl || showExistingLogo)

  function acceptFile(files: FileList | null) {
    const next = files?.[0]
    if (!next) return
    const byMime = BRAND_LOGO_ACCEPT.includes(next.type as (typeof BRAND_LOGO_ACCEPT)[number])
    const byName = /\.(jpe?g|png|webp)$/i.test(next.name)
    if (!byMime && !byName) {
      toast.error("仅支持 JPG、PNG、WebP 图片")
      return
    }
    if (next.size > 10 * 1024 * 1024) {
      toast.error("单张图片不能超过 10 MB")
      return
    }
    onSelectFile(next)
  }

  const caption = logoFile
    ? `${logoFile.name} · ${(logoFile.size / 1024).toFixed(logoFile.size >= 1024 * 1024 ? 1 : 0)} ${logoFile.size >= 1024 * 1024 ? "MB" : "KB"}`
    : showExistingLogo
      ? "当前品牌 Logo"
      : ""

  return (
  <div>
    <input
      ref={inputRef}
      id={inputId}
      type="file"
      accept="image/jpeg,image/png,image/webp"
      className="sr-only"
      onChange={(event) => {
        acceptFile(event.target.files)
        event.target.value = ""
      }}
    />
    {showPreview ? (
      <div className="flex items-start gap-3 rounded-lg border border-border/80 bg-muted/20 p-3">
        <div className="flex size-16 shrink-0 items-center justify-center overflow-hidden rounded-md border bg-background p-1.5 shadow-xs">
          {logoPreviewUrl ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={logoPreviewUrl} alt="Logo 预览" className="max-h-full max-w-full object-contain" />
          ) : editingBrand ? (
            <BrandLogo id={editingBrand.id} hasLogo name={editingBrand.name} className="size-full max-h-14 max-w-14" />
          ) : null}
        </div>
        <div className="min-w-0 flex-1 space-y-2">
          <p className="truncate text-sm font-medium">{caption}</p>
          <p className="text-xs text-muted-foreground">建议使用正方形或横向透明底图</p>
          <div className="flex flex-wrap gap-2">
            <Button type="button" variant="outline" size="sm" onClick={() => inputRef.current?.click()}>
              更换图片
            </Button>
            {logoFile ? (
              <Button type="button" variant="ghost" size="sm" className="text-muted-foreground" onClick={onClearNewFile}>
                取消选择
              </Button>
            ) : hasExistingLogo && showExistingLogo ? (
              <Button type="button" variant="ghost" size="sm" className="text-muted-foreground" onClick={onRemoveExisting}>
                移除 Logo
              </Button>
            ) : null}
          </div>
        </div>
      </div>
    ) : (
      <label
        htmlFor={inputId}
        className="flex min-h-[7.5rem] cursor-pointer flex-col items-center justify-center rounded-lg border border-dashed border-border/80 bg-muted/15 px-4 py-6 text-center transition-colors hover:border-foreground/30 hover:bg-muted/25"
        onDragOver={(event) => event.preventDefault()}
        onDrop={(event) => {
          event.preventDefault()
          acceptFile(event.dataTransfer.files)
        }}
      >
        <span className="flex size-10 items-center justify-center rounded-full border bg-background/80">
          <Upload className="size-4 text-muted-foreground" />
        </span>
        <span className="mt-3 text-sm font-medium">点击或拖拽上传 Logo</span>
        <span className="mt-1 text-xs text-muted-foreground">JPG / PNG / WebP · 最大 10 MB</span>
      </label>
    )}
  </div>
  )
}

function StatusBadge({ status }: { status: string }) {
  const enabled = status === "enabled"
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full border px-2 py-0.5 text-xs font-medium",
        enabled ? "border-emerald-200/80 bg-emerald-50 text-emerald-800 dark:border-emerald-900/50 dark:bg-emerald-950/40 dark:text-emerald-200" : "border-muted bg-muted/40 text-muted-foreground",
      )}
    >
      {statusLabel[status] ?? status}
    </span>
  )
}

function TaxonomyMetrics({
  mode,
  total,
  summary,
  linkedProducts,
}: {
  mode: "brands" | "categories"
  total: number
  summary?: TaxonomySummary
  linkedProducts: number
}) {
  const metrics =
    mode === "brands"
      ? [
          { label: "品牌总数", value: total },
          { label: "已启用", value: summary?.enabled },
          { label: "已关联商品", value: linkedProducts },
        ]
      : [
          { label: "类目总数", value: total },
          { label: "已启用", value: summary?.enabled },
          { label: "已关联商品", value: linkedProducts },
        ]

  return (
    <div className="grid gap-3 sm:grid-cols-3">
      {metrics.map((metric) => (
        <div key={metric.label} className="relative overflow-hidden rounded-lg border bg-card p-4">
          <div className="pointer-events-none absolute inset-y-0 left-0 w-1 bg-gradient-to-b from-foreground/15 via-foreground/5 to-transparent" aria-hidden />
          <p className="text-xs tracking-wide text-muted-foreground uppercase">{metric.label}</p>
          <p className="mt-3 font-serif text-3xl font-medium tabular-nums tracking-tight">{metric.value ?? "—"}</p>
        </div>
      ))}
    </div>
  )
}

export function CatalogTaxonomyWorkspace({ pathname }: { pathname: "/products/brands" | "/products/categories" }) {
  const permissions = usePermissions()
  const mode = pathname === "/products/brands" ? "brands" : "categories"
  const canCreate = permissions.includes("product.update")

  const [query, setQuery] = useState("")
  const [status, setStatus] = useState("all")
  const [page, setPage] = useState(1)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")
  const [brands, setBrands] = useState<BrandList | null>(null)
  const [categories, setCategories] = useState<CategoryList | null>(null)
  const [brandDialogOpen, setBrandDialogOpen] = useState(false)
  const [categoryDialogOpen, setCategoryDialogOpen] = useState(false)
  const [editingBrand, setEditingBrand] = useState<BrandRow | null>(null)
  const [editingCategory, setEditingCategory] = useState<CategoryRow | null>(null)
  const [saving, setSaving] = useState(false)
  const [changingCategoryId, setChangingCategoryId] = useState<number | null>(null)
  const [formName, setFormName] = useState("")
  const [formBrandStatus, setFormBrandStatus] = useState<"enabled" | "disabled">("enabled")
  const [formMiniprogramBrandId, setFormMiniprogramBrandId] = useState("")
  const [formFen95BrandId, setFormFen95BrandId] = useState("")
  const [formCategoryStatus, setFormCategoryStatus] = useState<"enabled" | "disabled">("enabled")
  const [formLogoFile, setFormLogoFile] = useState<File | null>(null)
  const [formRemoveLogo, setFormRemoveLogo] = useState(false)
  const [logoPreviewUrl, setLogoPreviewUrl] = useState("")
  const [formCode, setFormCode] = useState("")
  const [formParentId, setFormParentId] = useState<number | null>(null)
  const [formSort, setFormSort] = useState("0")

  const loadMiniprogramBrands = useCallback(async (query: string) => {
    const result = await api<{ list: { id: string; name: string; nameEn?: string }[] }>(`/brands/miniprogram?q=${encodeURIComponent(query)}&page=1`)
    if (result.code !== 0) return []
    return result.data.list.map((brand) => ({ value: String(brand.id), label: `${brand.name}${brand.nameEn ? ` / ${brand.nameEn}` : ""} · ${brand.id}` }))
  }, [])

  const loadFen95Brands = useCallback(async (query: string) => {
    const result = await api<{ items: { id: number; name: string; categories?: string }[] }>(`/brands/fen95?q=${encodeURIComponent(query)}`)
    if (result.code !== 0) return []
    return result.data.items.map((brand) => ({ value: String(brand.id), label: `${brand.name} · ${brand.id}`, hint: brand.categories || undefined }))
  }, [])

  const title = mode === "brands" ? "品牌" : "商品类目"

  const load = useCallback(() => {
    setLoading(true)
    const params = new URLSearchParams({ status })
    if (mode === "brands") {
      params.set("page", String(page))
      params.set("page_size", String(TAXONOMY_PAGE_SIZE))
    }
    if (query.trim()) params.set("q", query.trim())
    const path = mode === "brands" ? `/brands?${params}` : `/categories?${params}`
    return api<BrandList | CategoryList>(path)
      .then((result) => {
        if (result.code !== 0) {
          setError(result.message)
          return
        }
        if (mode === "brands") setBrands(result.data as BrandList)
        else setCategories(result.data as CategoryList)
        setError("")
      })
      .catch(() => setError("无法加载数据，请检查服务连接。"))
      .finally(() => setLoading(false))
  }, [mode, page, query, status])

  useEffect(() => {
    let cancelled = false
    const timer = window.setTimeout(() => {
      load().then(() => {
        if (cancelled) return
      })
    }, query ? 300 : 0)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [load, query])

  const items = useMemo(() => mode === "brands" ? brands?.items ?? [] : categories?.items ?? [], [mode, brands?.items, categories?.items])
  const total = mode === "brands" ? brands?.total ?? 0 : categories?.total ?? 0
  const summary = mode === "brands" ? brands?.summary : categories?.summary
  const linkedProducts = useMemo(() => items.reduce((sum, row) => sum + row.product_count, 0), [items])
  const taxonomyTotalPages = useMemo(() => Math.max(1, Math.ceil(total / TAXONOMY_PAGE_SIZE)), [total])
  const [collapsedCategoryIds, setCollapsedCategoryIds] = useState<Set<number>>(new Set())

  const categoryTree = useMemo(() => {
    const rows = (categories?.items ?? []) as CategoryRow[]
    const roots = rows
      .filter((row) => !row.parent_id)
      .sort((a, b) => a.sort_order - b.sort_order || a.name.localeCompare(b.name))
    const childrenMap = new Map<number, CategoryRow[]>()
    rows
      .filter((row) => row.parent_id)
      .forEach((row) => {
        const list = childrenMap.get(row.parent_id as number) ?? []
        list.push(row)
        childrenMap.set(row.parent_id as number, list)
      })
    childrenMap.forEach((list) => list.sort((a, b) => a.sort_order - b.sort_order || a.name.localeCompare(b.name)))
    return { roots, childrenMap }
  }, [categories])

  const toggleCategory = useCallback((id: number) => {
    setCollapsedCategoryIds((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }, [])

  const renderCategoryRow = (category: CategoryRow, level: number, childCount: number) => {
    const isCollapsed = collapsedCategoryIds.has(category.id)
    return (
      <tr key={category.id} className="hover:bg-muted/20">
        <td className="px-5 py-3">
          <span className={`flex items-center gap-2 ${level > 0 ? "pl-8" : ""}`}>
            {childCount > 0 ? (
              <button
                type="button"
                aria-label={isCollapsed ? "展开" : "收起"}
                className="rounded p-0.5 text-muted-foreground hover:bg-muted"
                onClick={() => toggleCategory(category.id)}
              >
                <ChevronRight className={`size-4 transition-transform ${isCollapsed ? "" : "rotate-90"}`} />
              </button>
            ) : level === 0 ? (
              <FolderTree className="size-4 shrink-0 text-muted-foreground" />
            ) : (
              <span className="inline-block size-4 shrink-0" />
            )}
            <span className={level > 0 ? "text-muted-foreground" : "font-medium"}>{category.name}</span>
            <span
              className={`rounded px-1.5 py-0.5 text-[10px] ${
                level > 0 ? "bg-muted text-muted-foreground" : "bg-primary/10 text-primary"
              }`}
            >
              {level === 0 ? "一级" : "二级"}
            </span>
            {level === 0 && childCount > 0 ? (
              <span className="text-[10px] text-muted-foreground">{childCount} 个子类</span>
            ) : null}
          </span>
        </td>
        <td className="px-5 py-3 font-mono text-xs text-muted-foreground">
          {category.code.startsWith("fen95-") ? category.code.slice(6) : category.code}
        </td>
        <td className="px-5 py-3 text-muted-foreground">{category.parent_name || "—"}</td>
        <td className="px-5 py-3 tabular-nums text-muted-foreground">{category.sort_order}</td>
        <td className="px-5 py-3">
          <div className="flex items-center gap-2">
            <StatusBadge status={category.status} />
            {canCreate ? (
              <button
                type="button"
                disabled={changingCategoryId === category.id}
                onClick={() => void changeCategoryStatus(category)}
                className="text-xs text-muted-foreground underline-offset-2 hover:text-foreground hover:underline disabled:opacity-50"
                aria-label={`${category.status === "enabled" ? "停用" : "启用"}类目 ${category.name}`}
              >
                {changingCategoryId === category.id ? "处理中…" : category.status === "enabled" ? "停用" : "启用"}
              </button>
            ) : null}
          </div>
        </td>
        <td className="px-5 py-3 text-right tabular-nums">{category.product_count}</td>
        <td className="px-5 py-3">
          <div className="flex flex-wrap items-center gap-3">
            {canCreate ? (
              <button
                type="button"
                className="inline-flex items-center gap-1 text-sm text-primary hover:underline"
                onClick={() => openCategoryDialog(category)}
              >
                <Pencil className="size-3.5" />
                编辑
              </button>
            ) : null}
            {category.product_count > 0 ? (
              <Link href={`/products?category_id=${category.id}`} className="text-sm text-primary hover:underline">
                查看商品
              </Link>
            ) : canCreate ? null : (
              <span className="text-sm text-muted-foreground">—</span>
            )}
          </div>
        </td>
      </tr>
    )
  }

  useEffect(() => {
    if (!formLogoFile) {
      queueMicrotask(() => setLogoPreviewUrl(""))
      return
    }
    const objectUrl = URL.createObjectURL(formLogoFile)
    queueMicrotask(() => setLogoPreviewUrl(objectUrl))
    return () => URL.revokeObjectURL(objectUrl)
  }, [formLogoFile])

  function resetCategoryForm() {
    setEditingCategory(null)
    setFormName("")
    setFormCode("")
    setFormParentId(null)
    setFormSort("0")
    setFormCategoryStatus("enabled")
  }

  function resetBrandForm() {
    setEditingBrand(null)
    setFormName("")
    setFormMiniprogramBrandId("")
    setFormFen95BrandId("")
    setFormBrandStatus("enabled")
    setFormLogoFile(null)
    setFormRemoveLogo(false)
  }

  function openBrandDialog(brand?: BrandRow) {
    resetBrandForm()
    if (brand) {
      setEditingBrand(brand)
      setFormName(brand.name)
      setFormMiniprogramBrandId(brand.miniprogram_brand_id || "")
      setFormFen95BrandId(brand.fen95_brand_id ? String(brand.fen95_brand_id) : "")
      setFormBrandStatus(brand.status === "disabled" ? "disabled" : "enabled")
    }
    setBrandDialogOpen(true)
  }

  async function handleBrandSubmit(event: React.FormEvent) {
    event.preventDefault()
    if (!formName.trim()) {
      toast.error("请填写品牌名称")
      return
    }
    setSaving(true)
    try {
      const fd = new FormData()
      fd.append("name", formName.trim())
      fd.append("miniprogram_brand_id", formMiniprogramBrandId.trim())
      fd.append("fen95_brand_id", formFen95BrandId.trim())
      if (editingBrand) {
        fd.append("status", formBrandStatus)
        if (formRemoveLogo) fd.append("remove_logo", "1")
      }
      if (formLogoFile) fd.append("logo", formLogoFile)
      const path = editingBrand ? `/brands/${editingBrand.id}` : "/brands"
      const result = await apiForm<BrandRow>(path, fd, { method: editingBrand ? "PUT" : "POST" })
      if (result.code !== 0) {
        toast.error(result.message || "保存失败")
        return
      }
      toast.success(editingBrand ? "品牌已更新" : "品牌已创建")
      setBrandDialogOpen(false)
      resetBrandForm()
      if (page === 1) await load()
      else setPage(1)
    } catch {
      toast.error("保存失败，请检查网络连接")
    } finally {
      setSaving(false)
    }
  }

  function openCategoryDialog(category?: CategoryRow) {
    resetCategoryForm()
    if (category) {
      setEditingCategory(category)
      setFormName(category.name)
      setFormCode(category.code)
      setFormParentId(category.parent_id)
      setFormSort(String(category.sort_order))
      setFormCategoryStatus(category.status === "disabled" ? "disabled" : "enabled")
    }
    setCategoryDialogOpen(true)
  }

  async function changeCategoryStatus(category: CategoryRow) {
    const nextStatus = category.status === "enabled" ? "disabled" : "enabled"
    setChangingCategoryId(category.id)
    try {
      const result = await api<CategoryRow>(`/categories/${category.id}`, {
        method: "PUT",
        body: JSON.stringify({ status: nextStatus }),
      })
      if (result.code !== 0) {
        toast.error(result.message || "状态更新失败")
        return
      }
      toast.success(nextStatus === "enabled" ? "类目已启用" : "类目已停用")
      await load()
    } catch {
      toast.error("状态更新失败，请检查网络连接")
    } finally {
      setChangingCategoryId(null)
    }
  }

  async function handleCategorySubmit(event: React.FormEvent) {
    event.preventDefault()
    if (!formName.trim()) {
      toast.error("请填写类目名称")
      return
    }
    setSaving(true)
    try {
      const body = {
        name: formName.trim(),
        code: formCode.trim() || undefined,
        parent_id: formParentId,
        sort_order: Number(formSort) || 0,
        status: formCategoryStatus,
      }
      const path = editingCategory ? `/categories/${editingCategory.id}` : "/categories"
      const result = await api<CategoryRow>(path, {
        method: editingCategory ? "PUT" : "POST",
        body: JSON.stringify(body),
      })
      if (result.code !== 0) {
        toast.error(result.message || "保存失败")
        return
      }
      toast.success(editingCategory ? "类目已更新" : "类目已创建")
      setCategoryDialogOpen(false)
      resetCategoryForm()
      if (page === 1) await load()
      else setPage(1)
    } catch {
      toast.error("保存失败，请检查网络连接")
    } finally {
      setSaving(false)
    }
  }

  const showExistingLogo = Boolean(editingBrand?.has_logo && !formRemoveLogo && !formLogoFile)

  return (
    <div className="space-y-4">
      <TaxonomyMetrics mode={mode} total={total} summary={summary} linkedProducts={linkedProducts} />

      <section className="overflow-hidden rounded-xl border bg-card shadow-xs">
        <div className="flex flex-wrap items-center gap-2 border-b p-4">
          <div className="relative min-w-48 flex-1 sm:max-w-sm">
            <Search className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
            <input
              aria-label={`搜索${title}`}
              value={query}
              onChange={(event) => { setQuery(event.target.value); setPage(1) }}
              placeholder={mode === "brands" ? "按名称搜索品牌…" : "按名称或编码搜索类目…"}
              className={cn(toolbarFieldClass, "w-full pr-3 pl-9")}
            />
          </div>
          <FilterSelect
            label="启用状态"
            value={status}
            onValueChange={(value) => { setStatus(value); setPage(1) }}
            options={statusFilters}
          />
          {canCreate ? (
            <Button
              type="button"
              className="ml-auto gap-2"
              onClick={() => {
                if (mode === "brands") openBrandDialog()
                else openCategoryDialog()
              }}
            >
              <Plus className="size-4" />
              {mode === "brands" ? "新建品牌" : "新建类目"}
            </Button>
          ) : null}
        </div>

        {error ? (
          <p className="p-8 text-center text-sm text-destructive">{error}</p>
        ) : loading ? (
          <p className="flex items-center justify-center gap-2 p-12 text-sm text-muted-foreground">
            <Loader2 className="size-4 animate-spin" />
            正在加载…
          </p>
        ) : mode === "brands" ? (
          <>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[980px] text-left text-sm">
                <thead className="border-b bg-muted/35 text-xs text-muted-foreground">
                  <tr>
                    <th className="px-5 py-3 font-medium">Logo</th>
                    <th className="px-5 py-3 font-medium">品牌</th>
                    <th className="px-5 py-3 font-medium">规范名</th>
                    <th className="px-5 py-3 font-medium">小程序品牌ID</th>
                    <th className="px-5 py-3 font-medium">95分ID</th>
                    <th className="px-5 py-3 font-medium">95类目目</th>
                    <th className="px-5 py-3 font-medium">状态</th>
                    <th className="px-5 py-3 text-right font-medium">商品数</th>
                    <th className="px-5 py-3 font-medium">操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {(items as BrandRow[]).map((brand) => (
                    <tr key={brand.id} className="hover:bg-muted/20">
                      <td className="px-5 py-3">
                        <BrandLogo id={brand.id} hasLogo={Boolean(brand.has_logo)} name={brand.name} />
                      </td>
                      <td className="px-5 py-3 font-medium">{brand.name}</td>
                      <td className="px-5 py-3 font-mono text-xs text-muted-foreground">{brand.normalized_name}</td>
                      <td className="px-5 py-3 font-mono text-xs">
                        {brand.miniprogram_brand_id ? (
                          <span className="text-foreground">{brand.miniprogram_brand_id}</span>
                        ) : (
                          <span className="text-muted-foreground">未映射</span>
                        )}
                      </td>
                      <td className="px-5 py-3 font-mono text-xs">
                        {brand.fen95_ids?.length ? (
                          <span className="text-foreground">{brand.fen95_ids.join(" / ")}</span>
                        ) : (
                          <span className="text-muted-foreground">未匹配</span>
                        )}
                      </td>
                      <td className="px-5 py-3 text-xs">
                        {brand.fen95_categories ? (
                          <span className="text-foreground">{brand.fen95_categories.replace(/、/g, " / ")}</span>
                        ) : (
                          <span className="text-muted-foreground">—</span>
                        )}
                      </td>
                      <td className="px-5 py-3">
                        <StatusBadge status={brand.status} />
                      </td>
                      <td className="px-5 py-3 text-right tabular-nums">{brand.product_count}</td>
                      <td className="px-5 py-3">
                        <div className="flex flex-wrap items-center gap-3">
                          {canCreate ? (
                            <button type="button" className="inline-flex items-center gap-1 text-sm text-primary hover:underline" onClick={() => openBrandDialog(brand)}>
                              <Pencil className="size-3.5" />
                              编辑
                            </button>
                          ) : null}
                          {brand.product_count > 0 ? (
                            <Link href={`/products?brand_id=${brand.id}`} className="text-sm text-primary hover:underline">
                              查看商品
                            </Link>
                          ) : canCreate ? null : (
                            <span className="text-sm text-muted-foreground">—</span>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {!items.length ? (
              <div className="flex min-h-48 flex-col items-center justify-center text-center">
                <Tag className="size-6 text-muted-foreground" />
                <p className="mt-3 text-sm text-muted-foreground">暂无匹配品牌</p>
                {canCreate ? (
                  <Button type="button" variant="outline" size="sm" className="mt-4" onClick={() => openBrandDialog()}>
                    新建品牌
                  </Button>
                ) : null}
              </div>
            ) : null}
            {total > 0 ? (
              <div className="flex flex-wrap items-center justify-between gap-3 border-t px-5 py-3 text-sm">
                <span className="text-muted-foreground">
                  共 {total} 个 · 第 {page} / {taxonomyTotalPages} 页
                </span>
                <div className="flex items-center gap-2">
                  <button type="button" disabled={page <= 1} onClick={() => setPage(page - 1)} className="rounded border px-3 py-1 disabled:opacity-40">
                    上一页
                  </button>
                  <button type="button" disabled={page >= taxonomyTotalPages} onClick={() => setPage(page + 1)} className="rounded border px-3 py-1 disabled:opacity-40">
                    下一页
                  </button>
                </div>
              </div>
            ) : null}
          </>
        ) : (
          <>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[880px] text-left text-sm">
                <thead className="border-b bg-muted/35 text-xs text-muted-foreground">
                  <tr>
                    <th className="px-5 py-3 font-medium">类目名称</th>
                    <th className="px-5 py-3 font-medium">95分类目ID</th>
                    <th className="px-5 py-3 font-medium">上级</th>
                    <th className="px-5 py-3 font-medium">排序</th>
                    <th className="px-5 py-3 font-medium">状态</th>
                    <th className="px-5 py-3 text-right font-medium">商品数</th>
                    <th className="px-5 py-3 font-medium">操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {query.trim() || !categoryTree.roots.length
                    ? (items as CategoryRow[]).map((category) =>
                        renderCategoryRow(category, category.parent_id ? 1 : 0, 0),
                      )
                    : categoryTree.roots.map((root) => {
                        const children = categoryTree.childrenMap.get(root.id) ?? []
                        return (
                          <Fragment key={root.id}>
                            {renderCategoryRow(root, 0, children.length)}
                            {collapsedCategoryIds.has(root.id)
                              ? null
                              : children.map((child) => renderCategoryRow(child, 1, 0))}
                          </Fragment>
                        )
                      })}
                </tbody>
              </table>
            </div>
            {!items.length ? (
              <div className="flex min-h-48 flex-col items-center justify-center text-center">
                <FolderTree className="size-6 text-muted-foreground" />
                <p className="mt-3 text-sm text-muted-foreground">暂无匹配类目</p>
                {canCreate ? (
                  <Button type="button" variant="outline" size="sm" className="mt-4" onClick={() => openCategoryDialog()}>
                    新建类目
                  </Button>
                ) : null}
              </div>
            ) : null}
            {total > 0 ? (
              <div className="border-t px-5 py-3 text-sm text-muted-foreground">
                {query.trim()
                  ? `共 ${total} 个类目`
                  : `共 ${total} 个类目：一级 ${categoryTree.roots.length} 个 · 二级 ${Array.from(
                      categoryTree.childrenMap.values(),
                    ).reduce((sum, list) => sum + list.length, 0)} 个`}
              </div>
            ) : null}
          </>
        )}
      </section>

      <Dialog
        open={brandDialogOpen}
        onOpenChange={(open) => {
          setBrandDialogOpen(open)
          if (!open) resetBrandForm()
        }}
      >
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>{editingBrand ? "编辑品牌" : "新建品牌"}</DialogTitle>
            <DialogDescription>名称用于录入与识别匹配；支持 JPG / PNG / WebP Logo，单张不超过 10 MB。</DialogDescription>
          </DialogHeader>
          <form onSubmit={handleBrandSubmit} className="flex flex-col gap-4">
            <div className="space-y-2">
              <Label htmlFor="brand-name">品牌名称</Label>
              <Input id="brand-name" value={formName} onChange={(event) => setFormName(event.target.value)} placeholder="例如 Chanel" autoFocus />
            </div>
            <div className="space-y-2">
              <Label htmlFor="brand-miniprogram-id">小程序品牌 ID（可选）</Label>
              <SearchableSelect
                id="brand-miniprogram-id"
                value={formMiniprogramBrandId}
                selectedLabel={editingBrand?.miniprogram_brand_id === formMiniprogramBrandId ? formMiniprogramBrandId : undefined}
                onValueChange={setFormMiniprogramBrandId}
                loadOptions={loadMiniprogramBrands}
                placeholder="搜索小程序品牌名称"
                searchPlaceholder="搜索小程序品牌名称"
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="brand-fen95-id">95分品牌 ID（可选）</Label>
              <SearchableSelect
                id="brand-fen95-id"
                value={formFen95BrandId}
                selectedLabel={editingBrand?.fen95_brand_id && String(editingBrand.fen95_brand_id) === formFen95BrandId ? formFen95BrandId : undefined}
                onValueChange={setFormFen95BrandId}
                loadOptions={loadFen95Brands}
                placeholder="搜索95分品牌名称或 ID"
                searchPlaceholder="搜索95分品牌名称或 ID"
              />
            </div>
            {editingBrand ? (
              <div className="space-y-2">
                <Label htmlFor="brand-status">状态</Label>
                <FilterSelect
                  label="启用状态"
                  value={formBrandStatus}
                  onValueChange={(value) => setFormBrandStatus(value === "disabled" ? "disabled" : "enabled")}
                  options={[
                    { value: "enabled", label: "已启用", dot: "success" },
                    { value: "disabled", label: "已停用", dot: "muted" },
                  ]}
                />
              </div>
            ) : null}
            <div className="space-y-2">
              <Label htmlFor="brand-logo">品牌 Logo（可选）</Label>
              <BrandLogoUploadField
                inputId="brand-logo"
                logoFile={formLogoFile}
                logoPreviewUrl={logoPreviewUrl}
                editingBrand={editingBrand}
                showExistingLogo={showExistingLogo}
                hasExistingLogo={Boolean(editingBrand?.has_logo)}
                onSelectFile={(file) => {
                  setFormLogoFile(file)
                  setFormRemoveLogo(false)
                }}
                onClearNewFile={() => setFormLogoFile(null)}
                onRemoveExisting={() => {
                  setFormRemoveLogo(true)
                  setFormLogoFile(null)
                }}
              />
              {formRemoveLogo && editingBrand?.has_logo && !formLogoFile ? (
                <p className="text-xs text-amber-600 dark:text-amber-400/90">保存后将移除当前 Logo，可再次上传新图。</p>
              ) : null}
            </div>
            <DialogFooter className="flex-row gap-2 sm:justify-end">
              <Button type="button" variant="outline" onClick={() => setBrandDialogOpen(false)} disabled={saving}>
                取消
              </Button>
              <Button type="submit" disabled={saving}>
                {saving ? <Loader2 className="size-4 animate-spin" /> : "保存"}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      <Dialog
        open={categoryDialogOpen}
        onOpenChange={(open) => {
          setCategoryDialogOpen(open)
          if (!open) resetCategoryForm()
        }}
      >
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>{editingCategory ? "编辑类目" : "新建类目"}</DialogTitle>
            <DialogDescription>编码需全局唯一；留空新建时将根据名称自动生成。</DialogDescription>
          </DialogHeader>
          <form onSubmit={handleCategorySubmit} className="flex flex-col gap-4">
            <div className="space-y-2">
              <Label htmlFor="category-name">类目名称</Label>
              <Input id="category-name" value={formName} onChange={(event) => setFormName(event.target.value)} placeholder="例如 手提包" autoFocus />
            </div>
            <div className="space-y-2">
              <Label htmlFor="category-code">类目编码{editingCategory ? "" : "（可选）"}</Label>
              <Input
                id="category-code"
                value={formCode}
                onChange={(event) => setFormCode(event.target.value)}
                placeholder="handbag"
                className="font-mono text-sm"
              />
            </div>
            <div className="space-y-2">
              <Label>上级类目（可选）</Label>
              <CategorySearchSelect
                value={formParentId != null ? String(formParentId) : ""}
                initialName={editingCategory?.parent_name ?? undefined}
                onValueChange={(next) => setFormParentId(next ? Number(next) : null)}
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="category-sort">排序</Label>
              <Input id="category-sort" type="number" value={formSort} onChange={(event) => setFormSort(event.target.value)} />
            </div>
            <div className="space-y-2">
              <Label>启用状态</Label>
              <FilterSelect
                label="启用状态"
                value={formCategoryStatus}
                onValueChange={(value) => setFormCategoryStatus(value === "disabled" ? "disabled" : "enabled")}
                options={[
                  { value: "enabled", label: "已启用", dot: "success" },
                  { value: "disabled", label: "已停用", dot: "muted" },
                ]}
              />
            </div>
            <DialogFooter className="flex-row gap-2 sm:justify-end">
              <Button type="button" variant="outline" onClick={() => setCategoryDialogOpen(false)} disabled={saving}>
                取消
              </Button>
              <Button type="submit" disabled={saving}>
                {saving ? <Loader2 className="size-4 animate-spin" /> : "保存"}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  )
}
