"use client"

import { useCallback, useEffect, useState } from "react"
import { Loader2, Plus, Search, Truck } from "lucide-react"
import { toast } from "sonner"

import { usePermissions } from "@/components/layout/permissions-context"
import { Button } from "@/components/ui/button"
import { FilterSelect, toolbarFieldClass } from "@/components/ui/filter-select"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { api } from "@/lib/api"
import { cn } from "@/lib/utils"

type SupplierStatus = "active" | "disabled"

type SupplierRow = {
  id: number
  name: string
  contact: string | null
  phone: string | null
  status: SupplierStatus
  status_label: string
  remark: string | null
  order_count: number
  created_at: string | null
  updated_at: string | null
}

type SupplierList = {
  items: SupplierRow[]
  total: number
  page: number
  page_size: number
  summary: { total: number; active: number; disabled: number }
}

type FormState = {
  name: string
  contact: string
  phone: string
  status: SupplierStatus
  remark: string
}

const PAGE_SIZE = 20
const emptyForm: FormState = {
  name: "",
  contact: "",
  phone: "",
  status: "active",
  remark: "",
}
const statusStyles: Record<string, string> = {
  active: "border-emerald-200/80 bg-emerald-50 text-emerald-800 dark:border-emerald-900/50 dark:bg-emerald-950/40 dark:text-emerald-200",
  disabled: "border-muted bg-muted/40 text-muted-foreground",
}

function day(value: string | null) {
  return value?.slice(0, 10) || "—"
}

function StatusBadge({ status }: { status: SupplierStatus }) {
  return (
    <span className={cn("inline-flex items-center rounded-full border px-2 py-0.5 text-xs font-medium", statusStyles[status] ?? statusStyles.disabled)}>
      {status === "active" ? "启用" : "停用"}
    </span>
  )
}

