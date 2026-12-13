"use client"

import { useCallback, useEffect, useMemo, useState } from "react"
import { useRouter } from "next/navigation"
import { Bell, Boxes, CheckCheck, RefreshCw, ShoppingBag, Store, type LucideIcon } from "lucide-react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { FilterSelect, toolbarFieldClass } from "@/components/ui/filter-select"
import { api } from "@/lib/api"
import { cn } from "@/lib/utils"

type NoticeCategory = "order" | "listing" | "inventory" | "system"

type NotificationItem = {
  id: number
  type: string
  type_label: string
  category: NoticeCategory
  category_label: string
  level: "info" | "warning" | "error"
  title: string
  payload: Record<string, unknown>
  read: boolean
  read_at: string | null
  created_at: string | null
}

type Unread = { all: number; order: number; listing: number; inventory: number; system: number }

type NotificationPage = {
  items: NotificationItem[]
  total: number
  page: number
  page_size: number
  unread: Unread
}

const emptyUnread: Unread = { all: 0, order: 0, listing: 0, inventory: 0, system: 0 }

const categoryMeta: Record<NoticeCategory, { icon: LucideIcon; className: string }> = {
  order: { icon: ShoppingBag, className: "bg-sky-500/10 text-sky-600 dark:text-sky-400" },
  listing: { icon: Store, className: "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400" },
  inventory: { icon: Boxes, className: "bg-amber-500/10 text-amber-600 dark:text-amber-400" },
  system: { icon: Bell, className: "bg-muted text-muted-foreground" },
}

const levelChipClass: Record<NotificationItem["level"], string> = {
  info: "border-border text-muted-foreground",
  warning: "border-amber-600/25 bg-amber-500/10 text-amber-700 dark:text-amber-400",
  error: "border-rose-600/25 bg-rose-500/10 text-rose-700 dark:text-rose-400",
}

const emptyCopy: Record<string, { title: string; hint: string }> = {
  all: { title: "还没有通知", hint: "订单付款、上架结果和库存异常会按时间汇总到这里。" },
  order: { title: "没有订单消息", hint: "买家下单、付款或发起售后后，这里会收到提醒。" },
  listing: { title: "没有上架消息", hint: "挂售成功、失败和平台审核结果会记在这里。" },
  inventory: { title: "没有库存消息", hint: "库存冲突、售罄和渠道同步失败会记在这里。" },
  system: { title: "没有系统消息", hint: "系统级提醒会显示在这里。" },
}

