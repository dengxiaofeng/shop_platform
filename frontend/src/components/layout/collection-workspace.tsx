"use client"

import Link from "next/link"
import { useRouter, useSearchParams } from "next/navigation"
import { useCallback, useEffect, useMemo, useState } from "react"
import {
  AlertTriangle,
  Bot,
  ChevronRight,
  Loader2,
  Plus,
  RefreshCw,
  Search,
  Shield,
} from "lucide-react"
import { toast } from "sonner"

import { BrandSearchSelect } from "@/components/layout/brand-search-select"
import { CategorySearchSelect } from "@/components/layout/category-search-select"
import { usePermissions } from "@/components/layout/permissions-context"
import { Button } from "@/components/ui/button"
import { FilterSelect, type FilterDot, toolbarFieldClass } from "@/components/ui/filter-select"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import { api } from "@/lib/api"
import { cn } from "@/lib/utils"

type CollectionSource = {
  id: number
  code: string
  name: string
  enabled: boolean
  allowed_domains: string[]
  description?: string
}

type CrawlerJob = {
  id: number
  name: string
  status: string
  error: string | null
  source: { id: number; code?: string; name: string } | null
  progress: { total?: number; succeeded?: number; needs_review?: number; failed?: number; running?: number }
  percent: number
  created_by: string | null
  created_at: string | null
  started_at: string | null
  finished_at: string | null
  tasks?: CollectionTaskRow[]
}

type CollectionTaskRow = {
  id: number
  job_id: number | null
  label?: string
  url: string
  status: string
  error: string | null
  source: { id: number; name: string } | null
  created_by: string | null
  created_at: string | null
  result: {
    id: number
    title: string | null
    confirmed_product_id: number | null
  } | null
}

type CollectionDetail = CollectionTaskRow & {
  normalized_data: Record<string, string | null>
  similar_products: { id: number; title: string; product_no: string }[]
}

const JOB_STATUS: Record<string, string> = {
  queued: "排队中",
  running: "运行中",
  retrying: "重试中",
  succeeded: "已完成",
  partially_succeeded: "部分成功",
  failed: "失败",
  cancelled: "已取消",
  needs_review: "待核对",
}

const JOB_STATUS_DOT: Record<string, FilterDot> = {
  queued: "muted",
  running: "success",
  retrying: "warning",
  succeeded: "success",
  partially_succeeded: "warning",
  failed: "danger",
  cancelled: "muted",
  needs_review: "warning",
}

const TASK_STATUS: Record<string, string> = {
  queued: "排队",
  running: "爬取中",
  retrying: "重试",
  succeeded: "成功",
  failed: "失败",
  cancelled: "取消",
  needs_review: "待核对",
}

function SubNav({ pathname }: { pathname: string }) {
  const tabs = [
    { href: "/collection", label: "新建 Job" },
    { href: "/collection/records", label: "Job 列表" },
  ]
  return (
    <nav aria-label="爬虫 Job" className="-mb-px flex gap-6 border-b text-sm">
      {tabs.map((tab) => (
        <Link
          key={tab.href}
          href={tab.href}
          aria-current={tab.href === pathname ? "page" : undefined}
          className={cn(
            "border-b-2 py-3 transition-colors",
            tab.href === pathname ? "border-foreground font-medium" : "border-transparent text-muted-foreground hover:text-foreground",
          )}
        >
          {tab.label}
        </Link>
      ))}
    </nav>
  )
}

export function CollectionWorkspace({ pathname }: { pathname: string }) {
  const isRecords = pathname === "/collection/records"
  return (
    <div className="space-y-4">
      <section className="overflow-hidden rounded-xl border bg-card shadow-xs">
        <div className="p-5">
          <p className="text-xs font-medium text-muted-foreground">商品管理 · 爬虫</p>
          <h1 className="mt-1 text-xl font-semibold tracking-tight">{isRecords ? "爬虫 Job 列表" : "新建爬虫 Job"}</h1>
          <p className="mt-1 max-w-2xl text-sm text-muted-foreground">
            {isRecords
              ? "按 Job 查看 Worker 执行进度、抓取条目与入库核对。"
              : "创建 type=collection 的 Job：选择已配置的爬虫来源，抓取计划由后端适配器生成，无需填写链接。"}
          </p>
        </div>
        <div className="px-5">
          <SubNav pathname={pathname} />
        </div>
      </section>
      {isRecords ? <CrawlerJobListPanel /> : <CrawlerJobCreatePanel />}
    </div>
  )
}

