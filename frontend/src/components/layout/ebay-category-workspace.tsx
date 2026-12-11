"use client"

import { useCallback, useEffect, useState } from "react"
import {
  AlertTriangle,
  CheckCircle2,
  ChevronRight,
  Link2,
  Loader2,
  RefreshCw,
  Search,
  Trash2,
} from "lucide-react"
import { toast } from "sonner"

import { CategorySearchSelect } from "@/components/layout/category-search-select"
import { usePermissions } from "@/components/layout/permissions-context"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { api } from "@/lib/api"
import { cn } from "@/lib/utils"

type TreeStatus = {
  marketplace_id: string
  synced: boolean
  categories: number
  category_tree_id: string
  tree_version: string
  synced_at: string | null
}

type EbayCategoryRow = {
  category_id: string
  name: string
  name_zh?: string | null
  path: string
  path_zh?: string | null
  level: number
  is_leaf: boolean
  parent_category_id: string | null
}

type CategoryMappingRow = {
  id: number
  local_category_id: number
  local_category_name: string | null
  local_category_code: string | null
  marketplace_id: string
  ebay_category_id: string
  ebay_category_name: string
  ebay_category_name_zh?: string | null
  ebay_category_path: string
  ebay_category_path_zh?: string | null
  is_default: boolean
}

function ebayCategoryLabel(row: { name: string; name_zh?: string | null }) {
  const zh = (row.name_zh || "").trim()
  return zh ? `${zh}｜${row.name}` : row.name
}

function ebayCategoryPathLabel(row: { path?: string | null; path_zh?: string | null }) {
  return [row.path_zh?.trim(), row.path?.trim()].filter(Boolean).join(" ｜ ")
}

type VersionCheck = {
  marketplace_id: string
  remote_tree_id: string
  remote_version: string
  local_tree_id: string
  local_version: string
  stale: boolean
}