export function NotificationsWorkspace() {
  const router = useRouter()
  const [category, setCategory] = useState("all")
  const [unreadOnly, setUnreadOnly] = useState("")
  const [query, setQuery] = useState("")
  const [page, setPage] = useState(1)
  const [data, setData] = useState<NotificationPage | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")
  const [marking, setMarking] = useState(false)

  const unread = data?.unread ?? emptyUnread

  const load = useCallback(
    async (options: { silent?: boolean } = {}) => {
      if (!options.silent) setLoading(true)
      const params = new URLSearchParams({ page: String(page), category })
      if (unreadOnly) params.set("unread", "1")
      if (query.trim()) params.set("q", query.trim())
      try {
        const result = await api<NotificationPage>(`/notifications?${params.toString()}`)
        if (result.code !== 0 || !result.data) {
          if (!options.silent) setError(result.message || "无法加载通知")
          return
        }
        setData(result.data)
        setError("")
      } catch {
        if (!options.silent) setError("无法加载通知，请检查服务连接。")
      } finally {
        if (!options.silent) setLoading(false)
      }
    },
    [category, page, query, unreadOnly],
  )

  useEffect(() => {
    const timer = window.setTimeout(() => void load(), query ? 300 : 0)
    return () => window.clearTimeout(timer)
  }, [load, query])

  useEffect(() => {
    const timer = window.setInterval(() => void load({ silent: true }), 30000)
    return () => window.clearInterval(timer)
  }, [load])

  useEffect(() => {
    const refresh = () => void load({ silent: true })
    window.addEventListener("notifications:changed", refresh)
    return () => window.removeEventListener("notifications:changed", refresh)
  }, [load])

  const tabs = useMemo(() => {
    const entries = [
      { value: "all", label: "全部", count: unread.all },
      { value: "order", label: "订单消息", count: unread.order },
      { value: "listing", label: "上架消息", count: unread.listing },
      { value: "inventory", label: "库存消息", count: unread.inventory },
    ]
    entries.push({ value: "system", label: "系统消息", count: unread.system })
    return entries
  }, [unread])

  const groups = useMemo(() => {
    const map = new Map<string, { label: string; rows: NotificationItem[] }>()
    for (const item of data?.items ?? []) {
      const key = item.created_at?.slice(0, 10) || "unknown"
      const group = map.get(key) ?? { label: dayLabel(item.created_at), rows: [] }
      group.rows.push(item)
      map.set(key, group)
    }
    return [...map.values()]
  }, [data])

  async function markAllRead() {
    setMarking(true)
    try {
      const result = await api<{ updated: number; unread: Unread }>("/notifications/read-all", {
        method: "POST",
        body: JSON.stringify(category === "all" ? {} : { category }),
      })
      if (result.code !== 0 || !result.data) {
        toast.error(result.message || "标记已读失败")
        return
      }
      toast.success(result.data.updated ? `已标记 ${result.data.updated} 条为已读` : "没有未读消息")
      window.dispatchEvent(new Event("notifications:changed"))
    } catch {
      toast.error("操作失败，请检查服务连接")
    } finally {
      setMarking(false)
    }
  }

  async function openItem(item: NotificationItem) {
    if (!item.read) {
      try {
        const result = await api<{ unread: Unread }>(`/notifications/${item.id}/read`, { method: "POST" })
        if (result.code !== 0 || !result.data) { toast.error(result.message || "标记已读失败"); return }
        setData((current) => current ? {
          ...current,
          unread: result.data.unread,
          total: unreadOnly ? Math.max(0, current.total - 1) : current.total,
          items: unreadOnly ? current.items.filter((row) => row.id !== item.id) : current.items.map((row) => row.id === item.id ? { ...row, read: true, read_at: new Date().toISOString() } : row),
        } : current)
        window.dispatchEvent(new Event("notifications:changed"))
      } catch { toast.error("标记已读失败，请检查服务连接"); return }
    }
    const link = typeof item.payload?.link === "string" ? item.payload.link : ""
    if (link.startsWith("/") && !link.startsWith("//")) router.push(link)
  }

  const filtered = Boolean(query || unreadOnly || category !== "all")
  const empty = emptyCopy[category] ?? emptyCopy.all

  return (
    <section className="min-w-0 overflow-hidden rounded-xl border bg-card shadow-xs">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b px-5 py-5">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">通知</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            订单付款与售后、上架结果和库存异常会汇总到这里，点击消息进入对应页面。
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="gap-1.5"
            disabled={loading && !data}
            onClick={() => void load()}
          >
            <RefreshCw className={cn("size-3.5", loading && data ? "animate-spin" : "")} />
            刷新
          </Button>
          <Button
            type="button"
            size="sm"
            className="gap-1.5"
            disabled={marking || unread.all === 0}
            onClick={() => void markAllRead()}
          >
            <CheckCheck className="size-4" />
            {category === "all" ? "全部已读" : "本类已读"}
          </Button>
        </div>
      </div>

      <nav aria-label="消息分类" className="flex gap-x-5 overflow-x-auto border-b px-5 text-sm">
        {tabs.map((tab) => {
          const active = category === tab.value
          return (
            <button
              key={tab.value}
              type="button"
              aria-current={active ? "page" : undefined}
              onClick={() => {
                setCategory(tab.value)
                setPage(1)
              }}
              className={cn(
                "flex shrink-0 items-center gap-1.5 border-b-2 py-3",
                active
                  ? "border-primary font-medium text-foreground"
                  : "border-transparent text-muted-foreground hover:text-foreground",
              )}
            >
              {tab.label}
              <span
                className={cn(
                  "rounded-full px-1.5 text-[11px] tabular-nums",
                  tab.count > 0
                    ? "bg-primary/10 text-foreground"
                    : "bg-muted text-muted-foreground",
                )}
              >
                {tab.count}
              </span>
            </button>
          )
        })}
      </nav>

      <div className="flex flex-wrap items-center gap-2 border-b p-4">
        <input
          aria-label="搜索通知"
          value={query}
          onChange={(event) => {
            setQuery(event.target.value)
            setPage(1)
          }}
          placeholder="消息标题"
          className={cn(toolbarFieldClass, "min-w-48 flex-1 px-3 sm:max-w-xs")}
        />
        <FilterSelect
          label="阅读状态"
          value={unreadOnly}
          onValueChange={(value) => {
            setUnreadOnly(value)
            setPage(1)
          }}
          options={[
            { value: "", label: "全部消息", dot: "neutral" },
            { value: "1", label: "仅未读", dot: "warning" },
          ]}
        />
        <span className="ml-auto text-xs text-muted-foreground">
          {unread.all > 0 ? `未读 ${unread.all} 条` : "没有未读消息"}
        </span>
      </div>

      {error ? (
        <p className="p-8 text-center text-sm text-destructive">{error}</p>
      ) : loading && !data ? (
        <p className="p-12 text-center text-sm text-muted-foreground">正在加载…</p>
      ) : !data?.items.length ? (
        <div className="px-6 py-16 text-center">
          <p className="text-sm font-medium">{filtered ? "没有符合条件的消息" : empty.title}</p>
          <p className="mx-auto mt-2 max-w-sm text-sm leading-6 text-muted-foreground">
            {filtered ? "换一个分类、阅读状态或关键词后再查。" : empty.hint}
          </p>
        </div>
      ) : (
        <div>
          {groups.map((group) => (
            <section key={group.label}>
              <h2 className="border-b bg-muted/30 px-5 py-2 font-mono text-xs tracking-wide text-muted-foreground">
                {group.label}
              </h2>
              <ol>
                {group.rows.map((item) => (
                  <li key={item.id}>
                    <NotificationRow item={item} onOpen={openItem} />
                  </li>
                ))}
              </ol>
            </section>
          ))}
          <Pager page={page} pageSize={data.page_size} total={data.total} onPage={setPage} />
        </div>
      )}
    </section>
  )
}

