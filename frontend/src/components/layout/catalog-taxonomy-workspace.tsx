"use client"

import Link from "next/link"
import { useCallback, useEffect, useMemo, useState } from "react"
import { FolderTree, Loader2, Plus, Search, Tag } from "lucide-react"
import { toast } from "sonner"

import { CategorySearchSelect } from "@/components/layout/category-search-select"
import { usePermissions } from "@/components/layout/permissions-context"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import { api } from "@/lib/api"
import { cn } from "@/lib/utils"

type TaxonomySummary = { enabled: number; disabled: number }

type BrandRow = {
  id: number
  name: string
  normalized_name: string
  status: string
  product_count: number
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

const BRAND_PAGE_SIZE = 20
type CategoryList = { items: CategoryRow[]; total: number; summary?: TaxonomySummary }

const statusLabel: Record<string, string> = { enabled: "已启用", disabled: "已停用" }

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
          { label: "分类总数", value: total },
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
  const [sheetOpen, setSheetOpen] = useState(false)
  const [saving, setSaving] = useState(false)
  const [formName, setFormName] = useState("")
  const [formCode, setFormCode] = useState("")
  const [formParentId, setFormParentId] = useState<number | null>(null)
  const [formSort, setFormSort] = useState("0")

  const title = mode === "brands" ? "品牌" : "商品分类"

  const load = useCallback(() => {
    setLoading(true)
    const params = new URLSearchParams({ status })
    if (mode === "brands") {
      params.set("page", String(page))
      params.set("page_size", String(BRAND_PAGE_SIZE))
    } else {
      params.set("limit", "500")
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

  const items = mode === "brands" ? brands?.items ?? [] : categories?.items ?? []
  const total = mode === "brands" ? brands?.total ?? 0 : categories?.total ?? 0
  const summary = mode === "brands" ? brands?.summary : categories?.summary
  const linkedProducts = useMemo(() => items.reduce((sum, row) => sum + row.product_count, 0), [items])

  const depthById = useMemo(() => {
    if (mode !== "categories") return new Map<number, number>()
    const rows = categories?.items ?? []
    const byId = new Map(rows.map((row) => [row.id, row]))
    const cache = new Map<number, number>()
    const depth = (id: number): number => {
      if (cache.has(id)) return cache.get(id)!
      const row = byId.get(id)
      if (!row?.parent_id || !byId.has(row.parent_id)) {
        cache.set(id, 0)
        return 0
      }
      const value = depth(row.parent_id) + 1
      cache.set(id, value)
      return value
    }
    rows.forEach((row) => depth(row.id))
    return cache
  }, [categories?.items, mode])

  function resetForm() {
    setFormName("")
    setFormCode("")
    setFormParentId(null)
    setFormSort("0")
  }

  async function handleCreate(event: React.FormEvent) {
    event.preventDefault()
    if (!formName.trim()) {
      toast.error(mode === "brands" ? "请填写品牌名称" : "请填写分类名称")
      return
    }
    setSaving(true)
    try {
      const path = mode === "brands" ? "/brands" : "/categories"
      const body =
        mode === "brands"
          ? { name: formName.trim() }
          : {
              name: formName.trim(),
              code: formCode.trim() || undefined,
              parent_id: formParentId,
              sort_order: Number(formSort) || 0,
            }
      const result = await api<BrandRow | CategoryRow>(path, { method: "POST", body: JSON.stringify(body) })
      if (result.code !== 0) {
        toast.error(result.message || "创建失败")
        return
      }
      toast.success(mode === "brands" ? "品牌已创建" : "分类已创建")
      setSheetOpen(false)
      resetForm()
      if (page === 1) await load()
      else setPage(1)
    } catch {
      toast.error("创建失败，请检查网络连接")
    } finally {
      setSaving(false)
    }
  }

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
              placeholder={mode === "brands" ? "按名称搜索品牌…" : "按名称或编码搜索分类…"}
              className="h-9 w-full rounded-md border bg-background pr-3 pl-9 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
            />
          </div>
          <select
            aria-label="启用状态"
            value={status}
            onChange={(event) => { setStatus(event.target.value); setPage(1) }}
            className="h-9 rounded-md border bg-background px-3 text-sm"
          >
            <option value="all">全部状态</option>
            <option value="enabled">已启用</option>
            <option value="disabled">已停用</option>
          </select>
          {canCreate ? (
            <Button
              type="button"
              className="ml-auto gap-2"
              onClick={() => {
                resetForm()
                setSheetOpen(true)
              }}
            >
              <Plus className="size-4" />
              {mode === "brands" ? "新建品牌" : "新建分类"}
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
              <table className="w-full min-w-[720px] text-left text-sm">
                <thead className="border-b bg-muted/35 text-xs text-muted-foreground">
                  <tr>
                    <th className="px-5 py-3 font-medium">品牌</th>
                    <th className="px-5 py-3 font-medium">规范名</th>
                    <th className="px-5 py-3 font-medium">状态</th>
                    <th className="px-5 py-3 text-right font-medium">商品数</th>
                    <th className="px-5 py-3 font-medium">操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {(items as BrandRow[]).map((brand) => (
                    <tr key={brand.id} className="hover:bg-muted/20">
                      <td className="px-5 py-3">
                        <span className="flex items-center gap-2 font-medium">
                          <Tag className="size-4 shrink-0 text-muted-foreground" />
                          {brand.name}
                        </span>
                      </td>
                      <td className="px-5 py-3 font-mono text-xs text-muted-foreground">{brand.normalized_name}</td>
                      <td className="px-5 py-3">
                        <StatusBadge status={brand.status} />
                      </td>
                      <td className="px-5 py-3 text-right tabular-nums">{brand.product_count}</td>
                      <td className="px-5 py-3">
                        {brand.product_count > 0 ? (
                          <Link href={`/products?brand_id=${brand.id}`} className="text-sm text-primary hover:underline">
                            查看商品
                          </Link>
                        ) : (
                          <span className="text-sm text-muted-foreground">—</span>
                        )}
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
                  <Button type="button" variant="outline" size="sm" className="mt-4" onClick={() => setSheetOpen(true)}>
                    新建品牌
                  </Button>
                ) : null}
              </div>
            ) : null}
            {total > BRAND_PAGE_SIZE ? (
              <div className="flex items-center justify-end gap-3 border-t px-5 py-3 text-sm">
                <span className="text-muted-foreground">共 {total} 个</span>
                <button type="button" disabled={page <= 1} onClick={() => setPage(page - 1)} className="rounded border px-3 py-1 disabled:opacity-40">上一页</button>
                <span>{page}</span>
                <button type="button" disabled={page * BRAND_PAGE_SIZE >= total} onClick={() => setPage(page + 1)} className="rounded border px-3 py-1 disabled:opacity-40">下一页</button>
              </div>
            ) : null}
          </>
        ) : (
          <>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[880px] text-left text-sm">
                <thead className="border-b bg-muted/35 text-xs text-muted-foreground">
                  <tr>
                    <th className="px-5 py-3 font-medium">分类</th>
                    <th className="px-5 py-3 font-medium">编码</th>
                    <th className="px-5 py-3 font-medium">上级</th>
                    <th className="px-5 py-3 font-medium">排序</th>
                    <th className="px-5 py-3 font-medium">状态</th>
                    <th className="px-5 py-3 text-right font-medium">商品数</th>
                    <th className="px-5 py-3 font-medium">操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {(items as CategoryRow[]).map((category) => {
                    const depth = depthById.get(category.id) ?? 0
                    return (
                      <tr key={category.id} className="hover:bg-muted/20">
                        <td className="px-5 py-3">
                          <span className="flex items-center gap-2 font-medium" style={{ paddingLeft: depth * 16 }}>
                            {depth > 0 ? <span className="h-4 w-px shrink-0 bg-border" aria-hidden /> : null}
                            <FolderTree className="size-4 shrink-0 text-muted-foreground" />
                            {category.name}
                          </span>
                        </td>
                        <td className="px-5 py-3 font-mono text-xs text-muted-foreground">{category.code}</td>
                        <td className="px-5 py-3 text-muted-foreground">{category.parent_name || "—"}</td>
                        <td className="px-5 py-3 tabular-nums text-muted-foreground">{category.sort_order}</td>
                        <td className="px-5 py-3">
                          <StatusBadge status={category.status} />
                        </td>
                        <td className="px-5 py-3 text-right tabular-nums">{category.product_count}</td>
                        <td className="px-5 py-3">
                          {category.product_count > 0 ? (
                            <Link href={`/products?category_id=${category.id}`} className="text-sm text-primary hover:underline">
                              查看商品
                            </Link>
                          ) : (
                            <span className="text-sm text-muted-foreground">—</span>
                          )}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
            {!items.length ? (
              <div className="flex min-h-48 flex-col items-center justify-center text-center">
                <FolderTree className="size-6 text-muted-foreground" />
                <p className="mt-3 text-sm text-muted-foreground">暂无匹配分类</p>
                {canCreate ? (
                  <Button type="button" variant="outline" size="sm" className="mt-4" onClick={() => setSheetOpen(true)}>
                    新建分类
                  </Button>
                ) : null}
              </div>
            ) : null}
          </>
        )}
      </section>

      <Sheet open={sheetOpen} onOpenChange={setSheetOpen}>
        <SheetContent side="right" className="flex w-full flex-col gap-0 sm:max-w-md">
          <SheetHeader className="border-b pb-4">
            <SheetTitle>{mode === "brands" ? "新建品牌" : "新建分类"}</SheetTitle>
            <SheetDescription>
              {mode === "brands" ? "名称会用于录入与识别匹配，重复品牌将无法创建。" : "编码需全局唯一；留空将根据名称自动生成。"}
            </SheetDescription>
          </SheetHeader>
          <form onSubmit={handleCreate} className="flex flex-1 flex-col gap-4 overflow-y-auto p-4">
            <div className="space-y-2">
              <Label htmlFor="taxonomy-name">{mode === "brands" ? "品牌名称" : "分类名称"}</Label>
              <Input id="taxonomy-name" value={formName} onChange={(event) => setFormName(event.target.value)} placeholder={mode === "brands" ? "例如 Chanel" : "例如 手提包"} autoFocus />
            </div>
            {mode === "categories" ? (
              <>
                <div className="space-y-2">
                  <Label htmlFor="taxonomy-code">分类编码（可选）</Label>
                  <Input id="taxonomy-code" value={formCode} onChange={(event) => setFormCode(event.target.value)} placeholder="handbag" className="font-mono text-sm" />
                </div>
                <div className="space-y-2">
                  <Label>上级分类（可选）</Label>
                  <CategorySearchSelect
                    value={formParentId != null ? String(formParentId) : ""}
                    onValueChange={(next) => setFormParentId(next ? Number(next) : null)}
                  />
                </div>
                <div className="space-y-2">
                  <Label htmlFor="taxonomy-sort">排序</Label>
                  <Input id="taxonomy-sort" type="number" value={formSort} onChange={(event) => setFormSort(event.target.value)} />
                </div>
              </>
            ) : null}
            <div className="mt-auto flex gap-2 border-t pt-4">
              <Button type="button" variant="outline" className="flex-1" onClick={() => setSheetOpen(false)} disabled={saving}>
                取消
              </Button>
              <Button type="submit" className="flex-1" disabled={saving}>
                {saving ? <Loader2 className="size-4 animate-spin" /> : "保存"}
              </Button>
            </div>
          </form>
        </SheetContent>
      </Sheet>
    </div>
  )
}