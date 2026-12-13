"use client"

import Link from "next/link"
import { useSearchParams } from "next/navigation"
import { useCallback, useEffect, useState } from "react"
import { Search } from "lucide-react"
import { toast } from "sonner"

import { usePermissions } from "@/components/layout/permissions-context"
import { ProductThumbnail } from "@/components/layout/product-workspace"
import { Button } from "@/components/ui/button"
import { FilterSelect, toolbarFieldClass } from "@/components/ui/filter-select"
import { api } from "@/lib/api"
import { cn } from "@/lib/utils"

type StockSummary = {
  rows: number
  on_hand: number
  reserved: number
  available: number
  zero: number
}

type InventoryRow = {
  id: number
  sku_id: number
  sku_code: string
  product_id: number
  product_no: string
  title: string
  has_image: boolean
  image_url: string | null
  warehouse_name: string
  on_hand: number
  reserved: number
  available: number
  updated_at: string | null
}

type InventoryPage = {
  items: InventoryRow[]
  total: number
  page: number
  page_size: number
  summary: StockSummary
}

type LogRow = {
  id: number
  type_label: string
  qty: number
  before_on_hand: number
  after_on_hand: number
  before_reserved: number
  after_reserved: number
  remark: string | null
  sku_code: string
  product_id: number
  product_no: string
  title: string
  warehouse_name: string
  created_at: string | null
}

type LogPage = { items: LogRow[]; total: number; page: number; page_size: number }

type Alerts = {
  conflicts: { order_id: number; order_no: string; platform: string; shop: string }[]
  oversell: {
    listing_id: number
    sku_id: number
    sku_code: string
    product_id: number
    title: string
    platform: string
    remote_stock: number
    available: number
  }[]
}

const tabs = [
  { href: "/inventory", label: "总览" },
  { href: "/inventory/logs", label: "流水" },
  { href: "/inventory/adjust", label: "调整" },
  { href: "/inventory/stocktake", label: "盘点" },
  { href: "/inventory/alerts", label: "预警" },
]

const inputClass = "h-9 w-full rounded-md border bg-background px-3 text-sm"

function Pager({ page, total, pageSize, onPage }: { page: number; total: number; pageSize: number; onPage: (page: number) => void }) {
  if (total <= pageSize) return null
  return (
    <div className="flex items-center justify-end gap-3 border-t px-5 py-3 text-sm">
      <span className="text-muted-foreground">共 {total} 条</span>
      <button type="button" disabled={page <= 1} onClick={() => onPage(page - 1)} className="rounded border px-3 py-1 disabled:opacity-40">上一页</button>
      <span className="tabular-nums">{page}</span>
      <button type="button" disabled={page * pageSize >= total} onClick={() => onPage(page + 1)} className="rounded border px-3 py-1 disabled:opacity-40">下一页</button>
    </div>
  )
}

export function InventoryWorkspace({ pathname }: { pathname: string }) {
  const permissions = usePermissions()
  const searchParams = useSearchParams()
  const presetSku = searchParams.get("sku_id") || ""
  const presetQuery = searchParams.get("q") || ""
  const canAdjust = permissions.includes("inventory.adjust")
  const canStocktake = permissions.includes("inventory.stocktake")

  return (
    <section className="min-w-0 overflow-hidden rounded-xl border bg-card shadow-xs">
      <div className="border-b px-5 py-5">
        <h1 className="text-xl font-semibold tracking-tight">库存</h1>
        <p className="mt-1 text-sm text-muted-foreground">可售 = 在库 − 锁定。本地账本为准，渠道库存由同步推送。</p>
      </div>
      <nav aria-label="库存功能" className="flex gap-x-5 overflow-x-auto border-b px-5 text-sm">
        {tabs.map((tab) => (
          <Link
            key={tab.href}
            href={tab.href}
            aria-current={pathname === tab.href ? "page" : undefined}
            className={cn(
              "shrink-0 border-b-2 py-3",
              pathname === tab.href ? "border-primary font-medium text-foreground" : "border-transparent text-muted-foreground hover:text-foreground",
            )}
          >
            {tab.label}
          </Link>
        ))}
      </nav>
      {pathname === "/inventory/logs" ? <LogsPanel initialQuery={presetQuery} /> : null}
      {pathname === "/inventory/adjust" ? <MovementForm key={`adjust-${presetSku}`} mode="adjust" presetSku={presetSku} allowed={canAdjust} /> : null}
      {pathname === "/inventory/stocktake" ? <MovementForm key={`stocktake-${presetSku}`} mode="stocktake" presetSku={presetSku} allowed={canStocktake} /> : null}
      {pathname === "/inventory/alerts" ? <AlertsPanel /> : null}
      {pathname === "/inventory" ? <OverviewPanel initialQuery={presetQuery} canAdjust={canAdjust} canStocktake={canStocktake} /> : null}
    </section>
  )
}