export function EbayCategoryWorkspace() {
  const permissions = usePermissions()
  const canWrite = permissions.includes("publishing.publish")

  const [status, setStatus] = useState<TreeStatus | null>(null)
  const [statusLoading, setStatusLoading] = useState(true)
  const [syncing, setSyncing] = useState(false)
  const [checkingVersion, setCheckingVersion] = useState(false)
  const [versionHint, setVersionHint] = useState<VersionCheck | null>(null)

  const [query, setQuery] = useState("")
  const [searching, setSearching] = useState(false)
  const [searched, setSearched] = useState(false)
  const [results, setResults] = useState<EbayCategoryRow[]>([])

  const [localCategoryId, setLocalCategoryId] = useState("")
  const [target, setTarget] = useState<EbayCategoryRow | null>(null)
  const [saving, setSaving] = useState(false)

  const [mappings, setMappings] = useState<CategoryMappingRow[]>([])
  const [mappingsLoading, setMappingsLoading] = useState(true)
  const [deletingId, setDeletingId] = useState<number | null>(null)

  const loadStatus = useCallback(async () => {
    setStatusLoading(true)
    try {
      const response = await api<TreeStatus>("/platforms/ebay/categories/status")
      if (response.code === 0 && response.data) setStatus(response.data)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "类目状态加载失败")
    } finally {
      setStatusLoading(false)
    }
  }, [])

  const loadMappings = useCallback(async () => {
    setMappingsLoading(true)
    try {
      const response = await api<{ items: CategoryMappingRow[] }>("/platforms/ebay/category-mappings")
      if (response.code === 0 && response.data) {
        setMappings(Array.isArray(response.data.items) ? response.data.items : [])
      }
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "类目映射加载失败")
    } finally {
      setMappingsLoading(false)
    }
  }, [])

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void loadStatus()
      void loadMappings()
    }, 0)
    return () => window.clearTimeout(timer)
  }, [loadStatus, loadMappings])

  async function syncTree() {
    setSyncing(true)
    try {
      const response = await api<TreeStatus>("/platforms/ebay/categories/sync", {
        method: "POST",
        body: JSON.stringify({}),
      })
      if (response.code !== 0) {
        toast.error(response.message || "类目树同步失败")
        return
      }
      toast.success(response.message || "类目树已同步")
      setVersionHint(null)
      await loadStatus()
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "类目树同步失败")
    } finally {
      setSyncing(false)
    }
  }

  async function checkVersion() {
    setCheckingVersion(true)
    try {
      const response = await api<VersionCheck>("/platforms/ebay/categories/version")
      if (response.code !== 0 || !response.data) {
        toast.error(response.message || "版本检查失败")
        return
      }
      setVersionHint(response.data)
      if (response.data.stale) {
        toast.warning(`eBay 类目树有新版本（本地 ${response.data.local_version || "未同步"} → 远端 ${response.data.remote_version}）`)
      } else {
        toast.success("本地类目树已是最新版本")
      }
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "版本检查失败")
    } finally {
      setCheckingVersion(false)
    }
  }

  async function searchCategories(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const keyword = query.trim()
    if (!keyword) {
      toast.error("请输入类目关键词")
      return
    }
    setSearching(true)
    try {
      const params = new URLSearchParams({ q: keyword, limit: "30", zh: "1" })
      const response = await api<{ items: EbayCategoryRow[] }>(`/platforms/ebay/categories/search?${params}`)
      if (response.code !== 0 || !response.data) {
        toast.error(response.message || "类目搜索失败")
        return
      }
      setResults(Array.isArray(response.data.items) ? response.data.items : [])
      setSearched(true)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "类目搜索失败")
    } finally {
      setSearching(false)
    }
  }

  async function saveMapping() {
    if (!localCategoryId) {
      toast.error("请选择本地商品类目")
      return
    }
    if (!target) {
      toast.error("请在搜索结果中选择一个 eBay 叶子类目")
      return
    }
    setSaving(true)
    try {
      const response = await api<CategoryMappingRow>("/platforms/ebay/category-mappings", {
        method: "POST",
        body: JSON.stringify({
          local_category_id: Number(localCategoryId),
          ebay_category_id: target.category_id,
          ebay_category_name: target.name,
          ebay_category_path: target.path,
        }),
      })
      if (response.code !== 0) {
        toast.error(response.message || "映射保存失败")
        return
      }
      toast.success(response.message || "映射已保存")
      setTarget(null)
      await loadMappings()
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "映射保存失败")
    } finally {
      setSaving(false)
    }
  }

  async function removeMapping(id: number) {
    setDeletingId(id)
    try {
      const response = await api<{ id: number }>(`/platforms/ebay/category-mappings/${id}`, { method: "DELETE" })
      if (response.code !== 0) {
        toast.error(response.message || "删除失败")
        return
      }
      toast.success("映射已删除")
      await loadMappings()
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "删除失败")
    } finally {
      setDeletingId(null)
    }
  }

  return (
    <div className="space-y-4">
      <section className="overflow-hidden rounded-xl border bg-card shadow-xs">
        <div className="flex flex-wrap items-start justify-between gap-4 p-5">
          <div>
            <h1 className="text-xl font-semibold tracking-tight">eBay 类目管理</h1>
            <p className="mt-1 max-w-2xl text-sm text-muted-foreground">
              同步 eBay 官方类目树，把本地商品类目映射到 eBay 叶子类目；挂售时自动带出类目与必填属性。
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="outline" onClick={() => void checkVersion()} disabled={checkingVersion || syncing}>
              {checkingVersion ? <Loader2 className="animate-spin" /> : <AlertTriangle />}
              检查版本
            </Button>
            {canWrite ? (
              <Button onClick={() => void syncTree()} disabled={syncing || checkingVersion}>
                {syncing ? <Loader2 className="animate-spin" /> : <RefreshCw />}
                同步类目树
              </Button>
            ) : null}
          </div>
        </div>
        <div className="grid gap-3 border-t bg-muted/15 px-5 py-4 text-sm sm:grid-cols-2 lg:grid-cols-4">
          <div>
            <div className="text-xs text-muted-foreground">站点（Marketplace）</div>
            <div className="mt-1 font-medium">{status?.marketplace_id ?? "—"}</div>
          </div>
          <div>
            <div className="text-xs text-muted-foreground">类目数量</div>
            <div className="mt-1 font-medium">
              {statusLoading ? "加载中…" : status?.synced ? `${status.categories} 个` : "未同步"}
            </div>
          </div>
          <div>
            <div className="text-xs text-muted-foreground">类目树版本</div>
            <div className="mt-1 flex items-center gap-2 font-medium">
              {status?.tree_version || "—"}
              {status ? (
                <Badge variant={status.synced ? "secondary" : "destructive"}>{status.synced ? "已缓存" : "未缓存"}</Badge>
              ) : null}
            </div>
          </div>
          <div>
            <div className="text-xs text-muted-foreground">最近同步</div>
            <div className="mt-1 font-medium">{formatTime(status?.synced_at)}</div>
          </div>
        </div>
        {versionHint ? (
          <div
            className={cn(
              "flex items-center gap-2 border-t px-5 py-3 text-sm",
              versionHint.stale ? "bg-amber-50 text-amber-800 dark:bg-amber-500/10 dark:text-amber-300" : "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300",
            )}
          >
            {versionHint.stale ? <AlertTriangle className="size-4" /> : <CheckCircle2 className="size-4" />}
            {versionHint.stale
              ? `远端类目树已更新：本地 ${versionHint.local_version || "未同步"}，远端 ${versionHint.remote_version}。建议重新同步。`
              : `类目树版本一致（${versionHint.remote_version}），无需同步。`}
          </div>
        ) : null}
      </section>

      <div className="grid gap-4 lg:grid-cols-2">
        <section className="overflow-hidden rounded-xl border bg-card shadow-xs">
          <div className="border-b px-5 py-4">
            <h2 className="text-base font-semibold">搜索 eBay 类目</h2>
            <p className="mt-1 text-sm text-muted-foreground">基于本地类目缓存搜索；只有叶子类目可以绑定映射。</p>
          </div>
          <form className="flex gap-2 border-b px-5 py-3" onSubmit={searchCategories}>
            <Input
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="例如 Handbags、Sneakers、Watches"
              aria-label="eBay 类目关键词"
            />
            <Button type="submit" variant="outline" disabled={searching}>
              {searching ? <Loader2 className="animate-spin" /> : <Search />}
              搜索
            </Button>
          </form>
          <ul className="max-h-96 divide-y overflow-auto text-sm">
            {!searched ? (
              <li className="px-5 py-6 text-center text-muted-foreground">
                {status?.synced ? "输入关键词开始搜索" : "尚未同步类目树，请先点击右上角「同步类目树」"}
              </li>
            ) : results.length === 0 ? (
              <li className="px-5 py-6 text-center text-muted-foreground">没有匹配的类目</li>
            ) : (
              results.map((row) => (
                <li key={row.category_id}>
                  <button
                    type="button"
                    disabled={!row.is_leaf}
                    onClick={() => setTarget(row)}
                    className={cn(
                      "flex w-full items-center gap-3 px-5 py-3 text-left transition-colors",
                      row.is_leaf ? "hover:bg-muted/50" : "cursor-not-allowed opacity-60",
                      target?.category_id === row.category_id && "bg-muted/70",
                    )}
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2">
                        <span className="truncate font-medium">{ebayCategoryLabel(row)}</span>
                        <Badge variant={row.is_leaf ? "secondary" : "outline"}>{row.is_leaf ? "叶子" : "非叶子"}</Badge>
                      </div>
                      <div className="mt-0.5 truncate text-xs text-muted-foreground">
                        {ebayCategoryPathLabel(row) || row.category_id} · ID {row.category_id}
                      </div>
                    </div>
                    {row.is_leaf ? <ChevronRight className="size-4 shrink-0 text-muted-foreground" /> : null}
                  </button>
                </li>
              ))
            )}
          </ul>
        </section>

        <section className="overflow-hidden rounded-xl border bg-card shadow-xs">
          <div className="border-b px-5 py-4">
            <h2 className="text-base font-semibold">本地类目 → eBay 类目映射</h2>
            <p className="mt-1 text-sm text-muted-foreground">
              选择本地商品类目，再从左边的搜索结果挑选 eBay 叶子类目；同一本地类目每站点保留一条映射。
            </p>
          </div>
          <div className="space-y-4 px-5 py-4">
            <div className="space-y-1.5">
              <Label htmlFor="ebay-local-category">本地商品类目</Label>
              <CategorySearchSelect
                id="ebay-local-category"
                value={localCategoryId}
                onValueChange={setLocalCategoryId}
                required
              />
            </div>
            <div className="space-y-1.5">
              <Label>eBay 叶子类目</Label>
              <div className="rounded-lg border bg-muted/15 px-3 py-2 text-sm">
                {target ? (
                  <div>
                    <div className="flex items-center gap-2 font-medium">
                      <Link2 className="size-4 text-muted-foreground" />
                      {ebayCategoryLabel(target)}
                      <Badge variant="secondary">ID {target.category_id}</Badge>
                    </div>
                    <div className="mt-1 text-xs text-muted-foreground">{ebayCategoryPathLabel(target)}</div>
                  </div>
                ) : (
                  <span className="text-muted-foreground">请先在左侧搜索并选择一个叶子类目</span>
                )}
              </div>
            </div>
            <Button onClick={() => void saveMapping()} disabled={!canWrite || saving}>
              {saving ? <Loader2 className="animate-spin" /> : <Link2 />}
              保存映射
            </Button>
            {!canWrite ? <p className="text-xs text-muted-foreground">当前账号没有挂售权限，无法修改映射。</p> : null}
          </div>
        </section>
      </div>

      <section className="overflow-hidden rounded-xl border bg-card shadow-xs">
        <div className="border-b px-5 py-4">
          <h2 className="text-base font-semibold">已配置映射</h2>
          <p className="mt-1 text-sm text-muted-foreground">挂售时优先使用表单选择的类目；未选择时读取此映射，再回退到店铺 config。</p>
        </div>
        {mappingsLoading ? (
          <div className="flex items-center gap-2 px-5 py-6 text-sm text-muted-foreground">
            <Loader2 className="size-4 animate-spin" /> 映射加载中…
          </div>
        ) : mappings.length === 0 ? (
          <div className="px-5 py-6 text-sm text-muted-foreground">暂无映射。先同步类目树，再在上方建立本地类目与 eBay 叶子类目的对应关系。</div>
        ) : (
          <ul className="divide-y text-sm">
            {mappings.map((row) => (
              <li key={row.id} className="flex flex-wrap items-center gap-3 px-5 py-3">
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <span className="font-medium">{row.local_category_name ?? `本地类目 #${row.local_category_id}`}</span>
                    {row.local_category_code ? (
                      <Badge variant="outline">{row.local_category_code}</Badge>
                    ) : null}
                    <ChevronRight className="size-3.5 text-muted-foreground" />
                    <span className="font-medium text-foreground">
                      {ebayCategoryLabel({ name: row.ebay_category_name || row.ebay_category_id, name_zh: row.ebay_category_name_zh })}
                    </span>
                    <Badge variant="secondary">ID {row.ebay_category_id}</Badge>
                  </div>
                  <div className="mt-0.5 truncate text-xs text-muted-foreground">
                    {ebayCategoryPathLabel({ path: row.ebay_category_path, path_zh: row.ebay_category_path_zh }) || "—"}
                  </div>
                </div>
                {canWrite ? (
                  <Button
                    variant="destructive"
                    size="sm"
                    onClick={() => void removeMapping(row.id)}
                    disabled={deletingId === row.id}
                  >
                    {deletingId === row.id ? <Loader2 className="animate-spin" /> : <Trash2 />}
                    删除
                  </Button>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  )
}

function formatTime(value: string | null | undefined) {
  if (!value) return "—"
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString("zh-CN", { hour12: false })
}
