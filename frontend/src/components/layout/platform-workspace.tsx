"use client"

import Link from "next/link"
import { useEffect, useState } from "react"
import { ArrowRight, Store } from "lucide-react"
import { api } from "@/lib/api"

type Platform = { id: number; code: string; name: string; enabled: boolean; capabilities: { mode?: string; automation_enabled?: boolean; oauth?: boolean }; account_count: number }
type Account = { id: number; name: string; platform: string; status: string; health: string; currency: string; market: string | null; token_expires_at: string | null }

export function PlatformWorkspace() {
  const [platforms, setPlatforms] = useState<Platform[]>([])
  const [accounts, setAccounts] = useState<Account[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")

  useEffect(() => {
    let cancelled = false
    Promise.all([api<{ items: Platform[] }>("/platforms"), api<{ items: Account[] }>("/platforms/accounts")])
      .then(([platformResult, accountResult]) => {
        if (cancelled) return
        if (platformResult.code !== 0 || accountResult.code !== 0) { setError(platformResult.message || accountResult.message); return }
        setPlatforms(platformResult.data.items)
        setAccounts(accountResult.data.items)
      })
      .catch(() => { if (!cancelled) setError("无法加载店铺账号。") })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [])

  return <div className="space-y-5"><div className="flex flex-wrap items-end justify-between gap-3"><div><p className="text-xs font-medium text-muted-foreground">渠道与刊登</p><h1 className="mt-1 text-2xl font-semibold tracking-tight">店铺账号</h1><p className="mt-2 text-sm text-muted-foreground">上架前先确认目标平台、店铺授权和发布方式。</p></div><Link href="/publishing" className="inline-flex items-center gap-1.5 rounded-md border px-3 py-2 text-sm hover:bg-muted">前往多平台上架<ArrowRight className="size-4" /></Link></div>
    {error ? <p className="rounded-xl border p-6 text-sm text-destructive">{error}</p> : loading ? <p className="rounded-xl border p-10 text-center text-sm text-muted-foreground">正在加载...</p> : <><div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">{platforms.map((platform) => <section key={platform.id} className="rounded-xl border bg-card p-5"><span className="flex size-10 items-center justify-center rounded-lg bg-muted"><Store className="size-5" /></span><h2 className="mt-4 text-base font-semibold">{platform.name}</h2><p className="mt-1 text-xs text-muted-foreground">{platform.capabilities.mode === "manual" ? "人工发布模式" : "接口发布模式"}</p><div className="mt-5 flex items-center justify-between border-t pt-4 text-sm"><span className="text-muted-foreground">已接入店铺</span><span className="font-semibold tabular-nums">{platform.account_count}</span></div><p className="mt-2 text-xs text-muted-foreground">{platform.capabilities.automation_enabled ? "自动发布已启用" : "自动发布尚未启用"}</p></section>)}</div><section className="overflow-hidden rounded-xl border bg-card"><div className="border-b px-5 py-4"><h2 className="text-sm font-semibold">店铺列表</h2><p className="mt-1 text-xs text-muted-foreground">仅显示实际接入的店铺，不展示授权密钥。</p></div>{accounts.length ? <div className="divide-y">{accounts.map((account) => <div key={account.id} className="flex flex-wrap items-center justify-between gap-3 px-5 py-4 text-sm"><div><p className="font-medium">{account.name}</p><p className="mt-1 text-xs text-muted-foreground">{account.platform} · {account.market || "默认市场"} · {account.currency}</p></div><div className="flex gap-2 text-xs"><span className="rounded-md border px-2 py-1">{account.status === "enabled" ? "已启用" : "未启用"}</span><span className="rounded-md border px-2 py-1">{account.health === "healthy" ? "连接正常" : "连接待检查"}</span></div></div>)}</div> : <div className="flex min-h-48 flex-col items-center justify-center text-center"><Store className="size-7 text-muted-foreground" /><p className="mt-3 text-sm font-medium">尚未接入店铺</p><p className="mt-1 max-w-sm text-xs leading-5 text-muted-foreground">平台账号、授权与字段映射接入后，店铺会出现在这里，并可在上架工作台选择。</p></div>}</section></>}
  </div>
}
