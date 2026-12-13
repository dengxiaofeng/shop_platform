"use client"

import Link from "next/link"
import { useCallback, useEffect, useState } from "react"
import { useRouter } from "next/navigation"
import { Bell, CheckCheck } from "lucide-react"
import { toast } from "sonner"
import { Button } from "@/components/ui/button"
import { DropdownMenu, DropdownMenuContent, DropdownMenuTrigger } from "@/components/ui/dropdown-menu"
import { apiTry } from "@/lib/api"

type Notice = { id: number; title: string; type_label: string; created_at: string | null; payload: Record<string, unknown> }
type Summary = { unread: { all: number } }

export function NotificationBell() {
  const router = useRouter()
  const [unread, setUnread] = useState(0)
  const [items, setItems] = useState<Notice[]>([])
  const [open, setOpen] = useState(false)
  const [loading, setLoading] = useState(false)
  const [marking, setMarking] = useState(false)

  const loadSummary = useCallback(async () => {
    const result = await apiTry<Summary>("/notifications/summary")
    if (result?.code === 0) setUnread(result.data.unread.all)
  }, [])
  const loadPreview = useCallback(async () => {
    setLoading(true)
    try {
      const result = await apiTry<{ items: Notice[]; unread: { all: number } }>("/notifications?unread=1&page=1")
      if (result?.code === 0) {
        setItems(result.data.items.slice(0, 5))
        setUnread(result.data.unread.all)
      }
    } finally { setLoading(false) }
  }, [])

  useEffect(() => {
    const initial = window.setTimeout(() => void loadSummary(), 0)
    const timer = window.setInterval(() => void loadSummary(), 30000)
    const refresh = () => { if (document.visibilityState === "visible") void loadSummary() }
    document.addEventListener("visibilitychange", refresh)
    window.addEventListener("notifications:changed", refresh)
    return () => { window.clearTimeout(initial); window.clearInterval(timer); document.removeEventListener("visibilitychange", refresh); window.removeEventListener("notifications:changed", refresh) }
  }, [loadSummary])

  async function openNotice(item: Notice) {
    const result = await apiTry<Summary>(`/notifications/${item.id}/read`, { method: "POST" })
    if (result?.code === 0) {
      setItems((current) => current.filter((row) => row.id !== item.id))
      setUnread(result.data.unread.all)
      window.dispatchEvent(new Event("notifications:changed"))
    } else toast.error("标记消息已读失败")
    setOpen(false)
    const link = item.payload?.link
    router.push(typeof link === "string" && link.startsWith("/") && !link.startsWith("//") ? link : "/system/notifications")
  }

  async function markAllRead() {
    setMarking(true)
    try {
      const result = await apiTry<Summary>("/notifications/read-all", { method: "POST", body: JSON.stringify({}) })
      if (result?.code === 0) { setUnread(result.data.unread.all); setItems([]); window.dispatchEvent(new Event("notifications:changed")) }
      else toast.error("全部已读操作失败")
    } finally { setMarking(false) }
  }

  return <DropdownMenu open={open} onOpenChange={(next) => { setOpen(next); if (next) void loadPreview() }}>
    <DropdownMenuTrigger render={<Button variant="ghost" size="icon" aria-label={unread ? `消息，${unread} 条未读` : "消息"} className="relative" />}>
      <Bell />
      {unread > 0 && <span className="absolute right-0 top-0 flex h-4 min-w-4 items-center justify-center rounded-full bg-rose-500 px-1 text-[10px] font-medium text-white">{unread > 99 ? "99+" : unread}</span>}
    </DropdownMenuTrigger>
    <DropdownMenuContent align="end" className="w-[min(22rem,calc(100vw-2rem))] p-0">
      <div className="flex items-center justify-between border-b px-4 py-3"><div><p className="text-sm font-semibold">消息通知</p><p className="text-xs text-muted-foreground">{unread ? `${unread} 条未读` : "暂无未读消息"}</p></div><Button type="button" variant="ghost" size="sm" disabled={!unread || marking} onClick={() => void markAllRead()}><CheckCheck className="size-3.5" />全部已读</Button></div>
      <div className="max-h-80 overflow-y-auto">{loading ? <p className="px-4 py-8 text-center text-sm text-muted-foreground">正在加载…</p> : items.length ? items.map((item) => <button key={item.id} type="button" onClick={() => void openNotice(item)} className="block w-full border-b px-4 py-3 text-left hover:bg-muted/50"><span className="block truncate text-sm font-medium">{item.title}</span><span className="mt-1 block text-xs text-muted-foreground">{item.type_label} · {item.created_at?.slice(0, 16).replace("T", " ") || ""}</span></button>) : <p className="px-4 py-8 text-center text-sm text-muted-foreground">暂无未读消息</p>}</div>
      <Link href="/system/notifications" onClick={() => setOpen(false)} className="block px-4 py-3 text-center text-sm text-primary hover:bg-muted/40">查看全部通知</Link>
    </DropdownMenuContent>
  </DropdownMenu>
}
