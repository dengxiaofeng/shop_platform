"use client"

import Link from "next/link"
import { useEffect, useState } from "react"
import { Bell } from "lucide-react"

import { Button } from "@/components/ui/button"
import { apiTry } from "@/lib/api"

type UnreadSummary = { unread: { all: number } }

/** 顶栏通知入口：轮询未读数，回到页面时立即刷新一次。 */
export function NotificationBell() {
  const [unread, setUnread] = useState(0)

  useEffect(() => {
    let cancelled = false
    const load = () => {
      void apiTry<UnreadSummary>("/notifications/summary").then((result) => {
        if (cancelled || !result || result.code !== 0 || !result.data?.unread) return
        setUnread(result.data.unread.all ?? 0)
      })
    }
    load()
    const timer = window.setInterval(load, 60000)
    const onVisible = () => {
      if (document.visibilityState === "visible") load()
    }
    document.addEventListener("visibilitychange", onVisible)
    return () => {
      cancelled = true
      window.clearInterval(timer)
      document.removeEventListener("visibilitychange", onVisible)
    }
  }, [])

  return (
    <Button
      variant="ghost"
      size="icon"
      aria-label={unread > 0 ? `查看通知，${unread} 条未读` : "查看通知"}
      className="relative"
      render={<Link href="/system/notifications" />}
    >
      <Bell />
      {unread > 0 ? (
        <span className="absolute right-1 top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-rose-500 px-1 text-[10px] font-medium leading-none text-white">
          {unread > 99 ? "99+" : unread}
        </span>
      ) : null}
    </Button>
  )
}
