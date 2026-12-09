"use client"

import Link from "next/link"
import { useSearchParams } from "next/navigation"
import { useCallback, useEffect, useState } from "react"
import { ArrowRight, ExternalLink, Loader2, Store } from "lucide-react"
import { toast } from "sonner"
import { usePermissions } from "@/components/layout/permissions-context"
import { Button } from "@/components/ui/button"
import { api } from "@/lib/api"
import { cn } from "@/lib/utils"

type Platform = {
  id: number
  code: string
  name: string
  enabled: boolean
  capabilities: { mode?: string; automation_enabled?: boolean; oauth?: boolean }
  account_count: number
}
type Account = {
  id: number
  name: string
  platform: string
  status: string
  health: string
  currency: string
  market: string | null
  token_expires_at: string | null
}
type EbayHealthPayload = {
  success?: boolean
  message?: string
  data?: {
    ru_name?: string | null
    oauth_sign_in_configured?: boolean
    user_authorized?: boolean
  }
}
type EbaySetup = {
  callback_url: string
  ru_name: string
  oauth_success_redirect: string
  hint: string
}

export function PlatformWorkspace() {
  const permissions = usePermissions()
  const searchParams = useSearchParams()
  const canAuthorize = permissions.includes("account.authorize")
  const [platforms, setPlatforms] = useState<Platform[]>([])
  const [accounts, setAccounts] = useState<Account[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")
  const [ebayHealth, setEbayHealth] = useState<EbayHealthPayload | null>(null)
  const [ebaySetup, setEbaySetup] = useState<EbaySetup | null>(null)
  const [connecting, setConnecting] = useState(false)

  const ebayAccounts = accounts.filter((row) => row.platform === "eBay" || row.platform.toLowerCase() === "ebay")

  const load = useCallback(() => {
    setLoading(true)
    return Promise.all([
      api<{ items: Platform[] }>("/platforms"),
      api<{ items: Account[] }>("/platforms/accounts"),
      api<EbayHealthPayload>("/platforms/ebay/health").catch(() => null),
    ])
      .then(([platformResult, accountResult, healthResult]) => {
        if (platformResult.code !== 0 || accountResult.code !== 0) {
          setError(platformResult.message || accountResult.message)
          return
        }
        setPlatforms(platformResult.data.items)
        setAccounts(accountResult.data.items)
        if (healthResult && healthResult.code === 0) setEbayHealth(healthResult.data as EbayHealthPayload)
        setError("")
      })
      .catch(() => setError("无法加载店铺账号。"))
      .finally(() => setLoading(false))
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  useEffect(() => {
    const oauth = searchParams.get("ebay_oauth")
    if (!oauth) return
    const message = searchParams.get("message")
    const shop = searchParams.get("shop")
    if (oauth === "success") {
      toast.success(shop ? `eBay 店铺「${decodeURIComponent(shop)}」授权成功` : "eBay 卖家授权成功")
      void load()
    } else if (oauth === "error") {
      toast.error(message ? decodeURIComponent(message) : "eBay 授权失败")
    }
    if (typeof window !== "undefined") {
      const url = new URL(window.location.href)
      url.searchParams.delete("ebay_oauth")
      url.searchParams.delete("message")
      url.searchParams.delete("shop")
      url.searchParams.delete("account_id")
      window.history.replaceState({}, "", url.pathname + url.search)
    }
  }, [load, searchParams])

  useEffect(() => {
    if (!ebayAccounts.length) return
    api<EbaySetup>(`/platforms/ebay/oauth/setup?account_id=${ebayAccounts[0].id}`)
      .then((result) => {
        if (result.code === 0 && result.data) setEbaySetup(result.data)
      })
      .catch(() => {})
  }, [ebayAccounts])

  async function connectEbay(accountId: number) {
    if (!canAuthorize) {
      toast.error("无店铺授权权限")
      return
    }
    setConnecting(true)
    try {
      const result = await api<{ authorize_url: string }>(`/platforms/ebay/oauth/authorize-url?account_id=${accountId}`)
      if (result.code !== 0 || !result.data?.authorize_url) {
        toast.error(result.message || "无法获取授权链接")
        return
      }
      window.location.href = result.data.authorize_url
    } catch {
      toast.error("无法连接授权服务")
    } finally {
      setConnecting(false)
    }
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="text-xs font-medium text-muted-foreground">渠道与刊登</p>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight">店铺账号</h1>
          <p className="mt-2 text-sm text-muted-foreground">上架前先确认目标平台、店铺授权和发布方式。</p>
        </div>
        <Link href="/publishing" className="inline-flex items-center gap-1.5 rounded-md border px-3 py-2 text-sm hover:bg-muted">
          前往多平台挂售
          <ArrowRight className="size-4" />
        </Link>
      </div>
      {error ? <p className="rounded-xl border p-6 text-sm text-destructive">{error}</p> : null}
      {loading ? (
        <p className="rounded-xl border p-10 text-center text-sm text-muted-foreground">正在加载...</p>
      ) : (
        <>
          {ebayAccounts.length ? (
            <section className="rounded-xl border bg-card p-5">
              <h2 className="text-sm font-semibold">eBay 沙箱授权</h2>
              <p className="mt-1 text-xs text-muted-foreground">
                {ebayHealth?.message || "检查应用凭据与卖家 OAuth 状态。"}
              </p>
              <EbayOAuthMeta health={ebayHealth} setup={ebaySetup} />
              <div className="mt-4 flex flex-wrap gap-2">
                {ebayAccounts.map((account) => (
                  <Button
                    key={account.id}
                    type="button"
                    size="sm"
                    disabled={connecting || !canAuthorize || ebayHealth?.data?.user_authorized}
                    onClick={() => void connectEbay(account.id)}
                  >
                    {connecting ? <Loader2 className="size-4 animate-spin" /> : null}
                    {ebayHealth?.data?.user_authorized ? "卖家已授权" : `授权 ${account.name}`}
                  </Button>
                ))}
                <Button type="button" size="sm" variant="outline" onClick={() => void load()}>
                  刷新状态
                </Button>
              </div>
            </section>
          ) : null}
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
            {platforms.map((platform) => (
              <section key={platform.id} className="rounded-xl border bg-card p-5">
                <span className="flex size-10 items-center justify-center rounded-lg bg-muted">
                  <Store className="size-5" />
                </span>
                <h2 className="mt-4 text-base font-semibold">{platform.name}</h2>
                <p className="mt-1 text-xs text-muted-foreground">
                  {platform.capabilities.mode === "manual" ? "人工发布模式" : "接口发布模式"}
                </p>
                <div className="mt-5 flex items-center justify-between border-t pt-4 text-sm">
                  <span className="text-muted-foreground">已接入店铺</span>
                  <span className="font-semibold tabular-nums">{platform.account_count}</span>
                </div>
                <p className="mt-2 text-xs text-muted-foreground">
                  {platform.capabilities.automation_enabled ? "自动发布已启用" : "自动发布尚未启用"}
                </p>
              </section>
            ))}
          </div>
          <section className="overflow-hidden rounded-xl border bg-card">
            <div className="border-b px-5 py-4">
              <h2 className="text-sm font-semibold">店铺列表</h2>
              <p className="mt-1 text-xs text-muted-foreground">仅显示实际接入的店铺，不展示授权密钥。</p>
            </div>
            {accounts.length ? (
              <div className="divide-y">
                {accounts.map((account) => (
                  <div key={account.id} className="flex flex-wrap items-center justify-between gap-3 px-5 py-4 text-sm">
                    <div>
                      <p className="font-medium">{account.name}</p>
                      <p className="mt-1 text-xs text-muted-foreground">
                        {account.platform} · {account.market || "默认市场"} · {account.currency}
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center gap-2 text-xs">
                      <span className="rounded-md border px-2 py-1">{account.status === "enabled" ? "已启用" : "未启用"}</span>
                      <span
                        className={cn(
                          "rounded-md border px-2 py-1",
                          account.health === "healthy" ? "text-emerald-700 dark:text-emerald-400" : "",
                        )}
                      >
                        {account.health === "healthy" ? "连接正常" : "连接待检查"}
                      </span>
                      {account.platform === "eBay" && canAuthorize && !ebayHealth?.data?.user_authorized ? (
                        <Button type="button" size="sm" variant="outline" className="h-7 text-xs" onClick={() => void connectEbay(account.id)}>
                          卖家授权
                        </Button>
                      ) : null}
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="flex min-h-48 flex-col items-center justify-center text-center">
                <Store className="size-7 text-muted-foreground" />
                <p className="mt-3 text-sm font-medium">尚未接入店铺</p>
                <p className="mt-1 max-w-sm text-xs leading-5 text-muted-foreground">
                  平台账号、授权与字段映射接入后，店铺会出现在这里，并可在上架工作台选择。
                </p>
              </div>
            )}
          </section>
        </>
      )}
    </div>
  )
}

function EbayOAuthMeta({ health, setup }: { health: EbayHealthPayload | null; setup: EbaySetup | null }) {
  if (!health?.data && !setup) return null
  return (
    <dl className="mt-3 grid gap-2 text-xs text-muted-foreground">
      {health?.data?.ru_name ? (
        <div>
          <dt className="inline font-medium text-foreground">RuName：</dt>
          <dd className="inline font-mono">{health.data.ru_name}</dd>
        </div>
      ) : null}
      {setup?.callback_url ? (
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-medium text-foreground">回调地址（填到 eBay Developer）：</span>
          <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-[11px]">{setup.callback_url}</code>
          <a href={setup.callback_url} className="inline-flex items-center gap-1 underline" target="_blank" rel="noreferrer">
            打开
            <ExternalLink className="size-3" />
          </a>
        </div>
      ) : null}
      {setup?.hint ? <p className="leading-relaxed">{setup.hint}</p> : null}
    </dl>
  )
}