function CrawlerJobCreatePanel() {
  const permissions = usePermissions()
  const canRun = permissions.includes("menu.collection")
  const router = useRouter()
  const [sources, setSources] = useState<CollectionSource[]>([])
  const [jobName, setJobName] = useState("")
  const [sourceId, setSourceId] = useState("")
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    api<{ items: CollectionSource[] }>("/collection/sources").then((response) => {
      if (response.code === 0 && response.data) {
        const items = response.data.items.filter((item) => item.enabled)
        setSources(items)
        if (items.length === 1) setSourceId(String(items[0].id))
      }
    })
  }, [])

  const selectedSource = sources.find((item) => String(item.id) === sourceId)

  async function runDemoJob() {
    if (!canRun) {
      toast.error("没有爬虫 Job 权限")
      return
    }
    setSubmitting(true)
    try {
      const response = await api<{ job: CrawlerJob; message?: string; tasks_created?: number }>("/collection/jobs/demo", {
        method: "POST",
        body: JSON.stringify({}),
      })
      if (response.code !== 0) {
        toast.error(response.message || "演示失败")
        return
      }
      const job = response.data?.job
      toast.success(response.data?.message ?? `演示 Job #${job?.id} 已完成`)
      router.push(`/collection/records?job=${job?.id}`)
    } catch {
      toast.error("请求失败，请检查网络")
    } finally {
      setSubmitting(false)
    }
  }

  async function submitJob() {
    if (!canRun) {
      toast.error("没有爬虫 Job 权限")
      return
    }
    if (!jobName.trim()) {
      toast.error("请填写 Job 名称")
      return
    }
    if (!sourceId) {
      toast.error("请选择爬虫来源")
      return
    }
    setSubmitting(true)
    try {
      const response = await api<{ job: CrawlerJob; created: number; failed: number }>("/collection/jobs", {
        method: "POST",
        body: JSON.stringify({ name: jobName.trim(), source_id: Number(sourceId) }),
      })
      if (response.code !== 0) {
        toast.error(response.message || "创建 Job 失败")
        return
      }
      toast.success(`爬虫 Job #${response.data?.job.id} 已提交`)
      router.push(`/collection/records?job=${response.data?.job.id}`)
    } catch {
      toast.error("请求失败，请检查网络")
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(280px,320px)]">
      <section className="overflow-hidden rounded-xl border bg-card shadow-xs">
        <div className="border-b px-5 py-4">
          <h2 className="text-sm font-semibold">Job 配置</h2>
          <p className="mt-1 text-xs text-muted-foreground">选择爬虫来源后，由 Worker 按适配器配置展开抓取队列并写入 jobs.progress。</p>
        </div>
        <div className="space-y-4 p-5">
          <div>
            <Label htmlFor="crawler-job-name">Job 名称</Label>
            <Input
              id="crawler-job-name"
              className="mt-1.5"
              value={jobName}
              onChange={(event) => setJobName(event.target.value)}
              placeholder="例如：95分店铺列表 2026-03-23"
            />
          </div>
          <div>
            <Label htmlFor="crawler-source">爬虫来源</Label>
            <FilterSelect
              id="crawler-source"
              label="爬虫来源"
              value={sourceId}
              onValueChange={setSourceId}
              className="mt-1.5 w-full"
              options={[
                { value: "", label: "选择 Worker 适配器" },
                ...sources.map((source) => ({ value: String(source.id), label: source.name })),
              ]}
            />
          </div>
          {selectedSource?.description ? (
            <p className="rounded-lg border bg-muted/20 px-3 py-2.5 text-xs leading-5 text-muted-foreground">{selectedSource.description}</p>
          ) : null}
        </div>
        <div className="flex flex-col gap-3 border-t px-5 py-4 sm:flex-row sm:items-center sm:justify-between">
          <span className="text-xs text-muted-foreground">
            可先点「运行演示 Job」验证 jobs.progress（演示固定 3 条子任务）。
          </span>
          <div className="flex flex-wrap gap-2">
            <Button type="button" variant="outline" disabled={submitting || !canRun} onClick={() => void runDemoJob()} className="gap-2">
              {submitting ? <Loader2 className="size-4 animate-spin" /> : <Bot className="size-4" />}
              运行演示 Job
            </Button>
            <Button type="button" disabled={submitting || !canRun} onClick={() => void submitJob()} className="gap-2">
              {submitting ? <Loader2 className="size-4 animate-spin" /> : <Plus className="size-4" />}
              启动爬虫 Job
            </Button>
          </div>
        </div>
      </section>

      <aside className="space-y-4 xl:sticky xl:top-4 xl:self-start">
        <section className="rounded-xl border bg-card p-5 shadow-xs">
          <div className="flex items-center gap-2 text-sm font-semibold">
            <Bot className="size-4 text-muted-foreground" />
            Worker 说明
          </div>
          <p className="mt-3 text-xs leading-5 text-muted-foreground">
            Job 类型为 <code className="rounded bg-muted px-1">collection</code>。运营只选来源，抓取入口与分页由 <code className="rounded bg-muted px-1">crawler_adapters</code> 在 Worker 内解析。
          </p>
        </section>
        {selectedSource ? (
          <section className="rounded-xl border bg-card p-5 shadow-xs">
            <div className="flex items-center gap-2 text-sm font-semibold">
              <Shield className="size-4 text-muted-foreground" />
              授权站点
            </div>
            <p className="mt-2 text-sm font-medium">{selectedSource.name}</p>
            <p className="mt-1 text-xs text-muted-foreground">
              {selectedSource.allowed_domains?.length ? selectedSource.allowed_domains.join("、") : "未配置站点"}
            </p>
          </section>
        ) : null}
      </aside>
    </div>
  )
}