function NotificationRow({ item, onOpen }: { item: NotificationItem; onOpen: (item: NotificationItem) => void }) {
  const meta = categoryMeta[item.category] ?? categoryMeta.system
  const Icon = meta.icon
  return (
    <button
      type="button"
      onClick={() => onOpen(item)}
      className={cn(
        "flex w-full items-start gap-3 border-b px-4 py-4 text-left transition-colors hover:bg-muted/40 sm:gap-4 sm:px-5",
        item.read ? "opacity-75" : "",
      )}
    >
      <span className={cn("mt-0.5 flex size-9 shrink-0 items-center justify-center rounded-lg", meta.className)}>
        <Icon className="size-4" />
      </span>
      <span className="min-w-0 flex-1">
        <span className="flex items-start justify-between gap-3">
          <span className="flex min-w-0 items-center gap-2 text-sm font-medium">
            {!item.read ? <span className="size-1.5 shrink-0 rounded-full bg-primary" aria-label="未读" /> : null}
            <span className="truncate">{item.title}</span>
          </span>
          <time dateTime={item.created_at || undefined} className="hidden shrink-0 font-mono text-xs tabular-nums text-muted-foreground sm:block">
            {clock(item.created_at)}
          </time>
        </span>
        {metaText(item) ? (
          <span className="mt-1 line-clamp-2 block text-xs leading-5 text-muted-foreground">{metaText(item)}</span>
        ) : null}
        <span className="mt-2 flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
          <span className={cn("rounded-full border px-2 py-0.5", levelChipClass[item.level])}>{item.type_label}</span>
          <span className="sm:hidden">{clock(item.created_at)}</span>
        </span>
      </span>
    </button>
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
  if (total <= pageSize) return null
  const pages = Math.max(1, Math.ceil(total / Math.max(pageSize, 1)))
  return (
    <div className="flex items-center justify-end gap-3 border-t px-5 py-3 text-sm">
      <span className="text-muted-foreground">共 {total} 条</span>
      <button
        type="button"
        disabled={page <= 1}
        onClick={() => onPage(page - 1)}
        className="rounded border px-3 py-1 disabled:opacity-40"
      >
        上一页
      </button>
      <span className="tabular-nums">{page} / {pages}</span>
      <button
        type="button"
        disabled={page >= pages}
        onClick={() => onPage(page + 1)}
        className="rounded border px-3 py-1 disabled:opacity-40"
      >
        下一页
      </button>
    </div>
  )
}

function metaText(item: NotificationItem) {
  const payload = item.payload || {}
  const bits: string[] = []
  const push = (value: string) => {
    const text = value.trim()
    if (text && !bits.includes(text)) bits.push(text)
  }
  if (typeof payload.shop === "string") push(payload.shop)
  if (typeof payload.platform === "string") push(payload.platform)
  if (typeof payload.order_no === "string") push(`订单 ${payload.order_no}`)
  if (typeof payload.product_no === "string" && payload.product_no) push(`商品 ${payload.product_no}`)
  if (typeof payload.sku_code === "string" && payload.sku_code) push(`SKU ${payload.sku_code}`)
  const amount = typeof payload.amount === "string" ? Number(payload.amount) : NaN
  if (Number.isFinite(amount) && amount > 0) {
    push(`${typeof payload.currency === "string" ? payload.currency : ""} ${amount.toFixed(2)}`.trim())
  }
  if (typeof payload.reason === "string" && payload.reason) push(payload.reason)
  return bits.join(" · ")
}

function clock(value: string | null) {
  if (!value || value.length < 16) return "—"
  return value.slice(11, 16)
}

function dayLabel(value: string | null) {
  const key = value?.slice(0, 10)
  if (!key || key.length !== 10) return "时间未知"
  const [year, month, day] = key.split("-").map((part) => Number(part))
  const date = new Date(year, (month || 1) - 1, day || 1)
  if (Number.isNaN(date.getTime())) return key
  const now = new Date()
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate())
  const diffDays = Math.round((today.getTime() - date.getTime()) / 86400000)
  const week = "日一二三四五六"[date.getDay()]
  const base = `${date.getMonth() + 1}月${date.getDate()}日 周${week}`
  if (diffDays === 0) return `今天 · ${base}`
  if (diffDays === 1) return `昨天 · ${base}`
  return date.getFullYear() === now.getFullYear() ? base : `${date.getFullYear()}年${base}`
}