export function SupplierWorkspace() {
  const permissions = usePermissions()
  const canManage = permissions.includes("procurement.update")

  const [query, setQuery] = useState("")
  const [status, setStatus] = useState("all")
  const [page, setPage] = useState(1)
  const [data, setData] = useState<SupplierList | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")
  const [dialogOpen, setDialogOpen] = useState(false)
  const [editing, setEditing] = useState<SupplierRow | null>(null)
  const [saving, setSaving] = useState(false)
  const [form, setForm] = useState<FormState>({ ...emptyForm })

  const load = useCallback(async () => {
    setLoading(true)
    const params = new URLSearchParams({ page: String(page), status })
    if (query.trim()) params.set("q", query.trim())
    try {
      const result = await api<SupplierList>(`/suppliers?${params}`)
      if (result.code !== 0) {
        setError(result.message)
        return
      }
      setData(result.data)
      setError("")
    } catch {
      setError("无法加载供应商，请检查服务连接。")
    } finally {
      setLoading(false)
    }
  }, [page, query, status])

  useEffect(() => {
    const timer = window.setTimeout(() => void load(), query ? 300 : 0)
    return () => window.clearTimeout(timer)
  }, [load, query])

  function resetForm() {
    setEditing(null)
    setForm({ ...emptyForm })
  }

  function openCreate() {
    resetForm()
    setDialogOpen(true)
  }

  function openEdit(row: SupplierRow) {
    setEditing(row)
    setForm({
      name: row.name,
      contact: row.contact ?? "",
      phone: row.phone ?? "",
      status: row.status,
      remark: row.remark ?? "",
    })
    setDialogOpen(true)
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    if (!form.name.trim()) {
      toast.error("请填写供应商名称")
      return
    }
    setSaving(true)
    const body = {
      name: form.name.trim(),
      contact: form.contact.trim() || null,
      phone: form.phone.trim() || null,
      status: form.status,
      remark: form.remark.trim() || null,
    }
    try {
      const result = editing
        ? await api<SupplierRow>(`/suppliers/${editing.id}`, { method: "PUT", body: JSON.stringify(body) })
        : await api<SupplierRow>("/suppliers", { method: "POST", body: JSON.stringify(body) })
      if (result.code !== 0) {
        toast.error(result.message || "保存失败")
        return
      }
      toast.success(editing ? "供应商已更新" : "供应商已创建")
      setDialogOpen(false)
      resetForm()
      if (editing) {
        await load()
      } else if (page === 1) {
        await load()
      } else {
        setPage(1)
      }
    } catch {
      toast.error("保存失败，请检查网络连接")
    } finally {
      setSaving(false)
    }
  }

  const summary = data?.summary
  const metrics = [
    { label: "供应商总数", value: summary ? String(summary.total) : "—" },
    { label: "已启用", value: summary ? String(summary.active) : "—" },
    { label: "已停用", value: summary ? String(summary.disabled) : "—" },
  ]

  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-3">
        {metrics.map((metric) => (
          <div key={metric.label} className="rounded-lg border bg-card p-4">
            <p className="text-xs text-muted-foreground">{metric.label}</p>
            <p className="mt-3 text-2xl font-semibold tabular-nums">{metric.value}</p>
          </div>
        ))}
      </div>

      <section className="overflow-hidden rounded-xl border bg-card shadow-xs">
        <div className="flex flex-wrap items-start justify-between gap-3 border-b p-5">
          <div>
            <h1 className="text-xl font-semibold tracking-tight">供应商</h1>
            {/* <p className="mt-1 text-sm text-muted-foreground">维护采购供应商档案；采购单选择供应商后自动带出联系人。停用后不再出现在新建采购单中。</p> */}
          </div>
          {canManage ? (
            <Button type="button" className="gap-2" onClick={openCreate}>
              <Plus className="size-4" />
              新建供应商
            </Button>
          ) : null}
        </div>

        <div className="flex flex-wrap items-center gap-2 border-b p-4">
          <div className="relative min-w-48 flex-1 sm:max-w-sm">
            <Search className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
            <input
              aria-label="搜索供应商"
              value={query}
              onChange={(event) => { setQuery(event.target.value); setPage(1) }}
              placeholder="搜索供应商名称、联系人或电话..."
              className={cn(toolbarFieldClass, "w-full pr-3 pl-9")}
            />
          </div>
          <FilterSelect
            label="供应商状态"
            value={status}
            onValueChange={(value) => { setStatus(value); setPage(1) }}
            options={[
              { value: "all", label: "全部状态", dot: "neutral" },
              { value: "active", label: "启用", dot: "success" },
              { value: "disabled", label: "停用", dot: "muted" },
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
            <div className="overflow-x-auto">
              <table className="w-full min-w-[880px] text-left text-sm">
                <thead className="border-b bg-muted/35 text-xs text-muted-foreground">
                  <tr>
                    <th className="px-5 py-3 font-medium">供应商</th>
                    <th className="px-5 py-3 font-medium">联系人</th>
                    <th className="px-5 py-3 font-medium">联系电话</th>
                    <th className="px-5 py-3 text-right font-medium">关联采购单</th>
                    <th className="px-5 py-3 font-medium">状态</th>
                    <th className="px-5 py-3 font-medium">更新时间</th>
                    <th className="px-5 py-3 font-medium">操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {data?.items.map((row) => (
                    <tr key={row.id} className="hover:bg-muted/20">
                      <td className="px-5 py-3">
                        <span className="flex items-center gap-2 font-medium">
                          <Truck className="size-4 shrink-0 text-muted-foreground" />
                          {row.name}
                        </span>
                        {row.remark ? <span className="mt-1 block text-xs text-muted-foreground">{row.remark}</span> : null}
                      </td>
                      <td className="px-5 py-3 text-muted-foreground">{row.contact || "—"}</td>
                      <td className="px-5 py-3 font-mono text-xs text-muted-foreground">{row.phone || "—"}</td>
                      <td className="px-5 py-3 text-right tabular-nums">{row.order_count}</td>
                      <td className="px-5 py-3"><StatusBadge status={row.status} /></td>
                      <td className="px-5 py-3 text-muted-foreground">{day(row.updated_at)}</td>
                      <td className="px-5 py-3">
                        {canManage ? (
                          <Button type="button" size="sm" variant="outline" onClick={() => openEdit(row)}>编辑</Button>
                        ) : (
                          <span className="text-muted-foreground">—</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {!data?.items.length ? (
              <div className="flex min-h-48 flex-col items-center justify-center text-center">
                <Truck className="size-6 text-muted-foreground" />
                <p className="mt-3 text-sm text-muted-foreground">暂无匹配供应商</p>
                {canManage ? (
                  <Button type="button" variant="outline" size="sm" className="mt-4" onClick={openCreate}>新建供应商</Button>
                ) : null}
              </div>
            ) : null}
            {(data?.total ?? 0) > PAGE_SIZE ? (
              <div className="flex items-center justify-end gap-3 border-t px-5 py-3 text-sm">
                <span className="text-muted-foreground">共 {data?.total} 个</span>
                <button type="button" disabled={page <= 1} onClick={() => setPage(page - 1)} className="rounded border px-3 py-1 disabled:opacity-40">上一页</button>
                <span>{page}</span>
                <button type="button" disabled={page * PAGE_SIZE >= (data?.total ?? 0)} onClick={() => setPage(page + 1)} className="rounded border px-3 py-1 disabled:opacity-40">下一页</button>
              </div>
            ) : null}
          </>
        )}
      </section>

      <Dialog open={dialogOpen} onOpenChange={(open) => { setDialogOpen(open); if (!open) resetForm() }}>
        <DialogContent className="gap-0 p-0">
          <DialogHeader className="border-b p-5 pr-10 pb-4">
            <DialogTitle>{editing ? "编辑供应商" : "新建供应商"}</DialogTitle>
            <DialogDescription>
              {editing ? "停用后该供应商不再出现在新建采购单中，历史采购单不受影响。" : "录入供应商名称与联系人，采购单登记时可直接选择。"}
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={submit} className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto p-5">
            <div className="space-y-2">
              <Label htmlFor="supplier-name">供应商名称</Label>
              <Input id="supplier-name" value={form.name} onChange={(event) => setForm((current) => ({ ...current, name: event.target.value }))} placeholder="例如 某某贸易有限公司" autoFocus />
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-2">
                <Label htmlFor="supplier-contact">联系人（可选）</Label>
                <Input id="supplier-contact" value={form.contact} onChange={(event) => setForm((current) => ({ ...current, contact: event.target.value }))} placeholder="姓名" />
              </div>
              <div className="space-y-2">
                <Label htmlFor="supplier-phone">联系电话（可选）</Label>
                <Input id="supplier-phone" value={form.phone} onChange={(event) => setForm((current) => ({ ...current, phone: event.target.value }))} placeholder="电话或手机号" />
              </div>
            </div>

            <div className="space-y-2">
              <Label htmlFor="supplier-status">状态</Label>
              <FilterSelect
                id="supplier-status"
                label="状态"
                value={form.status}
                highlight={false}
                onValueChange={(value) => setForm((current) => ({ ...current, status: value as SupplierStatus }))}
                className="w-full"
                options={[
                  { value: "active", label: "启用", dot: "success" },
                  { value: "disabled", label: "停用", dot: "muted" },
                ]}
              />
            </div>

            <div className="space-y-2">
              <Label htmlFor="supplier-remark">备注（可选）</Label>
              <textarea
                id="supplier-remark"
                value={form.remark}
                onChange={(event) => setForm((current) => ({ ...current, remark: event.target.value }))}
                placeholder="结算方式、主营品类等..."
                className="min-h-20 w-full rounded-md border bg-background px-3 py-2 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
              />
            </div>

            <div className="mt-auto flex gap-2 border-t pt-4">
              <Button type="button" variant="outline" className="flex-1" onClick={() => setDialogOpen(false)} disabled={saving}>取消</Button>
              <Button type="submit" className="flex-1" disabled={saving}>
                {saving ? <Loader2 className="size-4 animate-spin" /> : editing ? "保存修改" : "创建供应商"}
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  )
}