function CrawlerJobListPanel() {
  const permissions = usePermissions()
  const canRun = permissions.includes("menu.collection")
  const searchParams = useSearchParams()
  const initialJobId = searchParams.get("job")
  const [loading, setLoading] = useState(true)
  const [page, setPage] = useState(1)
  const [status, setStatus] = useState("all")
  const [query, setQuery] = useState("")
  const [jobs, setJobs] = useState<CrawlerJob[]>([])
  const [total, setTotal] = useState(0)
  const [jobDetailId, setJobDetailId] = useState<number | null>(initialJobId ? Number(initialJobId) : null)
  const [taskDetailId, setTaskDetailId] = useState<number | null>(null)

  const load = useCallback(() => {
    setLoading(true)
    const params = new URLSearchParams({ page: String(page), page_size: "20", status })
    api<{ items: CrawlerJob[]; total: number }>(`/collection/jobs?${params}`)
      .then((response) => {
        if (response.code === 0 && response.data) {
          let items = response.data.items
          if (query.trim()) {
            const q = query.trim().toLowerCase()
            items = items.filter((job) => job.name.toLowerCase().includes(q) || String(job.id).includes(q))
          }
          setJobs(items)
          setTotal(response.data.total)
        }
      })
      .finally(() => setLoading(false))
  }, [page, status, query])

  useEffect(() => {
    load()
  }, [load])

  useEffect(() => {
    if (initialJobId) setJobDetailId(Number(initialJobId))
  }, [initialJobId])

  return (
    <>
      <section className="overflow-hidden rounded-xl border bg-card shadow-xs">
        <div className="flex flex-wrap items-center gap-2 border-b p-4">
          <div className="relative min-w-48 flex-1 sm:max-w-xs">
            <Search className="absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
            <input
              aria-label="搜索 Job"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Job 名称或 ID…"
              className={cn(toolbarFieldClass, "w-full pr-3 pl-9")}
            />
          </div>
          <FilterSelect
            label="Job 状态"
            value={status}
            onValueChange={(value) => {
              setStatus(value)
              setPage(1)
            }}
            options={[
              { value: "all", label: "全部状态", dot: "neutral" },
              ...Object.entries(JOB_STATUS).map(([value, label]) => ({
                value,
                label,
                dot: JOB_STATUS_DOT[value] ?? "neutral",
              })),
            ]}
          />
          <Button type="button" variant="outline" size="sm" onClick={load} className="gap-1.5">
            <RefreshCw className="size-3.5" />
            刷新
          </Button>
          {canRun ? (
            <Button type="button" size="sm" render={<Link href="/collection" />} className="gap-1.5">
              <Plus className="size-3.5" />
              新建 Job
            </Button>
          ) : null}
        </div>

        {loading ? (
          <p className="p-12 text-center text-sm text-muted-foreground">正在加载…</p>
        ) : jobs.length ? (
          <>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[880px] text-left text-sm">
                <thead className="border-b bg-muted/35 text-xs text-muted-foreground">
                  <tr>
                    {["Job", "爬虫来源", "状态", "进度", "创建人", "时间", "操作"].map((name) => (
                      <th key={name} className="px-5 py-3 font-medium">
                        {name}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {jobs.map((job) => {
                    const p = job.progress || {}
                    const totalN = p.total ?? 0
                    const done = (p.succeeded ?? 0) + (p.needs_review ?? 0) + (p.failed ?? 0)
                    return (
                      <tr key={job.id}>
                        <td className="px-5 py-3">
                          <span className="font-medium">{job.name}</span>
                          <p className="text-xs text-muted-foreground">#{job.id}</p>
                        </td>
                        <td className="px-5 py-3 text-muted-foreground">{job.source?.name ?? "—"}</td>
                        <td className="px-5 py-3">
                          <span className="text-xs font-medium">{JOB_STATUS[job.status] ?? job.status}</span>
                          {job.error ? <p className="mt-1 max-w-xs truncate text-xs text-muted-foreground">{job.error}</p> : null}
                        </td>
                        <td className="px-5 py-3 tabular-nums text-muted-foreground">
                          {done}/{totalN}
                          <span className="ml-2 text-xs">({job.percent}%)</span>
                        </td>
                        <td className="px-5 py-3 text-muted-foreground">{job.created_by ?? "—"}</td>
                        <td className="px-5 py-3 text-muted-foreground tabular-nums">{job.created_at?.slice(0, 16).replace("T", " ") ?? "—"}</td>
                        <td className="px-5 py-3">
                          <Button type="button" size="sm" variant="ghost" onClick={() => setJobDetailId(job.id)}>
                            子任务
                            <ChevronRight className="size-3.5" />
                          </Button>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
            {total > 20 ? (
              <div className="flex items-center justify-end gap-3 border-t px-5 py-3 text-sm">
                <span className="text-muted-foreground">共 {total} 个 Job</span>
                <button type="button" disabled={page <= 1} onClick={() => setPage((c) => c - 1)} className="rounded border px-3 py-1 disabled:opacity-40">
                  上一页
                </button>
                <span>{page}</span>
                <button
                  type="button"
                  disabled={page * 20 >= total}
                  onClick={() => setPage((c) => c + 1)}
                  className="rounded border px-3 py-1 disabled:opacity-40"
                >
                  下一页
                </button>
              </div>
            ) : null}
          </>
        ) : (
          <div className="flex min-h-48 flex-col items-center justify-center text-center">
            <Bot className="size-6 text-muted-foreground" />
            <p className="mt-3 text-sm">暂无爬虫 Job</p>
            <Button type="button" variant="outline" size="sm" className="mt-4" render={<Link href="/collection" />}>
              新建 Job
            </Button>
          </div>
        )}
      </section>

      <CrawlerJobSheet
        jobId={jobDetailId}
        onClose={() => setJobDetailId(null)}
        onOpenTask={setTaskDetailId}
      />
      <CollectionTaskSheet taskId={taskDetailId} onClose={() => setTaskDetailId(null)} onUpdated={load} canCollect={canRun} />
    </>
  )
}

function CrawlerJobSheet({
  jobId,
  onClose,
  onOpenTask,
}: {
  jobId: number | null
  onClose: () => void
  onOpenTask: (taskId: number) => void
}) {
  const [loading, setLoading] = useState(false)
  const [job, setJob] = useState<CrawlerJob | null>(null)

  useEffect(() => {
    if (!jobId) {
      setJob(null)
      return
    }
    setLoading(true)
    api<CrawlerJob>(`/collection/jobs/${jobId}`)
      .then((response) => {
        if (response.code === 0 && response.data) setJob(response.data)
      })
      .finally(() => setLoading(false))
  }, [jobId])

  return (
    <Sheet open={jobId != null} onOpenChange={(open) => !open && onClose()}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-lg">
        <SheetHeader>
          <SheetTitle>{job?.name ?? "Job 详情"}</SheetTitle>
          <SheetDescription>每条为适配器展开后的抓取子任务，由 Worker 执行并生成快照。</SheetDescription>
        </SheetHeader>
        {loading ? (
          <p className="py-8 text-center text-sm text-muted-foreground">加载中…</p>
        ) : job?.tasks?.length ? (
          <ul className="mt-6 divide-y rounded-lg border">
            {job.tasks.map((task) => (
              <li key={task.id} className="flex items-start justify-between gap-3 px-4 py-3">
                <div className="min-w-0">
                  <p className="text-xs font-medium">{TASK_STATUS[task.status] ?? task.status}</p>
                  <p className="mt-1 text-sm font-medium">{task.label ?? task.result?.title ?? `抓取项 #${task.id}`}</p>
                  <p className="mt-1 truncate text-xs text-muted-foreground">{task.result?.title ?? "等待 Worker 回写"}</p>
                </div>
                <Button type="button" size="sm" variant="outline" onClick={() => onOpenTask(task.id)}>
                  核对
                </Button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="py-8 text-center text-sm text-muted-foreground">没有子任务</p>
        )}
      </SheetContent>
    </Sheet>
  )
}

function CollectionTaskSheet({
  taskId,
  onClose,
  onUpdated,
  canCollect,
}: {
  taskId: number | null
  onClose: () => void
  onUpdated: () => void
  canCollect: boolean
}) {
  const router = useRouter()
  const [loading, setLoading] = useState(false)
  const [detail, setDetail] = useState<CollectionDetail | null>(null)
  const [fields, setFields] = useState<Record<string, string>>({})
  const [categoryId, setCategoryId] = useState("")
  const [brandId, setBrandId] = useState("")
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    if (!taskId) {
      setDetail(null)
      return
    }
    setLoading(true)
    api<CollectionDetail>(`/collection/tasks/${taskId}`)
      .then((response) => {
        if (response.code !== 0 || !response.data) return
        const payload = response.data
        setDetail(payload)
        const normalized = payload.normalized_data || {}
        setFields({
          title: String(normalized.title ?? ""),
          brand: normalized.brand != null ? String(normalized.brand) : "",
          description: String(normalized.description ?? ""),
          article_no: String(normalized.article_no ?? ""),
          source_url: String(normalized.source_url ?? payload.url ?? ""),
        })
        setCategoryId("")
        setBrandId("")
      })
      .finally(() => setLoading(false))
  }, [taskId])

  async function confirmDraft(submitReview: boolean) {
    if (!detail?.result?.id || !canCollect) return
    if (!fields.title?.trim()) {
      toast.error("请填写商品名称")
      return
    }
    setSaving(true)
    try {
      const response = await api<{ product_id: number }>(`/collection/results/${detail.result.id}/confirm`, {
        method: "POST",
        body: JSON.stringify({
          submit_review: submitReview,
          fields: { ...fields, category_id: categoryId ? Number(categoryId) : undefined, brand_id: brandId ? Number(brandId) : undefined },
        }),
      })
      if (response.code !== 0) {
        toast.error(response.message || "入库失败")
        return
      }
      toast.success("已生成商品草稿")
      onUpdated()
      onClose()
      if (response.data?.product_id) router.push(`/products/${response.data.product_id}`)
    } finally {
      setSaving(false)
    }
  }

  return (
    <Sheet open={taskId != null} onOpenChange={(open) => !open && onClose()}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-xl">
        <SheetHeader>
          <SheetTitle>爬取快照核对</SheetTitle>
          <SheetDescription>确认字段后写入商品库；原始页面仅供参考。</SheetDescription>
        </SheetHeader>
        {loading ? (
          <p className="py-8 text-center text-sm text-muted-foreground">加载中…</p>
        ) : detail ? (
          <div className="mt-6 space-y-5 pb-8">
            <div className="space-y-2 text-sm">
              <p className="font-medium">{TASK_STATUS[detail.status] ?? detail.status}</p>
              <p className="text-sm">{detail.label ?? detail.result?.title ?? `抓取项 #${detail.id}`}</p>
              <p className="text-xs text-muted-foreground">来源适配器内部条目，非手工录入链接</p>
              {detail.error ? (
                <p className="flex gap-2 text-xs text-amber-700 dark:text-amber-400">
                  <AlertTriangle className="size-3.5 shrink-0" />
                  {detail.error}
                </p>
              ) : null}
            </div>
            {!detail.result?.confirmed_product_id && detail.result ? (
              <div className="space-y-3 rounded-lg border p-4">
                <div>
                  <Label htmlFor="snap-title">商品名称 *</Label>
                  <Input id="snap-title" className="mt-1.5" value={fields.title} onChange={(e) => setFields((c) => ({ ...c, title: e.target.value }))} />
                </div>
                <div>
                  <Label>类目</Label>
                  <div className="mt-1.5">
                    <CategorySearchSelect value={categoryId} onValueChange={setCategoryId} />
                  </div>
                </div>
                <div>
                  <Label>品牌</Label>
                  <div className="mt-1.5">
                    <BrandSearchSelect value={brandId} onValueChange={setBrandId} initialName={fields.brand} />
                  </div>
                </div>
                <Button type="button" disabled={saving || detail.status === "failed"} onClick={() => void confirmDraft(false)}>
                  {saving ? "保存中…" : "确认入库"}
                </Button>
              </div>
            ) : detail.result?.confirmed_product_id ? (
              <Button type="button" render={<Link href={`/products/${detail.result.confirmed_product_id}`} />}>
                查看商品
              </Button>
            ) : null}
          </div>
        ) : null}
      </SheetContent>
    </Sheet>
  )
}