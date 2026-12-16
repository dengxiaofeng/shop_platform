"use client"

import { useCallback, useEffect, useState } from "react"
import {
  Clock,
  History,
  Pencil,
  Plus,
  RefreshCw,
  ScrollText,
  Trash2,
  Zap,
} from "lucide-react"
import { toast } from "sonner"

import { useConfirm } from "@/components/layout/confirm-provider"
import { usePermissions } from "@/components/layout/permissions-context"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { FilterSelect, toolbarFieldClass } from "@/components/ui/filter-select"
import { Label } from "@/components/ui/label"
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet"
import { api } from "@/lib/api"
import { parseServerTime } from "@/lib/datetime"
import { cn } from "@/lib/utils"

type TaskParam = { key: string; label: string; type: string; placeholder?: string }
type TaskDefinition = { key: string; label: string; group: string; description: string; params: TaskParam[] }
type JobRow = {
  id: number
  name: string
  job_group: string
  task_key: string
  task_label: string
  parameters: Record<string, string | number>
  cron_expression: string
  misfire_policy: string
  concurrent: number
  status: "running" | "paused"
  remark: string | null
  last_run_at: string | null
  next_run_at: string | null
  last_status: string | null
  created_at: string | null
  updated_at: string | null
}
type JobList = { items: JobRow[]; total: number; page: number; page_size: number }
type LogRow = {
  id: number
  scheduled_job_id: number | null
  job_name: string
  job_group: string
  task_key: string
  trigger_type: string
  trigger_label: string
  status: "running" | "succeeded" | "failed" | "skipped"
  message: string | null
  error: string | null
  started_at: string | null
  finished_at: string | null
  duration_ms: number | null
  created_at: string | null
}
type LogList = { items: LogRow[]; total: number; page: number; page_size: number }
type Meta = {
  tasks: TaskDefinition[]
  groups: string[]
  misfire_policies: { value: string; label: string }[]
  cron_presets: { label: string; value: string }[]
  summary: { total: number; active: number; paused: number; today_runs: number; today_failed: number }
}

const logStatusMeta: Record<string, { label: string; variant: "default" | "secondary" | "destructive" | "outline" }> = {
  running: { label: "执行中", variant: "secondary" },
  succeeded: { label: "成功", variant: "default" },
  failed: { label: "失败", variant: "destructive" },
  skipped: { label: "已跳过", variant: "outline" },
}

const misfireLabels: Record<string, string> = {
  immediate: "错过后补执行",
  skip: "错过后跳过",
}

function pad(value: number) {
  return String(value).padStart(2, "0")
}

function formatTime(value: string | null, withSeconds = false) {
  if (!value) return "—"
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  const clock = `${pad(date.getHours())}:${pad(date.getMinutes())}${withSeconds ? `:${pad(date.getSeconds())}` : ""}`
  return `${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${clock}`
}

function formatDuration(ms: number | null) {
  if (ms === null || ms === undefined) return "—"
  if (ms < 1000) return `${ms} ms`
  return `${(ms / 1000).toFixed(1)} s`
}

export function TasksWorkspace({ pathname }: { pathname: string }) {
  return (
    <div className="space-y-4">
      {pathname === "/tasks/failed" ? <FailedJobsPanel /> : pathname === "/tasks/logs" ? <ScheduleLogsPanel /> : <ScheduledJobsPanel />}
    </div>
  )
}

type FailedJob = {
  id: number
  type: string
  platform: string | null
  error: string | null
  failed_at: string
  retry: { platform_code: string; account_id: number; since: string } | null
}
type FailedJobList = { items: FailedJob[]; total: number; page: number; page_size: number; types: string[] }

const failedJobTypeLabels: Record<string, string> = {
  order_sync: "订单同步",
  recognition: "商品识别",
  collection: "商品采集",
}
const failedJobPlatformLabels: Record<string, string> = {
  wechat_mp: "微信小程序",
  fen95: "95分",
  ebay: "eBay",
}
const failedJobTime = new Intl.DateTimeFormat("zh-CN", { dateStyle: "short", timeStyle: "short" })