function OverviewPanel({ initialQuery, canAdjust, canStocktake }: { initialQuery: string; canAdjust: boolean; canStocktake: boolean }) {
  const [query, setQuery] = useState(initialQuery)
  const [stock, setStock] = useState("all")
  const [page, setPage] = useState(1)
  const [data, setData] = useState<InventoryPage | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")
  const [syncingId, setSyncingId] = useState<number | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    const params = new URLSearchParams({ page: String(page), stock })
    if (query.trim()) params.set("q", query.trim())
    try {
      const result = await api<InventoryPage>(`/inventory?${params.toString()}`)
      if (result.code !== 0 || !result.data) {
        setError(result.message || "无法加载库存")
        setData(null)
        return
      }
      setData(result.data)
      setError("")
    } catch {
      setError("无法加载库存，请检查服务连接。")
    } finally {
      setLoading(false)
    }
  }, [page, query, stock])

  useEffect(() => {
    const timer = window.setTimeout(() => void load(), 0)
    return () => window.clearTimeout(timer)
  }, [load])

  async function syncSku(skuId: number) {
    setSyncingId(skuId)
    try {
      const result = await api<{ results: { success: boolean; message: string }[] }>("/inventory/sync", {
        method: "POST",
        body: JSON.stringify({ sku_id: skuId }),
      })
      if (result.code !== 0) {
        toast.error(result.message)
        return
      }
      const failed = (result.data?.results || []).filter((row) => !row.success)
      if (!result.data?.results?.length) toast.success("没有在售链接需要同步")
      else if (failed.length) toast.error(failed[0]?.message || "部分链接同步失败")
      else toast.success("已同步可售库存")
      await load()
    } catch {
      toast.error("库存同步失败")
    } finally {
      setSyncingId(null)
    }
  }

  const summary = data?.summary

  return (
    <>
      <div className="flex flex-wrap items-end gap-x-8 gap-y-3 border-b px-5 py-4">
        <LedgerFigure label="在库" value={summary?.on_hand} />
        <span className="pb-1 text-muted-foreground" aria-hidden>−</span>
        <LedgerFigure label="锁定" value={summary?.reserved} />
        <span className="pb-1 text-muted-foreground" aria-hidden>=</span>
        <LedgerFigure label="可售" value={summary?.available} />
        <p className="pb-1 text-xs text-muted-foreground">可售为 0 的库存行 {summary?.zero ?? "—"}</p>
      </div>
      <div className="flex flex-wrap items-center gap-2 border-b p-4">
        <div className="relative min-w-48 flex-1 sm:max-w-xs">
          <Search className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
          <input
            aria-label="搜索库存"
            value={query}
            onChange={(event) => { setQuery(event.target.value); setPage(1) }}
            placeholder="商品名称、编号或 SKU"
            className={cn(toolbarFieldClass, "w-full pr-3 pl-9")}
          />
        </div>
        <FilterSelect
          label="可售情况"
          value={stock}
          onValueChange={(value) => { setStock(value); setPage(1) }}
          options={[
            { value: "all", label: "全部库存" },
            { value: "available", label: "有可售" },
            { value: "zero", label: "可售为 0" },
          ]}
        />
      </div>
      {error ? <p className="p-8 text-center text-sm text-destructive">{error}</p> : loading ? <p className="p-12 text-center text-sm text-muted-foreground">正在加载...</p> : (
        <>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[760px] text-left text-sm">
              <thead className="border-b bg-muted/35 text-xs text-muted-foreground">
                <tr>
                  <th className="px-5 py-3 font-medium">商品</th>
                  <th className="px-5 py-3 font-medium">SKU</th>
                  <th className="px-5 py-3 font-medium">仓库</th>
                  <th className="px-5 py-3 font-medium">在库</th>
                  <th className="px-5 py-3 font-medium">锁定</th>
                  <th className="px-5 py-3 font-medium">可售</th>
                  <th className="px-5 py-3 font-medium">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y">
                {data?.items.map((row) => (
                  <tr key={row.id}>
                    <td className="px-5 py-3">
                      <div className="flex min-w-56 items-center gap-3">
                        <Link href={`/products/${row.product_id}`} aria-label={`查看${row.title}`} className="shrink-0"><ProductThumbnail id={row.product_id} hasImage={row.has_image} imageUrl={row.image_url} className="size-12 rounded-md" /></Link>
                        <div className="min-w-0"><Link href={`/products/${row.product_id}`} className="font-medium hover:text-primary">{row.title}</Link><span className="mt-1 block text-xs text-muted-foreground">{row.product_no}</span></div>
                      </div>
                    </td>
                    <td className="px-5 py-3 font-mono text-xs">{row.sku_code}</td>
                    <td className="px-5 py-3">{row.warehouse_name}</td>
                    <td className="px-5 py-3 tabular-nums">{row.on_hand}</td>
                    <td className="px-5 py-3 tabular-nums">{row.reserved}</td>
                    <td className="px-5 py-3 tabular-nums">{row.available}</td>
                    <td className="px-5 py-3">
                      <div className="flex flex-wrap gap-2">
                        {canAdjust ? <Link href={`/inventory/adjust?sku_id=${row.sku_id}`} className="text-xs text-muted-foreground hover:text-foreground">调整</Link> : null}
                        {canStocktake ? <Link href={`/inventory/stocktake?sku_id=${row.sku_id}`} className="text-xs text-muted-foreground hover:text-foreground">盘点</Link> : null}
                        <button type="button" className="text-xs text-muted-foreground hover:text-foreground disabled:opacity-40" disabled={syncingId === row.sku_id} onClick={() => void syncSku(row.sku_id)}>
                          {syncingId === row.sku_id ? "同步中" : "同步"}
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {!data?.items.length ? <p className="p-12 text-center text-sm text-muted-foreground">没有符合条件的库存行</p> : null}
          <Pager page={page} total={data?.total ?? 0} pageSize={data?.page_size ?? 20} onPage={setPage} />
        </>
      )}
    </>
  )
}

function LedgerFigure({ label, value }: { label: string; value: number | undefined }) {
  return (
    <div>
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className="mt-1 text-2xl font-semibold tabular-nums">{value ?? "—"}</p>
    </div>
  )
}

function LogsPanel({ initialQuery }: { initialQuery: string }) {
  const [query, setQuery] = useState(initialQuery)
  const [page, setPage] = useState(1)
  const [data, setData] = useState<LogPage | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")

  const load = useCallback(async () => {
    setLoading(true)
    const params = new URLSearchParams({ page: String(page) })
    if (query.trim()) params.set("q", query.trim())
    try {
      const result = await api<LogPage>(`/inventory/logs?${params.toString()}`)
      if (result.code !== 0 || !result.data) {
        setError(result.message || "无法加载流水")
        return
      }
      setData(result.data)
      setError("")
    } catch {
      setError("无法加载流水，请检查服务连接。")
    } finally {
      setLoading(false)
    }
  }, [page, query])

  useEffect(() => {
    const timer = window.setTimeout(() => void load(), 0)
    return () => window.clearTimeout(timer)
  }, [load])

  return (
    <>
      <div className="border-b p-4">
        <div className="relative max-w-xs">
          <Search className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
          <input
            aria-label="搜索库存流水"
            value={query}
            onChange={(event) => { setQuery(event.target.value); setPage(1) }}
            placeholder="商品、SKU、事件键或备注"
            className={cn(toolbarFieldClass, "w-full pr-3 pl-9")}
          />
        </div>
      </div>
      {error ? <p className="p-8 text-center text-sm text-destructive">{error}</p> : loading ? <p className="p-12 text-center text-sm text-muted-foreground">正在加载...</p> : (
        <>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[860px] text-left text-sm">
              <thead className="border-b bg-muted/35 text-xs text-muted-foreground">
                <tr>
                  <th className="px-5 py-3 font-medium">时间</th>
                  <th className="px-5 py-3 font-medium">商品</th>
                  <th className="px-5 py-3 font-medium">类型</th>
                  <th className="px-5 py-3 font-medium">数量</th>
                  <th className="px-5 py-3 font-medium">在库</th>
                  <th className="px-5 py-3 font-medium">锁定</th>
                  <th className="px-5 py-3 font-medium">备注</th>
                </tr>
              </thead>
              <tbody className="divide-y">
                {data?.items.map((row) => (
                  <tr key={row.id}>
                    <td className="px-5 py-3 text-xs text-muted-foreground">{row.created_at?.slice(0, 16).replace("T", " ") || "—"}</td>
                    <td className="px-5 py-3">
                      <Link href={`/products/${row.product_id}`} className="font-medium hover:text-primary">{row.title}</Link>
                      <span className="mt-1 block font-mono text-xs text-muted-foreground">{row.sku_code}</span>
                    </td>
                    <td className="px-5 py-3">{row.type_label}</td>
                    <td className="px-5 py-3 tabular-nums">{row.qty > 0 ? `+${row.qty}` : row.qty}</td>
                    <td className="px-5 py-3 tabular-nums">{row.before_on_hand} → {row.after_on_hand}</td>
                    <td className="px-5 py-3 tabular-nums">{row.before_reserved} → {row.after_reserved}</td>
                    <td className="px-5 py-3 text-muted-foreground">{row.remark || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {!data?.items.length ? <p className="p-12 text-center text-sm text-muted-foreground">还没有库存流水</p> : null}
          <Pager page={page} total={data?.total ?? 0} pageSize={data?.page_size ?? 20} onPage={setPage} />
        </>
      )}
    </>
  )
}

function MovementForm({ mode, presetSku, allowed }: { mode: "adjust" | "stocktake"; presetSku: string; allowed: boolean }) {
  const [skuId, setSkuId] = useState(presetSku)
  const [quantity, setQuantity] = useState("")
  const [remark, setRemark] = useState("")
  const [submitting, setSubmitting] = useState(false)
  const isAdjust = mode === "adjust"

  async function onSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!allowed) return
    const target = skuId.trim()
    const identity = /^\d+$/.test(target) ? { sku_id: Number(target) } : { sku_code: target }
    setSubmitting(true)
    const payload = isAdjust
      ? { ...identity, delta: Number(quantity), remark }
      : { ...identity, counted: Number(quantity), remark }
    try {
      const result = await api<{ available: number; on_hand: number; reserved: number }>(
        isAdjust ? "/inventory/adjust" : "/inventory/stocktake",
        { method: "POST", body: JSON.stringify(payload) },
      )
      if (result.code !== 0 || !result.data) {
        toast.error(result.message)
        return
      }
      toast.success(isAdjust ? `已调整，在库 ${result.data.on_hand}，可售 ${result.data.available}` : `已盘点，在库 ${result.data.on_hand}，可售 ${result.data.available}`)
      setQuantity("")
      setRemark("")
    } catch {
      toast.error(isAdjust ? "调整失败" : "盘点失败")
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <form onSubmit={onSubmit} className="max-w-lg space-y-4 p-5">
      {!allowed ? <p className="text-sm text-muted-foreground">{isAdjust ? "当前账号没有库存调整权限。" : "当前账号没有库存盘点权限。"}</p> : null}
      <label className="block text-sm">
        <span className="text-muted-foreground">SKU</span>
        <input required aria-label="SKU" value={skuId} onChange={(event) => setSkuId(event.target.value)} placeholder="SKU ID 或编码" className={cn(inputClass, "mt-1.5 font-mono")} />
      </label>
      <label className="block text-sm">
        <span className="text-muted-foreground">{isAdjust ? "增减数量" : "实盘数量"}</span>
        <input
          required
          aria-label={isAdjust ? "增减数量" : "实盘数量"}
          value={quantity}
          onChange={(event) => setQuantity(event.target.value)}
          inputMode="numeric"
          placeholder={isAdjust ? "正数入库，负数出库" : "仓库实点数"}
          className={cn(inputClass, "mt-1.5 tabular-nums")}
        />
      </label>
      <label className="block text-sm">
        <span className="text-muted-foreground">{isAdjust ? "调整原因" : "盘点说明"}</span>
        <textarea
          required
          aria-label={isAdjust ? "调整原因" : "盘点说明"}
          value={remark}
          onChange={(event) => setRemark(event.target.value)}
          rows={3}
          className="mt-1.5 w-full rounded-md border bg-background px-3 py-2 text-sm"
        />
      </label>
      <Button type="submit" disabled={!allowed || submitting}>{submitting ? "提交中..." : isAdjust ? "确认调整" : "确认盘点"}</Button>
      <p className="text-xs text-muted-foreground">调整和盘点只改本地在库数量，不会自动推送到平台。需要对外更新时，回到总览点同步。</p>
    </form>
  )
}

function AlertsPanel() {
  const [data, setData] = useState<Alerts | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")

  useEffect(() => {
    let cancelled = false
    api<Alerts>("/inventory/alerts")
      .then((result) => {
        if (cancelled) return
        if (result.code !== 0 || !result.data) {
          setError(result.message || "无法加载预警")
          return
        }
        setData(result.data)
      })
      .catch(() => { if (!cancelled) setError("无法加载预警，请检查服务连接。") })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [])

  if (loading) return <p className="p-12 text-center text-sm text-muted-foreground">正在加载...</p>
  if (error) return <p className="p-8 text-center text-sm text-destructive">{error}</p>
  const conflicts = data?.conflicts || []
  const oversell = data?.oversell || []

  return (
    <div className="grid gap-6 p-5 lg:grid-cols-2">
      <div>
        <h2 className="text-sm font-semibold">库存冲突订单</h2>
        <p className="mt-1 text-xs text-muted-foreground">已付款但没能锁住库存。</p>
        {conflicts.length ? (
          <ul className="mt-3 divide-y rounded-lg border">
            {conflicts.map((row) => (
              <li key={row.order_id} className="flex items-center justify-between gap-3 px-3 py-3 text-sm">
                <div>
                  <p className="font-medium">{row.order_no}</p>
                  <p className="text-xs text-muted-foreground">{row.platform} · {row.shop}</p>
                </div>
                <Link href="/orders" className="text-xs text-muted-foreground hover:text-foreground">去订单</Link>
              </li>
            ))}
          </ul>
        ) : <p className="mt-3 text-sm text-muted-foreground">没有库存冲突的订单。</p>}
      </div>
      <div>
        <h2 className="text-sm font-semibold">在售但可售为 0</h2>
        <p className="mt-1 text-xs text-muted-foreground">渠道仍标记在售，本地已经无可售数量。</p>
        {oversell.length ? (
          <ul className="mt-3 divide-y rounded-lg border">
            {oversell.map((row) => (
              <li key={row.listing_id} className="px-3 py-3 text-sm">
                <Link href={`/products/${row.product_id}`} className="font-medium hover:text-primary">{row.title}</Link>
                <p className="mt-1 text-xs text-muted-foreground">{row.platform} · 渠道库存 {row.remote_stock} · 本地可售 {row.available}</p>
              </li>
            ))}
          </ul>
        ) : <p className="mt-3 text-sm text-muted-foreground">在售链接和本地可售数量一致。</p>}
      </div>
    </div>
  )
}