function FailedJobsPanel() {
  const permissions = usePermissions()
  const [data, setData] = useState<FailedJobList | null>(null)
  const [type, setType] = useState("")
  const [page, setPage] = useState(1)
  const [refresh, setRefresh] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")
  const [retrying, setRetrying] = useState<number | null>(null)
  const [submitted, setSubmitted] = useState<number[]>([])

  useEffect(() => {
    const controller = new AbortController()
    const params = new URLSearchParams({ page: String(page) })
    if (type) params.set("type", type)
    void api<FailedJobList>(`/tasks/failed?${params}`, { signal: controller.signal })
      .then((result) => {
        if (controller.signal.aborted) return
        if (result.code !== 0 || !result.data) {
          setError(result.message || "无法加载失败任务")
          return
        }
        setData(result.data)
        setError("")
      })
      .catch(() => {
        if (!controller.signal.aborted) setError("无法加载失败任务，请重试。")
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false)
      })
    return () => controller.abort()
  }, [page, type, refresh])

  async function retry(job: FailedJob) {
    if (!job.retry || retrying !== null || submitted.includes(job.id)) return
    setRetrying(job.id)
    try {
      const result = await api<{ job_id: number; mode: string; stats?: { status: string } }>("/orders/sync", {
        method: "POST",
        body: JSON.stringify(job.retry),
      })
      if (result.code !== 0 || !result.data) {
        toast.error(result.message || "无法重新同步订单")
        return
      }
      if (result.data.mode === "inline") {
        if (result.data.stats?.status !== "succeeded") {
          toast.error("订单同步已执行，部分订单处理失败")
          return
        }
        toast.success(`订单同步完成，任务 #${result.data.job_id}`)
      } else {
        toast.success(`已提交订单同步，任务 #${result.data.job_id}`)
      }
      setSubmitted((current) => [...current, job.id])
    } catch {
      toast.error("无法重新同步订单，请检查服务连接。")
    } finally {
      setRetrying(null)
    }
  }

  const types = [...new Set([...(data?.types ?? []), ...(type ? [type] : [])])]
  const canSync = permissions.includes("menu.orders")
  return (
    <section className="min-w-0 overflow-hidden rounded-xl border bg-card shadow-xs" aria-labelledby="failed-jobs-title" aria-busy={loading}>
      <header className="flex flex-wrap items-center justify-between gap-3 border-b px-5 py-4">
        <h1 id="failed-jobs-title" className="text-base font-semibold">失败任务</h1>
        <div className="flex flex-wrap items-center gap-2">
          <FilterSelect label="任务类型" value={type} options={[
            { value: "", label: "全部类型" },
            ...types.map((value) => ({ value, label: failedJobTypeLabels[value] ?? value })),
          ]} onValueChange={(value) => { setType(value); setPage(1); setLoading(true) }} />
          <Button type="button" variant="outline" size="sm" disabled={loading} onClick={() => { setLoading(true); setRefresh((current) => current + 1) }}>
            <RefreshCw className={cn("size-3.5", loading && "motion-safe:animate-spin")} />刷新
          </Button>
        </div>
      </header>
      {loading ? <p role="status" className="p-8 text-center text-sm text-muted-foreground">正在加载失败任务…</p>
        : error ? <p role="alert" className="p-8 text-center text-sm text-destructive">{error}</p>
        : !data?.items.length ? <p className="p-8 text-center text-sm text-muted-foreground">{type ? "该类型暂无失败任务" : "暂无失败任务"}</p>
        : <>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[620px] text-left text-sm">
              <thead className="border-b bg-muted/35 text-xs text-muted-foreground">
                <tr>
                  <th scope="col" className="w-24 px-5 py-3 font-medium">任务编号</th>
                  <th scope="col" className="w-40 px-5 py-3 font-medium">类型 / 平台</th>
                  <th scope="col" className="px-5 py-3 font-medium">失败原因</th>
                  <th scope="col" className="w-40 px-5 py-3 font-medium">失败时间</th>
                  {canSync && <th scope="col" className="w-32 px-5 py-3 font-medium">操作</th>}
                </tr>
              </thead>
              <tbody className="divide-y">
                {data.items.map((job) => {
                  const failedAt = parseServerTime(job.failed_at)
                  const wasSubmitted = submitted.includes(job.id)
                  return (
                    <tr key={job.id} className="align-top hover:bg-muted/20">
                      <td className="px-5 py-3 font-mono text-xs">#{job.id}</td>
                      <td className="px-5 py-3">
                        <span className="font-medium">{failedJobTypeLabels[job.type] ?? job.type}</span>
                        {job.platform && <span className="mt-1 block text-xs text-muted-foreground">{failedJobPlatformLabels[job.platform] ?? job.platform}</span>}
                      </td>
                      <td className="whitespace-pre-wrap wrap-anywhere px-5 py-3 text-muted-foreground">{job.error || "未记录失败原因"}</td>
                      <td className="px-5 py-3 text-xs whitespace-nowrap text-muted-foreground">
                        <time dateTime={failedAt?.toISOString()}>{failedAt ? failedJobTime.format(failedAt) : "—"}</time>
                      </td>
                      {canSync && <td className="px-5 py-3 text-xs text-muted-foreground">
                        {job.retry ? <Button type="button" variant="outline" size="xs" disabled={retrying !== null || wasSubmitted} onClick={() => void retry(job)}>
                          {retrying === job.id ? "提交中…" : wasSubmitted ? "已提交" : "重新同步"}
                        </Button> : "—"}
                      </td>}
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          <Pager page={data.page} pageSize={data.page_size} total={data.total} onPage={(value) => { setPage(value); setLoading(true) }} />
        </>}
    </section>
  )
}

function SummaryCard({ label, value, hint }: { label: string; value: string | number; hint: string }) {
  return (
    <div className="rounded-xl border bg-card px-4 py-3 shadow-xs">
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className="mt-1.5 text-2xl font-semibold tabular-nums">{value}</p>
      <p className="mt-1 text-xs text-muted-foreground">{hint}</p>
    </div>
  )
}

function Pager({
  page,
  pageSize,
  total,
  onPage,
}: {
  page: number
  pageSize: number
  total: number
  onPage: (page: number) => void
}) {
  const pages = Math.max(1, Math.ceil(total / Math.max(pageSize, 1)))
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 border-t px-5 py-3 text-xs text-muted-foreground">
      <span>共 {total} 条</span>
      <div className="flex items-center gap-2">
        <Button type="button" variant="outline" size="xs" disabled={page <= 1} onClick={() => onPage(page - 1)}>
          上一页
        </Button>
        <span className="tabular-nums">
          第 {page} / {pages} 页
        </span>
        <Button type="button" variant="outline" size="xs" disabled={page >= pages} onClick={() => onPage(page + 1)}>
          下一页
        </Button>
      </div>
    </div>
  )
}

function ScheduledJobsPanel() {
  const confirm = useConfirm()
  const [meta, setMeta] = useState<Meta | null>(null)
  const [data, setData] = useState<JobList | null>(null)
  const [query, setQuery] = useState("")
  const [status, setStatus] = useState("")
  const [page, setPage] = useState(1)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")
  const [busyId, setBusyId] = useState<number | null>(null)
  const [formOpen, setFormOpen] = useState(false)
  const [editing, setEditing] = useState<JobRow | null>(null)
  const [logsJob, setLogsJob] = useState<JobRow | null>(null)

  const loadMeta = useCallback(() => {
    return api<Meta>("/tasks/meta")
      .then((result) => {
        if (result.code === 0 && result.data) setMeta(result.data)
      })
      .catch(() => {})
  }, [])

  const load = useCallback(() => {
    setLoading(true)
    const params = new URLSearchParams({ page: String(page) })
    if (query.trim()) params.set("q", query.trim())
    if (status) params.set("status", status)
    return api<JobList>(`/tasks/scheduled?${params}`)
      .then((result) => {
        if (result.code !== 0 || !result.data) {
          setError(result.message || "无法加载定时任务")
          return
        }
        setData(result.data)
        setError("")
      })
      .catch(() => setError("无法加载定时任务，请检查服务连接。"))
      .finally(() => setLoading(false))
  }, [page, query, status])

  useEffect(() => {
    const timer = window.setTimeout(() => void load(), query ? 300 : 0)
    return () => window.clearTimeout(timer)
  }, [load, query])

  useEffect(() => {
    void loadMeta()
  }, [loadMeta])

  const refresh = useCallback(() => {
    void load()
    void loadMeta()
  }, [load, loadMeta])

  function openCreate() {
    setEditing(null)
    setFormOpen(true)
  }

  function openEdit(job: JobRow) {
    if (!meta) {
      toast.error("任务元数据尚未加载，请稍后重试")
      return
    }
    setEditing(job)
    setFormOpen(true)
  }

  async function toggle(job: JobRow) {
    setBusyId(job.id)
    const next = job.status === "running" ? "paused" : "running"
    try {
      const result = await api<JobRow>(`/tasks/scheduled/${job.id}/status`, {
        method: "POST",
        body: JSON.stringify({ status: next }),
      })
      if (result.code !== 0) {
        toast.error(result.message)
        return
      }
      toast.success(next === "running" ? "已恢复调度" : "已暂停调度")
      refresh()
    } catch {
      toast.error("操作失败，请检查服务连接")
    } finally {
      setBusyId(null)
    }
  }

  async function runNow(job: JobRow) {
    setBusyId(job.id)
    try {
      const result = await api<{ log: LogRow }>(`/tasks/scheduled/${job.id}/run`, { method: "POST" })
      if (result.code !== 0) {
        toast.error(result.message)
        return
      }
      toast.success(result.message || "已提交执行")
      refresh()
    } catch {
      toast.error("触发失败，请检查服务连接")
    } finally {
      setBusyId(null)
    }
  }

  async function remove(job: JobRow) {
    const confirmed = await confirm({
      title: "删除定时任务",
      description: `确定删除定时任务「${job.name}」？执行日志会保留。`,
      confirmText: "删除",
      destructive: true,
    })
    if (!confirmed) return
    setBusyId(job.id)
    try {
      const result = await api<{ id: number }>(`/tasks/scheduled/${job.id}`, { method: "DELETE" })
      if (result.code !== 0) {
        toast.error(result.message)
        return
      }
      toast.success("任务已删除")
      refresh()
    } catch {
      toast.error("删除失败，请检查服务连接")
    } finally {
      setBusyId(null)
    }
  }

  const summary = meta?.summary
  const filtered = Boolean(query || status)

  return (
    <>
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <SummaryCard label="任务总数" value={summary?.total ?? "—"} hint={`运行中 ${summary?.active ?? 0} · 已暂停 ${summary?.paused ?? 0}`} />
        <SummaryCard label="今日执行" value={summary?.today_runs ?? "—"} hint="含定时与手动触发" />
        <SummaryCard label="今日失败" value={summary?.today_failed ?? "—"} hint="失败原因见调度日志" />
        <SummaryCard label="调度扫描" value="30s" hint="beat 每 30 秒检查一次 cron" />
      </div>

      <section className="overflow-hidden rounded-xl border bg-card shadow-xs">
        <div className="flex flex-wrap items-center gap-2 border-b p-4">
          <input
            aria-label="搜索定时任务"
            value={query}
            onChange={(event) => {
              setQuery(event.target.value)
              setPage(1)
            }}
            placeholder="任务名称、调用目标或备注"
            className={cn(toolbarFieldClass, "min-w-48 flex-1 px-3 sm:max-w-xs")}
          />
          <FilterSelect
            label="任务状态"
            value={status}
            onValueChange={(value) => {
              setStatus(value)
              setPage(1)
            }}
            options={[
              { value: "", label: "全部状态", dot: "neutral" },
              { value: "running", label: "运行中", dot: "success" },
              { value: "paused", label: "已暂停", dot: "warning" },
            ]}
          />
          <Button type="button" variant="outline" size="sm" className="gap-1.5" onClick={refresh}>
            <RefreshCw className="size-3.5" />
            刷新
          </Button>
          <Button type="button" className="ml-auto gap-1.5" onClick={openCreate} disabled={!meta}>
            <Plus className="size-4" />
            新建任务
          </Button>
        </div>

        {error ? (
          <p className="p-8 text-center text-sm text-destructive">{error}</p>
        ) : loading && !data ? (
          <p className="p-12 text-center text-sm text-muted-foreground">正在加载…</p>
        ) : !data?.items.length ? (
          <div className="px-6 py-16 text-center">
            <p className="text-sm font-medium">{filtered ? "没有符合条件的定时任务" : "还没有定时任务"}</p>
            <p className="mx-auto mt-2 max-w-sm text-sm leading-6 text-muted-foreground">
              {filtered ? "换一个关键词或状态后再查。" : "按 cron 配置调度，支持暂停恢复、立即执行和执行日志。"}
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[1080px] text-left text-sm">
              <thead className="border-b bg-muted/35 text-xs text-muted-foreground">
                <tr>
                  {["任务", "调用目标", "调度规则", "执行策略", "状态", "最近执行", "操作"].map((name) => (
                    <th key={name} className="px-5 py-3 font-medium">
                      {name}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y">
                {data.items.map((job) => {
                  const last = job.last_status ? logStatusMeta[job.last_status] : null
                  return (
                    <tr key={job.id} className={cn("align-top", job.status === "paused" && "opacity-80")}>
                      <td className="px-5 py-3">
                        <p className="font-medium">{job.name}</p>
                        <p className="mt-0.5 text-xs text-muted-foreground">
                          {job.job_group}
                          {job.remark ? ` · ${job.remark}` : ""}
                        </p>
                      </td>
                      <td className="px-5 py-3">
                        <p>{job.task_label}</p>
                        <p className="mt-0.5 font-mono text-[11px] text-muted-foreground">{job.task_key}</p>
                      </td>
                      <td className="px-5 py-3">
                        <p className="font-mono text-xs">{job.cron_expression}</p>
                        <p className="mt-1 text-xs text-muted-foreground">下次 {formatTime(job.next_run_at)}</p>
                      </td>
                      <td className="px-5 py-3">
                        <p className="text-xs">{job.concurrent ? "禁止并发" : "允许并发"}</p>
                        <p className="mt-1 text-xs text-muted-foreground">{misfireLabels[job.misfire_policy] || job.misfire_policy}</p>
                      </td>
                      <td className="px-5 py-3">
                        <button
                          type="button"
                          onClick={() => void toggle(job)}
                          disabled={busyId === job.id}
                          title={job.status === "running" ? "点击暂停调度" : "点击恢复调度"}
                          className={cn(
                            "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium transition-colors disabled:opacity-50",
                            job.status === "running"
                              ? "border-emerald-600/25 bg-emerald-600/10 text-emerald-700 dark:text-emerald-400"
                              : "border-border bg-muted/50 text-muted-foreground"
                          )}
                        >
                          <span className={cn("size-1.5 rounded-full", job.status === "running" ? "bg-emerald-600" : "bg-muted-foreground")} aria-hidden />
                          {job.status === "running" ? "运行中" : "已暂停"}
                        </button>
                      </td>
                      <td className="px-5 py-3">
                        <div className="flex items-center gap-2">
                          {last ? <Badge variant={last.variant}>{last.label}</Badge> : <span className="text-xs text-muted-foreground">尚未执行</span>}
                          <span className="text-xs text-muted-foreground">{formatTime(job.last_run_at)}</span>
                        </div>
                      </td>
                      <td className="px-5 py-3">
                        <div className="flex items-center gap-1">
                          <Button type="button" variant="outline" size="xs" className="gap-1" disabled={busyId === job.id} onClick={() => void runNow(job)}>
                            <Zap className="size-3" />
                            执行一次
                          </Button>
                          <Button type="button" variant="ghost" size="icon-sm" title="执行日志" onClick={() => setLogsJob(job)}>
                            <ScrollText className="size-3.5" />
                          </Button>
                          <Button type="button" variant="ghost" size="icon-sm" title="编辑任务" onClick={() => openEdit(job)}>
                            <Pencil className="size-3.5" />
                          </Button>
                          <Button
                            type="button"
                            variant="ghost"
                            size="icon-sm"
                            title="删除任务"
                            className="text-destructive hover:text-destructive"
                            disabled={busyId === job.id}
                            onClick={() => void remove(job)}
                          >
                            <Trash2 className="size-3.5" />
                          </Button>
                        </div>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}

        {data && data.total > 0 ? (
          <Pager page={page} pageSize={data.page_size} total={data.total} onPage={setPage} />
        ) : null}
      </section>

      {formOpen && meta ? (
        <JobFormSheet
          key={editing?.id ?? "new"}
          open
          onOpenChange={setFormOpen}
          meta={meta}
          editing={editing}
          onSaved={refresh}
        />
      ) : null}
      {logsJob ? (
        <JobLogsSheet
          key={logsJob.id}
          job={logsJob}
          open
          onOpenChange={(next) => !next && setLogsJob(null)}
        />
      ) : null}
    </>
  )
}

type JobFormState = {
  name: string
  job_group: string
  task_key: string
  cron_expression: string
  misfire_policy: string
  concurrent: boolean
  status: "running" | "paused"
  remark: string
  parameters: Record<string, string>
}

function buildJobForm(editing: JobRow | null, meta: Meta | null): JobFormState {
  if (editing) {
    return {
      name: editing.name,
      job_group: editing.job_group,
      task_key: editing.task_key,
      cron_expression: editing.cron_expression,
      misfire_policy: editing.misfire_policy,
      concurrent: editing.concurrent === 1,
      status: editing.status,
      remark: editing.remark || "",
      parameters: Object.fromEntries(
        Object.entries(editing.parameters || {}).map(([key, value]) => [key, String(value)])
      ),
    }
  }
  const first = meta?.tasks[0]
  return {
    name: "",
    job_group: first?.group || "",
    task_key: first?.key || "",
    cron_expression: "*/5 * * * *",
    misfire_policy: "immediate",
    concurrent: true,
    status: "running",
    remark: "",
    parameters: {},
  }
}

function JobFormSheet({
  open,
  onOpenChange,
  meta,
  editing,
  onSaved,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  meta: Meta | null
  editing: JobRow | null
  onSaved: () => void
}) {
  const [form, setForm] = useState<JobFormState>(() => buildJobForm(editing, meta))
  const [saving, setSaving] = useState(false)

  const selectedTask = meta?.tasks.find((task) => task.key === form.task_key) || null

  function patch(next: Partial<JobFormState>) {
    setForm((current) => ({ ...current, ...next }))
  }

  function changeTask(taskKey: string) {
    const task = meta?.tasks.find((item) => item.key === taskKey)
    patch({ task_key: taskKey, job_group: task?.group || form.job_group, parameters: {} })
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    if (!form.name.trim()) {
      toast.error("请填写任务名称")
      return
    }
    if (!form.task_key) {
      toast.error("请选择调用目标")
      return
    }
    setSaving(true)
    const payload = {
      name: form.name.trim(),
      job_group: form.job_group.trim(),
      task_key: form.task_key,
      cron_expression: form.cron_expression.trim(),
      misfire_policy: form.misfire_policy,
      concurrent: form.concurrent ? 1 : 0,
      status: form.status,
      remark: form.remark.trim(),
      parameters: Object.fromEntries(
        Object.entries(form.parameters).filter(([, value]) => String(value).trim() !== "")
      ),
    }
    try {
      const result = editing
        ? await api<JobRow>(`/tasks/scheduled/${editing.id}`, { method: "PUT", body: JSON.stringify(payload) })
        : await api<JobRow>("/tasks/scheduled", { method: "POST", body: JSON.stringify(payload) })
      if (result.code !== 0) {
        toast.error(result.message)
        return
      }
      toast.success(editing ? "任务已保存" : "任务已创建")
      onOpenChange(false)
      onSaved()
    } catch {
      toast.error("保存失败，请检查服务连接")
    } finally {
      setSaving(false)
    }
  }

  const fieldClass = cn(toolbarFieldClass, "w-full px-3")
  const mutedClass = "text-xs leading-5 text-muted-foreground"

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-xl">
        <SheetHeader>
          <SheetTitle>{editing ? "编辑定时任务" : "新建定时任务"}</SheetTitle>
          {/* <SheetDescription>
            参考 mars-admin 的调度模型：cron 表达式、暂停恢复、立即执行与执行日志。
          </SheetDescription> */}
        </SheetHeader>
        <form className="flex flex-1 flex-col gap-4 p-4 pt-0" onSubmit={submit}>
          <div className="grid gap-2">
            <Label htmlFor="job-name">任务名称</Label>
            <input
              id="job-name"
              value={form.name}
              onChange={(event) => patch({ name: event.target.value })}
              placeholder="例如：小程序订单同步（每 5 分钟）"
              className={fieldClass}
            />
          </div>

          <div className="grid gap-2">
            <Label htmlFor="job-task">调用目标</Label>
            <FilterSelect
              id="job-task"
              label="调用目标"
              value={form.task_key}
              highlight={false}
              disabled={!meta}
              onValueChange={changeTask}
              className="w-full"
              options={
                meta
                  ? meta.tasks.map((task) => ({ value: task.key, label: `${task.label}（${task.key}）` }))
                  : [{ value: form.task_key, label: "正在加载…" }]
              }
            />
            {selectedTask ? <p className={mutedClass}>{selectedTask.description}</p> : null}
          </div>

          <div className="grid gap-2 sm:grid-cols-2">
            <div className="grid gap-2">
              <Label htmlFor="job-group">任务分组</Label>
              <input
                id="job-group"
                value={form.job_group}
                onChange={(event) => patch({ job_group: event.target.value })}
                placeholder="例如：订单同步"
                className={fieldClass}
              />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="job-status">状态</Label>
              <FilterSelect
                id="job-status"
                label="状态"
                value={form.status}
                highlight={false}
                onValueChange={(value) => patch({ status: value as "running" | "paused" })}
                className="w-full"
                options={[
                  { value: "running", label: "运行中", dot: "success" },
                  { value: "paused", label: "已暂停", dot: "warning" },
                ]}
              />
            </div>
          </div>

          <div className="grid gap-2">
            <Label htmlFor="job-cron">cron 表达式</Label>
            <input
              id="job-cron"
              value={form.cron_expression}
              onChange={(event) => patch({ cron_expression: event.target.value })}
              placeholder="*/5 * * * *"
              className={cn(fieldClass, "font-mono")}
            />
            <div className="flex flex-wrap gap-1.5">
              {meta?.cron_presets.map((preset) => (
                <Button
                  key={preset.value}
                  type="button"
                  size="xs"
                  variant={form.cron_expression === preset.value ? "secondary" : "outline"}
                  onClick={() => patch({ cron_expression: preset.value })}
                >
                  {preset.label}
                </Button>
              ))}
            </div>
            <p className={mutedClass}>5 段：分 时 日 月 周；也支持 6 段（秒在前）。服务器按 Asia/Shanghai 时间计算。</p>
          </div>

          <div className="grid gap-2 sm:grid-cols-2">
            <div className="grid gap-2">
              <Label htmlFor="job-misfire">错过策略</Label>
              <FilterSelect
                id="job-misfire"
                label="错过策略"
                value={form.misfire_policy}
                highlight={false}
                onValueChange={(value) => patch({ misfire_policy: value })}
                className="w-full"
                options={(meta?.misfire_policies ?? []).map((item) => ({ value: item.value, label: item.label }))}
              />
            </div>
            <div className="flex items-end pb-1">
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={form.concurrent}
                  onChange={(event) => patch({ concurrent: event.target.checked })}
                  className="size-4 rounded border"
                />
                禁止并发执行
              </label>
            </div>
          </div>

          {selectedTask && selectedTask.params.length > 0 ? (
            <div className="grid gap-3 rounded-lg border bg-muted/20 p-3">
              <p className="text-xs font-medium text-muted-foreground">任务参数（留空使用默认）</p>
              {selectedTask.params.map((param) => (
                <div key={param.key} className="grid gap-2">
                  <Label htmlFor={`param-${param.key}`}>{param.label}</Label>
                  <input
                    id={`param-${param.key}`}
                    type={param.type === "number" ? "number" : "text"}
                    value={form.parameters[param.key] ?? ""}
                    onChange={(event) =>
                      patch({ parameters: { ...form.parameters, [param.key]: event.target.value } })
                    }
                    placeholder={param.placeholder || ""}
                    className={fieldClass}
                  />
                </div>
              ))}
            </div>
          ) : null}

          <div className="grid gap-2">
            <Label htmlFor="job-remark">备注</Label>
            <textarea
              id="job-remark"
              value={form.remark}
              onChange={(event) => patch({ remark: event.target.value })}
              placeholder="说明这个任务的用途、影响范围或值班要求"
              rows={3}
              className="w-full rounded-md border bg-background px-3 py-2 text-sm"
            />
          </div>

          <SheetFooter className="px-0">
            <Button type="submit" disabled={saving}>
              {saving ? "正在保存…" : editing ? "保存修改" : "创建任务"}
            </Button>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              取消
            </Button>
          </SheetFooter>
        </form>
      </SheetContent>
    </Sheet>
  )
}

function JobLogsSheet({
  job,
  open,
  onOpenChange,
}: {
  job: JobRow | null
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const [data, setData] = useState<LogList | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState("")

  const load = useCallback(() => {
    if (!job) return Promise.resolve()
    setLoading(true)
    return api<LogList>(`/tasks/logs?job_id=${job.id}&page_size=50`)
      .then((result) => {
        if (result.code !== 0 || !result.data) {
          setError(result.message || "无法加载执行日志")
          return
        }
        setData(result.data)
        setError("")
      })
      .catch((err) =>
        setError(err instanceof Error ? err.message : "无法加载执行日志，请检查服务连接。"),
      )
      .finally(() => setLoading(false))
  }, [job])

  useEffect(() => {
    if (!open) return
    const timer = window.setTimeout(() => void load(), 0)
    return () => window.clearTimeout(timer)
  }, [load, open])

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-xl">
        <SheetHeader>
          <SheetTitle>执行日志</SheetTitle>
          <SheetDescription>{job ? `${job.name} · ${job.cron_expression}` : ""}</SheetDescription>
        </SheetHeader>
        <div className="flex items-center justify-between px-4">
          <span className="text-xs text-muted-foreground">{data ? `最近 ${data.items.length} 条` : ""}</span>
          <Button type="button" variant="outline" size="xs" className="gap-1" onClick={() => void load()}>
            <RefreshCw className="size-3" />
            刷新
          </Button>
        </div>
        {error ? (
          <p className="p-8 text-center text-sm text-destructive">{error}</p>
        ) : loading && !data ? (
          <p className="p-12 text-center text-sm text-muted-foreground">正在加载…</p>
        ) : !data?.items.length ? (
          <div className="px-6 py-16 text-center">
            <p className="text-sm font-medium">还没有执行记录</p>
            <p className="mt-2 text-sm text-muted-foreground">点击「执行一次」或等待 cron 触发后可见。</p>
          </div>
        ) : (
          <ol className="divide-y border-t">
            {data.items.map((log) => {
              const status = logStatusMeta[log.status] || { label: log.status, variant: "outline" as const }
              return (
                <li key={log.id} className="px-4 py-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge variant={status.variant}>{status.label}</Badge>
                    <span className="text-xs text-muted-foreground">{log.trigger_label}</span>
                    <span className="text-xs text-muted-foreground">{formatTime(log.started_at, true)}</span>
                    <span className="ml-auto font-mono text-[11px] text-muted-foreground">
                      {formatDuration(log.duration_ms)}
                    </span>
                  </div>
                  <p className="mt-2 text-sm">{log.message || "—"}</p>
                  {log.error ? <p className="mt-1 text-xs text-destructive">{log.error}</p> : null}
                </li>
              )
            })}
          </ol>
        )}
      </SheetContent>
    </Sheet>
  )
}

function ScheduleLogsPanel() {
  const [data, setData] = useState<LogList | null>(null)
  const [jobs, setJobs] = useState<JobRow[]>([])
  const [query, setQuery] = useState("")
  const [status, setStatus] = useState("")
  const [jobId, setJobId] = useState("")
  const [page, setPage] = useState(1)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")

  const load = useCallback(() => {
    setLoading(true)
    const params = new URLSearchParams({ page: String(page) })
    if (query.trim()) params.set("q", query.trim())
    if (status) params.set("status", status)
    if (jobId) params.set("job_id", jobId)
    return api<LogList>(`/tasks/logs?${params}`)
      .then((result) => {
        if (result.code !== 0 || !result.data) {
          setError(result.message || "无法加载调度日志")
          return
        }
        setData(result.data)
        setError("")
      })
      .catch((err) =>
        setError(err instanceof Error ? err.message : "无法加载调度日志，请检查服务连接。"),
      )
      .finally(() => setLoading(false))
  }, [jobId, page, query, status])

  useEffect(() => {
    const timer = window.setTimeout(() => void load(), query ? 300 : 0)
    return () => window.clearTimeout(timer)
  }, [load, query])

  useEffect(() => {
    api<JobList>("/tasks/scheduled?page_size=100")
      .then((result) => {
        if (result.code === 0 && result.data) setJobs(result.data.items)
      })
      .catch(() => {})
  }, [])

  const filtered = Boolean(query || status || jobId)

  return (
    <section className="overflow-hidden rounded-xl border bg-card shadow-xs">
      <div className="grid gap-3 border-b p-4 sm:grid-cols-2 lg:grid-cols-5">
        <div className="grid gap-1.5">
          <Label htmlFor="log-query">任务或说明</Label>
          <input
            id="log-query"
            value={query}
            onChange={(event) => {
              setQuery(event.target.value)
              setPage(1)
            }}
            placeholder="任务名称、调用目标或消息"
            className={cn(toolbarFieldClass, "w-full px-3")}
          />
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor="log-job">定时任务</Label>
          <FilterSelect
            id="log-job"
            label="定时任务"
            value={jobId}
            onValueChange={(value) => {
              setJobId(value)
              setPage(1)
            }}
            className="w-full"
            options={[
              { value: "", label: "全部任务" },
              ...jobs.map((job) => ({ value: String(job.id), label: job.name })),
            ]}
          />
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor="log-status">执行状态</Label>
          <FilterSelect
            id="log-status"
            label="执行状态"
            value={status}
            onValueChange={(value) => {
              setStatus(value)
              setPage(1)
            }}
            className="w-full"
            options={[
              { value: "", label: "全部状态", dot: "neutral" },
              { value: "running", label: "执行中", dot: "warning" },
              { value: "succeeded", label: "成功", dot: "success" },
              { value: "failed", label: "失败", dot: "danger" },
              { value: "skipped", label: "已跳过", dot: "muted" },
            ]}
          />
        </div>
        <div className="flex items-end gap-2 lg:col-span-2">
          <Button type="button" variant="outline" className="h-9 gap-1.5" onClick={() => void load()}>
            <RefreshCw className="size-3.5" />
            刷新
          </Button>
          <Button
            type="button"
            variant="ghost"
            className="h-9"
            disabled={!filtered}
            onClick={() => {
              setQuery("")
              setStatus("")
              setJobId("")
              setPage(1)
            }}
          >
            重置条件
          </Button>
        </div>
      </div>

      {error ? (
        <p className="p-8 text-center text-sm text-destructive">{error}</p>
      ) : loading && !data ? (
        <p className="p-12 text-center text-sm text-muted-foreground">正在加载…</p>
      ) : !data?.items.length ? (
        <div className="px-6 py-16 text-center">
          <History className="mx-auto size-8 text-muted-foreground" />
          <p className="mt-3 text-sm font-medium">{filtered ? "没有符合条件的执行记录" : "还没有调度日志"}</p>
          <p className="mx-auto mt-2 max-w-sm text-sm leading-6 text-muted-foreground">
            {filtered ? "换一个任务或状态后再查。" : "定时触发和手动执行都会记录开始时间、耗时与结果。"}
          </p>
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[980px] text-left text-sm">
            <thead className="border-b bg-muted/35 text-xs text-muted-foreground">
              <tr>
                {["任务", "触发方式", "状态", "开始时间", "耗时", "结果说明"].map((name) => (
                  <th key={name} className="px-5 py-3 font-medium">
                    {name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y">
              {data.items.map((log) => {
                const meta = logStatusMeta[log.status] || { label: log.status, variant: "outline" as const }
                return (
                  <tr key={log.id} className="align-top">
                    <td className="px-5 py-3">
                      <p className="font-medium">{log.job_name}</p>
                      <p className="mt-0.5 font-mono text-[11px] text-muted-foreground">{log.task_key}</p>
                    </td>
                    <td className="px-5 py-3">
                      <span className="inline-flex items-center gap-1.5 text-xs">
                        {log.trigger_type === "manual" ? <Zap className="size-3" /> : <Clock className="size-3" />}
                        {log.trigger_label}
                      </span>
                    </td>
                    <td className="px-5 py-3">
                      <Badge variant={meta.variant}>{meta.label}</Badge>
                    </td>
                    <td className="px-5 py-3 text-xs text-muted-foreground">{formatTime(log.started_at, true)}</td>
                    <td className="px-5 py-3 font-mono text-xs">{formatDuration(log.duration_ms)}</td>
                    <td className="max-w-[420px] px-5 py-3">
                      <p className="truncate text-xs" title={log.message || ""}>
                        {log.message || "—"}
                      </p>
                      {log.error ? (
                        <p className="mt-1 truncate text-xs text-destructive" title={log.error}>
                          {log.error}
                        </p>
                      ) : null}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}

      {data && data.total > 0 ? (
        <Pager page={page} pageSize={data.page_size} total={data.total} onPage={setPage} />
      ) : null}
    </section>
  )
}
