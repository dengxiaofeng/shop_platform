"use client"

import { useSearchParams } from "next/navigation"
import { useCallback, useEffect, useState, type FormEvent } from "react"
import { ExternalLink, Loader2, Plus, RefreshCw, Store } from "lucide-react"
import { toast } from "sonner"
import { usePermissions } from "@/components/layout/permissions-context"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { api, apiTry } from "@/lib/api"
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
  platform_code: string
  status: string
  health: string
  currency: string
  market: string | null
  environment: string | null
  user_authorized: boolean | null
  token_expires_at: string | null
}
type EbayPolicyOption = { id: string; name: string }
type EbayListingSetup = {
  marketplace_id: string
  user_authorized: boolean
  ready_for_listing: boolean
  fetch_error: string | null
  configured: Record<string, string>
  checks: Record<
    string,
    { label: string; configured: boolean; valid: boolean | null; name: string | null; policy_id: string | null }
  >
  policies: { fulfillment: EbayPolicyOption[]; payment: EbayPolicyOption[]; return: EbayPolicyOption[] }
}
type EbayEnvironmentSetup = {
  ru_name: string
  callback_base_url: string
  callback_url: string
  user_authorized: boolean
}

type EbaySetup = {
  callback_url: string
  ru_name: string
  environment?: string
  environments?: Record<string, EbayEnvironmentSetup>
  oauth_success_redirect: string
  hint: string
  ebay_listing_setup?: EbayListingSetup
}

type AccountFormState = {
  platform_code: string
  shop_name: string
  environment: string
  external_shop_id: string
  market: string
  currency: string
  app_id: string
  cert_id: string
  dev_id: string
  ru_name: string
  callback_base_url: string
  base_url: string
  token: string
  webhook_secret: string
  erp_header_name: string
  merchant_header_name: string
  erp_secret: string
  merchant_secret: string
  fulfillment_policy_id: string
  payment_policy_id: string
  return_policy_id: string
}

function configItemValue(items: { key: string; value: string }[], key: string) {
  return items.find((item) => item.key === key)?.value ?? ""
}

function ebayPolicyStatus(key: string, check: EbayListingSetup["checks"][string] | undefined) {
  if (!check?.configured) return { text: "未配置", ok: false }
  if (check.valid === true) return { text: check.name ? `已匹配 · ${check.name}` : "已匹配", ok: true }
  if (check.valid === false) return { text: "ID 无效或不在当前账号", ok: false }
  if (check.policy_id) return { text: "已保存（待远端核对）", ok: true }
  return { text: "已保存（待与 eBay 远端核对）", ok: true }
}

type EbayBootstrapResult = {
  marketplace_id?: string
  config?: Record<string, string>
  policies?: Record<string, { id?: string; name?: string; created?: boolean }>
  ebay_listing_setup?: EbayListingSetup
}

function sanitizePolicyFetchError(message: string | null | undefined): string | null {
  const text = (message || "").trim()
  if (!text) return null
  if (
    text.includes("was not found on the server") ||
    text.includes("接口不存在") ||
    text.includes("API 路由未找到") ||
    text.includes("资源不存在")
  ) {
    return null
  }
  return text
}

function ebayPoliciesConfigured(setup: EbayListingSetup) {
  return (
    setup.checks.fulfillment_policy_id?.configured &&
    setup.checks.payment_policy_id?.configured &&
    setup.checks.return_policy_id?.configured
  )
}

function buildEbayListingSetupFromAccountConfig(
  config: AccountConfig,
  options?: { fetch_error?: string | null; policies?: EbayListingSetup["policies"] },
): EbayListingSetup {
  const get = (key: string) => configItemValue(config.config_items, key)
  const marketplaceId = get("marketplace_id") || "EBAY_US"
  const policyDefs = [
    ["fulfillment_policy_id", "配送（运费）政策"],
    ["payment_policy_id", "付款政策"],
    ["return_policy_id", "退货政策"],
  ] as const
  const checks: EbayListingSetup["checks"] = {}
  for (const [key, label] of policyDefs) {
    const policyId = get(key)
    const nameKey = key.replace(/_id$/, "_name") as
      | "fulfillment_policy_name"
      | "payment_policy_name"
      | "return_policy_name"
    const storedName = get(nameKey)
    checks[key] = {
      label,
      configured: Boolean(policyId),
      valid: policyId && storedName ? true : null,
      name: storedName || null,
      policy_id: policyId || null,
    }
  }
  const configured: Record<string, string> = {
    fulfillment_policy_id: get("fulfillment_policy_id"),
    payment_policy_id: get("payment_policy_id"),
    return_policy_id: get("return_policy_id"),
    marketplace_id: marketplaceId,
    merchant_location_key: get("merchant_location_key"),
    condition: get("condition"),
  }
  // 刊登类目由挂售表单按商品选择，店铺配置不固定类目
  const ready =
    Boolean(get("fulfillment_policy_id")) &&
    Boolean(get("payment_policy_id")) &&
    Boolean(get("return_policy_id"))
  const policiesOk =
    Boolean(get("fulfillment_policy_id")) && Boolean(get("payment_policy_id")) && Boolean(get("return_policy_id"))
  const fetchError = policiesOk ? null : sanitizePolicyFetchError(options?.fetch_error)
  return {
    marketplace_id: marketplaceId,
    user_authorized: config.credentials.user_authorized,
    ready_for_listing: ready,
    fetch_error: fetchError,
    configured,
    checks,
    policies: options?.policies ?? { fulfillment: [], payment: [], return: [] },
  }
}

function isEbayListingSetup(value: unknown): value is EbayListingSetup {
  if (!value || typeof value !== "object") return false
  const row = value as EbayListingSetup
  return typeof row.marketplace_id === "string" && row.checks != null && row.policies != null
}

function buildEbayListingSetupFromBootstrap(data: EbayBootstrapResult): EbayListingSetup | null {
  if (isEbayListingSetup(data.ebay_listing_setup)) return data.ebay_listing_setup
  const cfg = data.config ?? {}
  const policies = data.policies ?? {}
  const toOptions = (kind: "fulfillment" | "payment" | "return") => {
    const row = policies[kind]
    if (!row?.id) return []
    return [{ id: row.id, name: row.name || row.id }]
  }
  const checks: EbayListingSetup["checks"] = {
    fulfillment_policy_id: {
      label: "配送（运费）政策",
      configured: Boolean(cfg.fulfillment_policy_id),
      valid: true,
      name: policies.fulfillment?.name || null,
      policy_id: cfg.fulfillment_policy_id || null,
    },
    payment_policy_id: {
      label: "付款政策",
      configured: Boolean(cfg.payment_policy_id),
      valid: true,
      name: policies.payment?.name || null,
      policy_id: cfg.payment_policy_id || null,
    },
    return_policy_id: {
      label: "退货政策",
      configured: Boolean(cfg.return_policy_id),
      valid: true,
      name: policies.return?.name || null,
      policy_id: cfg.return_policy_id || null,
    },
  }
  const policyReady =
    checks.fulfillment_policy_id.configured && checks.payment_policy_id.configured && checks.return_policy_id.configured
  return {
    marketplace_id: data.marketplace_id || "EBAY_US",
    user_authorized: true,
    ready_for_listing: policyReady,
    fetch_error: null,
    configured: {
      fulfillment_policy_id: cfg.fulfillment_policy_id || "",
      payment_policy_id: cfg.payment_policy_id || "",
      return_policy_id: cfg.return_policy_id || "",
      marketplace_id: data.marketplace_id || "EBAY_US",
      merchant_location_key: "",
      condition: "",
    },
    checks,
    policies: {
      fulfillment: toOptions("fulfillment"),
      payment: toOptions("payment"),
      return: toOptions("return"),
    },
  }
}
type AccountEnvironment = {
  app_id?: string
  cert_id?: string
  dev_id?: string
  ru_name?: string
  callback_base_url?: string
  user_authorized?: boolean
  listing?: Record<string, string>
  base_url?: string
  erp_header_name?: string
  merchant_header_name?: string
  erp_secret?: string
  merchant_secret?: string
}

const FEN95_BASE_URLS: Record<string, string> = {
  sandbox: "http://t1.95fenapp.com",
  production: "https://www.95fenapp.com",
}

const FEN95_CALLBACKS = [
  { label: "买家下单", url: "https://www.usedluxury.cn/api/v1/platforms/fen95/callback/order/create" },
  { label: "买家支付成功", url: "https://www.usedluxury.cn/api/v1/platforms/fen95/callback/order/paid" },
  { label: "买家取消订单", url: "https://www.usedluxury.cn/api/v1/platforms/fen95/callback/order/cancel" },
  { label: "买家退款", url: "https://www.usedluxury.cn/api/v1/platforms/fen95/callback/order/refund" },
  { label: "审核结果通知", url: "https://www.usedluxury.cn/api/v1/platforms/fen95/callback/audit/result" },
  { label: "卖家发货通知", url: "https://www.usedluxury.cn/api/v1/platforms/fen95/callback/seller/ship" },
  { label: "平台发货通知", url: "https://www.usedluxury.cn/api/v1/platforms/fen95/callback/platform/ship" },
  { label: "售后订单推送", url: "https://www.usedluxury.cn/api/v1/platforms/fen95/callback/aftersale/push" },
] as const

type AccountConfig = {
  id: number
  shop_name: string
  platform: { code: string; name: string }
  external_shop_id: string
  status: string
  health: string
  currency: string
  market: string | null
  environment: string | null
  environment_label: string | null
  token_expires_at: string | null
  last_synced_at: string | null
  created_at: string | null
  updated_at: string | null
  credentials: {
    has_credentials: boolean
    hint: string | null
    error: string | null
    user_authorized: boolean
    items: { label: string; value: string }[]
  }
  config_items: { key: string; label: string; value: string }[]
  ebay_listing_setup?: EbayListingSetup
  environments?: Record<string, AccountEnvironment> | null
}

function environmentLabel(value: string | null | undefined, platformCode?: string) {
  if (!value) return null
  if (value === "production") return "生产环境"
  if (value === "sandbox") return platformCode === "fen95" ? "测试环境" : "沙箱环境"
  return value
}

function formatTime(value: string | null | undefined) {
  if (!value) return "—"
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString("zh-CN", { hour12: false })
}

// 店铺账号页屏蔽的平台：红布林店铺不展示，数据与授权保留
const HIDDEN_PLATFORM_CODES = new Set(["hongbulin"])
const HEALTH_CHECK_PLATFORMS = new Set(["fen95", "wechat_mp", "ebay"])

function healthView(status: string) {
  if (status === "healthy") return { label: "连接正常", className: "text-emerald-700 dark:text-emerald-400" }
  if (status === "down") return { label: "连接异常", className: "text-destructive" }
  return { label: "连接待检查", className: "" }
}

export function PlatformWorkspace() {
  const permissions = usePermissions()
  const searchParams = useSearchParams()
  const canAuthorize = permissions.includes("account.authorize")
  const [platforms, setPlatforms] = useState<Platform[]>([])
  const [accounts, setAccounts] = useState<Account[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")
  const [editSetup, setEditSetup] = useState<EbaySetup | null>(null)
  const [editAuthorized, setEditAuthorized] = useState(false)
  const [connecting, setConnecting] = useState(false)
  const [healthChecking, setHealthChecking] = useState<Record<number, boolean>>({})
  const [detailOpen, setDetailOpen] = useState(false)
  const [detail, setDetail] = useState<AccountConfig | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [detailSetup, setDetailSetup] = useState<EbaySetup | null>(null)
  const [formOpen, setFormOpen] = useState(false)
  const [editingId, setEditingId] = useState<number | null>(null)
  const [formSaving, setFormSaving] = useState(false)
  const [listingSetup, setListingSetup] = useState<EbayListingSetup | null>(null)
  const [detailListingSetup, setDetailListingSetup] = useState<EbayListingSetup | null>(null)
  const [listingSetupLoading, setListingSetupLoading] = useState(false)
  const [savedCredentials, setSavedCredentials] = useState<{ token: string | null; webhookSecret: string | null; erpSecret: string | null; merchantSecret: string | null }>({ token: null, webhookSecret: null, erpSecret: null, merchantSecret: null })
  const [environmentConfigs, setEnvironmentConfigs] = useState<Record<string, AccountEnvironment>>({})
  const [form, setForm] = useState<AccountFormState>({
    platform_code: "ebay",
    shop_name: "",
    environment: "sandbox",
    external_shop_id: "",
    market: "US",
    currency: "USD",
    app_id: "",
    cert_id: "",
    dev_id: "",
    ru_name: "",
    callback_base_url: "",
    base_url: "",
    token: "",
    webhook_secret: "",
    erp_header_name: "",
    merchant_header_name: "",
    erp_secret: "",
    merchant_secret: "",
    fulfillment_policy_id: "",
    payment_policy_id: "",
    return_policy_id: "",
  })

  async function checkAccountHealth(accountId: number, options?: { silent?: boolean }) {
    setHealthChecking((current) => ({ ...current, [accountId]: true }))
    try {
      const result = await apiTry<{ account_id: number; health: string; message: string }>(
        `/platforms/accounts/${accountId}/health`,
        { method: "POST", body: "{}" },
      )
      const nextHealth = result?.code === 0 ? result.data?.health || "healthy" : "down"
      if (result?.code === 0) {
        if (!options?.silent) toast.success(result.data?.message || "连接正常")
      } else if (!options?.silent) {
        toast.error(result?.message || "连接检测失败")
      }
      setAccounts((current) =>
        current.map((item) => (item.id === accountId ? { ...item, health: nextHealth } : item)),
      )
      setDetail((current) => (current && current.id === accountId ? { ...current, health: nextHealth } : current))
      return nextHealth === "healthy"
    } finally {
      setHealthChecking((current) => {
        const next = { ...current }
        delete next[accountId]
        return next
      })
    }
  }

  const load = useCallback(() => {
    setLoading(true)
    return Promise.all([
      api<{ items: Platform[] }>("/platforms"),
      api<{ items: Account[] }>("/platforms/accounts"),
    ])
      .then(([platformResult, accountResult]) => {
        if (platformResult.code !== 0 || accountResult.code !== 0) {
          setError(platformResult.message || accountResult.message)
          return
        }
        const visibleAccounts = accountResult.data.items.filter(
          (item) => !HIDDEN_PLATFORM_CODES.has(item.platform_code),
        )
        setPlatforms(platformResult.data.items.filter((item) => !HIDDEN_PLATFORM_CODES.has(item.code)))
        setAccounts(visibleAccounts)
        setError("")
        for (const account of visibleAccounts) {
          if (
            account.status === "enabled" &&
            account.health !== "healthy" &&
            HEALTH_CHECK_PLATFORMS.has(account.platform_code)
          ) {
            void checkAccountHealth(account.id, { silent: true })
          }
        }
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
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "无法连接授权服务")
    } finally {
      setConnecting(false)
    }
  }

  async function bootstrapEbayPolicies(accountId: number) {
    setListingSetupLoading(true)
    try {
      const result = await api<EbayBootstrapResult>(`/platforms/accounts/${accountId}/ebay/policies/bootstrap`, {
        method: "POST",
        body: "{}",
      })
      if (result.code !== 0) {
        toast.error(result.message || "创建 Business Policies 失败")
        return null
      }
      toast.success("已创建/绑定 eBay Business Policies")
      const fromBootstrap = result.data ? buildEbayListingSetupFromBootstrap(result.data) : null
      if (fromBootstrap) return fromBootstrap
      return await fetchEbayListingSetup(accountId, { silent: true })
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "创建 Business Policies 失败")
      return null
    } finally {
      setListingSetupLoading(false)
    }
  }

  function normalizeRemoteListingSetup(setup: EbayListingSetup): EbayListingSetup {
    const fetchError = sanitizePolicyFetchError(setup.fetch_error)
    if (ebayPoliciesConfigured(setup) && fetchError) {
      return { ...setup, fetch_error: null }
    }
    return { ...setup, fetch_error: fetchError }
  }

  async function fetchEbayListingSetup(accountId: number, options?: { silent?: boolean }) {
    setListingSetupLoading(true)
    const policyHeaders = { "X-Ebay-Listing-Setup": "1" }
    let lastMessage = ""
    const noteRemote = (message: string) => {
      lastMessage = sanitizePolicyFetchError(message) || lastMessage
    }
    try {
      const tryRemote = async (): Promise<EbayListingSetup | null> => {
        const oauth = await apiTry<EbaySetup>(`/platforms/ebay/oauth/setup?account_id=${accountId}&policies=1`, {
          headers: policyHeaders,
        })
        if (oauth?.code === 0 && isEbayListingSetup(oauth.data?.ebay_listing_setup)) {
          return normalizeRemoteListingSetup(oauth.data.ebay_listing_setup)
        }
        if (oauth && oauth.code !== 0) noteRemote(oauth.message)

        const detect = await apiTry<EbayListingSetup>(`/platforms/accounts/${accountId}/ebay/policies/detect`, {
          method: "POST",
          body: "{}",
          headers: policyHeaders,
        })
        if (detect?.code === 0 && isEbayListingSetup(detect.data)) {
          return normalizeRemoteListingSetup(detect.data)
        }
        if (detect && detect.code !== 0) noteRemote(detect.message)

        const configRemote = await apiTry<AccountConfig>(`/platforms/accounts/${accountId}/config`, {
          headers: policyHeaders,
        })
        if (configRemote?.code === 0 && isEbayListingSetup(configRemote.data?.ebay_listing_setup)) {
          return normalizeRemoteListingSetup(configRemote.data.ebay_listing_setup)
        }
        if (configRemote && configRemote.code !== 0) noteRemote(configRemote.message)

        const listing = await apiTry<EbayListingSetup>(`/platforms/accounts/${accountId}/ebay/listing-setup`)
        if (listing?.code === 0 && isEbayListingSetup(listing.data)) {
          return normalizeRemoteListingSetup(listing.data)
        }
        if (listing && listing.code !== 0) noteRemote(listing.message)
        return null
      }

      const remote = await tryRemote()
      if (remote) return remote

      const configResult = await apiTry<AccountConfig>(`/platforms/accounts/${accountId}/config`)
      if (configResult?.code === 0 && configResult.data) {
        const local = buildEbayListingSetupFromAccountConfig(configResult.data, {
          fetch_error: lastMessage,
          policies: { fulfillment: [], payment: [], return: [] },
        })
        if (ebayPoliciesConfigured(local)) {
          return local
        }
      }
      if (!options?.silent) {
        toast.error(lastMessage || "无法加载政策配置，请确认后端 API 可访问")
      }
      return null
    } catch (error) {
      const message = error instanceof Error ? error.message : "无法连接政策检测服务"
      if (!options?.silent) toast.error(message)
      return null
    } finally {
      setListingSetupLoading(false)
    }
  }

  async function openAccountDetail(accountId: number) {
    setDetailOpen(true)
    setDetailLoading(true)
    setDetail(null)
    setDetailSetup(null)
    setDetailListingSetup(null)
    try {
      const [result, setupResult] = await Promise.all([
        api<AccountConfig>(`/platforms/accounts/${accountId}/config`),
        api<EbaySetup>(`/platforms/ebay/oauth/setup?account_id=${accountId}`).catch(() => null),
      ])
      if (result.code !== 0 || !result.data) {
        toast.error(result.message || "无法加载店铺配置")
        setDetailOpen(false)
        return
      }
      setDetail(result.data)
      if (setupResult && setupResult.code === 0 && setupResult.data) setDetailSetup(setupResult.data)
      if (result.data.platform.code === "ebay") {
        setDetailListingSetup(buildEbayListingSetupFromAccountConfig(result.data))
        void fetchEbayListingSetup(accountId, { silent: true }).then((listing) => {
          if (listing) setDetailListingSetup(listing)
        })
      }
    } catch {
      toast.error("无法加载店铺配置")
      setDetailOpen(false)
    } finally {
      setDetailLoading(false)
    }
  }

  function resetForm() {
    setEditingId(null)
    setFormSaving(false)
    setListingSetup(null)
    setSavedCredentials({ token: null, webhookSecret: null, erpSecret: null, merchantSecret: null })
    setEnvironmentConfigs({})
    setForm({
      platform_code: "ebay",
      shop_name: "",
      environment: "sandbox",
      external_shop_id: "",
      market: "US",
      currency: "USD",
      app_id: "",
      cert_id: "",
      dev_id: "",
      ru_name: "",
      callback_base_url: "",
      base_url: "",
      token: "",
      webhook_secret: "",
      erp_header_name: "",
      merchant_header_name: "",
      erp_secret: "",
      merchant_secret: "",
      fulfillment_policy_id: "",
      payment_policy_id: "",
      return_policy_id: "",
    })
  }

  function selectPlatform(platformCode: string) {
    setForm((current) => {
      const currentBaseIsFen95Default = Object.values(FEN95_BASE_URLS).includes(current.base_url)
      const nextBaseUrl =
        platformCode === "fen95"
          ? !current.base_url || currentBaseIsFen95Default
            ? FEN95_BASE_URLS[current.environment] || FEN95_BASE_URLS.sandbox
            : current.base_url
          : currentBaseIsFen95Default
            ? ""
            : current.base_url
      return {
        ...current,
        platform_code: platformCode,
        currency: platformCode === "ebay" ? "USD" : "CNY",
        market: platformCode === "ebay" ? "US" : "",
        base_url: nextBaseUrl,
      }
    })
  }

  function openCreateAccount() {
    resetForm()
    setFormOpen(true)
  }

  async function openEditAccount(accountId: number) {
    resetForm()
    setEditingId(accountId)
    setFormOpen(true)
    setEditSetup(null)
    setEditAuthorized(false)
    setListingSetup(null)
    try {
      const [result, setupResult] = await Promise.all([
        api<AccountConfig>(`/platforms/accounts/${accountId}/config`),
        api<EbaySetup>(`/platforms/ebay/oauth/setup?account_id=${accountId}`).catch(() => null),
      ])
      if (result.code !== 0 || !result.data) {
        toast.error(result.message || "无法加载店铺配置")
        setFormOpen(false)
        return
      }
      const row = result.data
      const credItem = (label: string) => row.credentials.items.find((item) => item.label === label)?.value ?? null
      setSavedCredentials({
        token: credItem("Token"),
        webhookSecret: credItem("Webhook Secret"),
        erpSecret: credItem("ERP 密钥"),
        merchantSecret: credItem("商家密钥"),
      })
      setEnvironmentConfigs(row.environments ?? {})
      setEditAuthorized(row.credentials.user_authorized)
      if (setupResult && setupResult.code === 0 && setupResult.data) setEditSetup(setupResult.data)
      setForm({
        platform_code: row.platform.code,
        shop_name: row.shop_name,
        environment: row.environment || (row.platform.code === "wechat_mp" ? "production" : "sandbox"),
        external_shop_id: row.external_shop_id,
        market: row.market || "",
        currency: row.currency || "",
        app_id: credItem("App ID") ?? "",
        cert_id: credItem("Cert ID") ?? "",
        dev_id: credItem("Dev ID") ?? "",
        ru_name: configItemValue(row.config_items, "ru_name"),
        callback_base_url: configItemValue(row.config_items, "callback_base_url"),
        base_url: configItemValue(row.config_items, "base_url"),
        token: "",
        webhook_secret: "",
        erp_header_name: configItemValue(row.config_items, "erp_header_name") || credItem("ERP 标识") || "",
        merchant_header_name: configItemValue(row.config_items, "merchant_header_name") || credItem("商家标识") || "",
        // 95 分密钥完整回显已有值，编辑时可直接查看修改
        erp_secret: credItem("ERP 密钥") ?? "",
        merchant_secret: credItem("商家密钥") ?? "",
        fulfillment_policy_id: configItemValue(row.config_items, "fulfillment_policy_id"),
        payment_policy_id: configItemValue(row.config_items, "payment_policy_id"),
        return_policy_id: configItemValue(row.config_items, "return_policy_id"),
      })
      if (row.platform.code === "ebay" && row.credentials.user_authorized) {
        const listing = await fetchEbayListingSetup(accountId)
        if (listing) setListingSetup(listing)
      }
    } catch {
      toast.error("无法加载店铺配置")
      setFormOpen(false)
    }
  }

  function switchEnvironment(next: string) {
    if (next === form.environment) return
    const target = environmentConfigs[next]
    if (form.platform_code === "fen95") {
      setEnvironmentConfigs((current) => ({
        ...current,
        [form.environment]: {
          ...current[form.environment],
          base_url: form.base_url,
          erp_header_name: form.erp_header_name,
          merchant_header_name: form.merchant_header_name,
          erp_secret: form.erp_secret,
          merchant_secret: form.merchant_secret,
        },
      }))
      setForm((current) => ({
        ...current,
        environment: next,
        base_url: target?.base_url || FEN95_BASE_URLS[next] || "",
        erp_header_name: target?.erp_header_name ?? "",
        merchant_header_name: target?.merchant_header_name ?? "",
        erp_secret: target?.erp_secret ?? "",
        merchant_secret: target?.merchant_secret ?? "",
      }))
      setSavedCredentials({
        token: null,
        webhookSecret: null,
        erpSecret: target?.erp_secret || null,
        merchantSecret: target?.merchant_secret || null,
      })
      return
    }
    setForm((current) => ({
      ...current,
      environment: next,
      app_id: target?.app_id ?? "",
      cert_id: target?.cert_id ?? "",
      dev_id: target?.dev_id ?? "",
      ru_name: target?.ru_name ?? "",
      callback_base_url: target?.callback_base_url ?? "",
      fulfillment_policy_id: target?.listing?.fulfillment_policy_id ?? "",
      payment_policy_id: target?.listing?.payment_policy_id ?? "",
      return_policy_id: target?.listing?.return_policy_id ?? "",
    }))
    setEditAuthorized(Boolean(target?.user_authorized))
    setListingSetup(null)
  }

  async function submitAccountForm(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const creating = editingId === null
    const isEbay = form.platform_code === "ebay"
    const isFen95 = form.platform_code === "fen95"
    if (!form.shop_name.trim() || !form.external_shop_id.trim()) {
      toast.error("请填写店铺名称与外部店铺 ID")
      return
    }
    if (!isEbay && !form.base_url.trim()) {
      toast.error(isFen95 ? "请填写 95分 API 基址" : "请填写小程序 API 基址")
      return
    }
    if (isEbay && creating && (!form.app_id.trim() || !form.cert_id.trim())) {
      toast.error("请填写 App ID 与 Cert ID")
      return
    }
    if (isFen95 && creating && (!form.erp_header_name.trim() || !form.erp_secret.trim())) {
      toast.error("请填写 ERP 标识与 ERP 密钥")
      return
    }
    if (form.platform_code === "wechat_mp" && creating && !form.token.trim()) {
      toast.error("请填写小程序 Token")
      return
    }
    const payload: Record<string, string> = {
      shop_name: form.shop_name.trim(),
      environment: form.environment,
      external_shop_id: form.external_shop_id.trim(),
      currency: form.currency.trim().toUpperCase(),
    }
    if (isEbay) {
      payload.platform_code = "ebay"
      payload.market = form.market.trim()
      payload.ru_name = form.ru_name.trim()
      payload.callback_base_url = form.callback_base_url.trim()
      if (form.app_id.trim()) payload.app_id = form.app_id.trim()
      if (form.cert_id.trim()) payload.cert_id = form.cert_id.trim()
      if (form.dev_id.trim()) payload.dev_id = form.dev_id.trim()
      if (form.fulfillment_policy_id.trim()) payload.fulfillment_policy_id = form.fulfillment_policy_id.trim()
      if (form.payment_policy_id.trim()) payload.payment_policy_id = form.payment_policy_id.trim()
      if (form.return_policy_id.trim()) payload.return_policy_id = form.return_policy_id.trim()
    } else if (isFen95) {
      payload.platform_code = "fen95"
      payload.base_url = form.base_url.trim()
      payload.erp_header_name = form.erp_header_name.trim()
      payload.merchant_header_name = form.merchant_header_name.trim()
      if (form.erp_secret.trim()) payload.erp_secret = form.erp_secret.trim()
      if (form.merchant_secret.trim()) payload.merchant_secret = form.merchant_secret.trim()
    } else {
      payload.platform_code = "wechat_mp"
      payload.base_url = form.base_url.trim()
      if (form.token.trim()) payload.token = form.token.trim()
      if (form.webhook_secret.trim()) payload.webhook_secret = form.webhook_secret.trim()
    }
    setFormSaving(true)
    try {
      const result = creating
        ? await api<{ id: number }>("/platforms/accounts", { method: "POST", body: JSON.stringify(payload) })
        : await api<{ id: number }>(`/platforms/accounts/${editingId}`, { method: "PUT", body: JSON.stringify(payload) })
      if (result.code !== 0) {
        toast.error(result.message || "保存失败")
        return
      }
      toast.success(creating ? "店铺已创建" : "店铺配置已更新")
      setFormOpen(false)
      void load()
    } catch {
      toast.error("保存失败")
    } finally {
      setFormSaving(false)
    }
  }

  const environmentChanged =
    editingId !== null &&
    form.platform_code === "ebay" &&
    Boolean(editSetup?.environment) &&
    form.environment !== editSetup?.environment

  const activeEnvSetup = editSetup?.environments?.[form.environment] ?? null
  const callbackBasePreview = form.callback_base_url.trim().replace(/\/+$/, "")
  const callbackUrl = callbackBasePreview
    ? `${callbackBasePreview}/api/v1/platforms/ebay/oauth/callback`
    : activeEnvSetup?.callback_url || editSetup?.callback_url || ""

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="text-xs font-medium text-muted-foreground">渠道与刊登</p>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight">店铺账号</h1>
          {/* <p className="mt-2 text-sm text-muted-foreground">上架前先确认目标平台、店铺授权和发布方式。</p> */}
        </div>
      </div>
      {error ? <p className="rounded-xl border p-6 text-sm text-destructive">{error}</p> : null}
      {loading ? (
        <p className="rounded-xl border p-10 text-center text-sm text-muted-foreground">正在加载...</p>
      ) : (
        <>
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
            <div className="flex flex-wrap items-center justify-between gap-3 border-b px-5 py-4">
              <div>
                <h2 className="text-sm font-semibold">店铺列表</h2>
                {/* <p className="mt-1 text-xs text-muted-foreground">仅显示实际接入的店铺，不展示授权密钥。</p> */}
              </div>
              {canAuthorize ? (
                <Button type="button" size="sm" variant="outline" onClick={openCreateAccount}>
                  <Plus className="size-4" />
                  新增店铺
                </Button>
              ) : null}
            </div>
            {accounts.length ? (
              <div className="divide-y">
                {accounts.map((account) => {
                  const health = healthView(account.health)
                  return (
                  <div key={account.id} className="flex flex-wrap items-center justify-between gap-3 px-5 py-4 text-sm">
                    <div>
                      <p className="font-medium">{account.name}</p>
                      <p className="mt-1 text-xs text-muted-foreground">
                        {account.platform} · {account.market || "默认市场"} · {account.currency}
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center gap-2 text-xs">
                      {account.environment ? (
                        <span className="rounded-md border px-2 py-1">
                          {environmentLabel(account.environment, account.platform_code)}
                        </span>
                      ) : null}
                      <span className="rounded-md border px-2 py-1">{account.status === "enabled" ? "已启用" : "未启用"}</span>
                      <span className={cn("rounded-md border px-2 py-1", health.className)}>
                        {health.label}
                      </span>
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        className="h-7 text-xs"
                        disabled={Boolean(healthChecking[account.id])}
                        onClick={() => void checkAccountHealth(account.id)}
                      >
                        {healthChecking[account.id] ? (
                          <Loader2 className="size-3.5 animate-spin" />
                        ) : (
                          <RefreshCw className="size-3.5" />
                        )}
                        检测连接
                      </Button>
                      <Button type="button" size="sm" variant="outline" className="h-7 text-xs" onClick={() => void openAccountDetail(account.id)}>
                        查看配置
                      </Button>
                      {canAuthorize ? (
                        <Button type="button" size="sm" variant="outline" className="h-7 text-xs" onClick={() => void openEditAccount(account.id)}>
                          编辑配置
                        </Button>
                      ) : null}
                      {account.platform_code === "ebay" && canAuthorize ? (
                        <Button
                          type="button"
                          size="sm"
                          variant={account.user_authorized === true ? "secondary" : "outline"}
                          className="h-7 text-xs"
                          disabled={connecting}
                          onClick={() => void connectEbay(account.id)}
                        >
                          {connecting ? <Loader2 className="size-3.5 animate-spin" /> : null}
                          {account.user_authorized === true ? "重新授权" : "卖家授权"}
                        </Button>
                      ) : null}
                    </div>
                  </div>
                  )
                })}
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

      <Dialog open={detailOpen} onOpenChange={setDetailOpen}>
        <DialogContent className="max-w-xl gap-0 p-0">
          <DialogHeader className="border-b p-5 pr-10 pb-4">
            <DialogTitle className="flex flex-wrap items-center gap-2">
              {detail?.shop_name ?? "店铺配置"}
              {detail?.environment_label || detail?.environment ? (
                <span className="rounded-md border px-2 py-0.5 text-xs font-normal text-muted-foreground">
                  {environmentLabel(detail?.environment, detail?.platform.code) || detail?.environment_label}
                </span>
              ) : null}
            </DialogTitle>
            <DialogDescription>店铺配置信息，凭据仅展示掩码。</DialogDescription>
          </DialogHeader>
          <div className="min-h-0 flex-1 space-y-5 overflow-y-auto p-5">
            {detailLoading ? (
              <p className="py-8 text-center text-sm text-muted-foreground">正在加载配置...</p>
            ) : detail ? (
              <>
                <section>
                  <h3 className="text-xs font-semibold text-muted-foreground">基础信息</h3>
                  <dl className="mt-2 grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
                    <DetailItem label="平台" value={detail.platform.name} />
                    <DetailItem
                      label="环境"
                      value={environmentLabel(detail.environment, detail.platform.code) || detail.environment_label || "—"}
                    />
                    <DetailItem label="店铺状态" value={detail.status === "enabled" ? "已启用" : "未启用"} />
                    <DetailItem label="连接状态" value={healthView(detail.health).label} />
                    <DetailItem label="市场" value={detail.market || "默认市场"} />
                    <DetailItem label="币种" value={detail.currency} />
                    <DetailItem label="外部店铺 ID" value={detail.external_shop_id} mono />
                    <DetailItem label="Token 过期" value={formatTime(detail.token_expires_at)} />
                    <DetailItem label="最近同步" value={formatTime(detail.last_synced_at)} />
                    <DetailItem label="更新时间" value={formatTime(detail.updated_at)} />
                  </dl>
                  <div className="mt-3">
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      disabled={Boolean(healthChecking[detail.id])}
                      onClick={() => void checkAccountHealth(detail.id)}
                    >
                      {healthChecking[detail.id] ? (
                        <Loader2 className="size-3.5 animate-spin" />
                      ) : (
                        <RefreshCw className="size-3.5" />
                      )}
                      检测连接
                    </Button>
                  </div>
                </section>
                <section>
                  <h3 className="text-xs font-semibold text-muted-foreground">凭据与授权</h3>
                  {detail.credentials.error ? (
                    <p className="mt-2 rounded-md border border-destructive/40 p-3 text-xs text-destructive">
                      {detail.credentials.error}
                    </p>
                  ) : null}
                  <dl className="mt-2 grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
                    {detail.credentials.items.map((item) => (
                      <DetailItem key={item.label} label={item.label} value={item.value} mono />
                    ))}
                    <DetailItem
                      label={detail.platform.code === "ebay" ? "卖家授权" : "凭据状态"}
                      value={
                        detail.platform.code === "ebay"
                          ? detail.credentials.user_authorized
                            ? "已授权"
                            : "未授权"
                          : detail.credentials.has_credentials
                            ? "已保存"
                            : "未保存"
                      }
                    />
                    {detail.credentials.hint ? <DetailItem label="凭据提示" value={detail.credentials.hint} mono /> : null}
                  </dl>
                  {detail.platform.code === "ebay" ? (
                    <div className="mt-3 space-y-2 text-xs text-muted-foreground">
                      {detailSetup?.callback_url ? (
                        <div className="flex flex-wrap items-center gap-2">
                          <span>回调地址（填到 eBay Developer）：</span>
                          <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-[11px] break-all">
                            {detailSetup.callback_url}
                          </code>
                          <a
                            href={detailSetup.callback_url}
                            className="inline-flex items-center gap-1 underline"
                            target="_blank"
                            rel="noreferrer"
                          >
                            打开
                            <ExternalLink className="size-3" />
                          </a>
                        </div>
                      ) : null}
                      {detailSetup?.hint ? <p className="leading-relaxed">{detailSetup.hint}</p> : null}
                      {canAuthorize ? (
                        <div className="mt-2 space-y-2">
                          {detail.credentials.user_authorized ? (
                            <p className="text-[11px] leading-relaxed">
                              在 eBay 开发者中心调整 Scope 或订单同步报 invalid_scope 时，请重新授权以刷新卖家 Token。
                            </p>
                          ) : null}
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            disabled={connecting}
                            onClick={() => void connectEbay(detail.id)}
                          >
                            {connecting ? <Loader2 className="size-4 animate-spin" /> : null}
                            {detail.credentials.user_authorized ? "重新授权" : "卖家授权"}
                          </Button>
                        </div>
                      ) : null}
                    </div>
                  ) : null}
                </section>
                {detail.platform.code === "ebay" ? (
                  <EbayListingPolicyPanel
                    setup={detailListingSetup}
                    loading={listingSetupLoading}
                    onDetect={detail.id ? () => void fetchEbayListingSetup(detail.id).then((row) => row && setDetailListingSetup(row)) : undefined}
                    onBootstrap={
                      // 创建沙箱政策仅限沙箱环境，生产店铺不展示
                      detail.id && canAuthorize && detail.environment !== "production"
                        ? () =>
                            void bootstrapEbayPolicies(detail.id).then((row) => {
                              if (row) setDetailListingSetup(row)
                            })
                        : undefined
                    }
                    canDetect={Boolean(detail.credentials.user_authorized)}
                  />
                ) : null}
                <section>
                  <h3 className="text-xs font-semibold text-muted-foreground">平台配置</h3>
                  {detail.config_items.length ? (
                    <dl className="mt-2 grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
                      {detail.config_items.map((item) => (
                        <DetailItem key={item.key} label={item.label} value={item.value} mono />
                      ))}
                    </dl>
                  ) : (
                    <p className="mt-2 text-xs text-muted-foreground">暂无额外配置项。</p>
                  )}
                </section>
                {detail.platform.code === "fen95" ? <Fen95CallbackPanel /> : null}
              </>
            ) : null}
          </div>
        </DialogContent>
      </Dialog>

      <Dialog open={formOpen} onOpenChange={(open) => { setFormOpen(open); if (!open) resetForm() }}>
        <DialogContent className="max-w-xl gap-0 p-0">
          <DialogHeader className="border-b p-5 pr-10 pb-4">
            <DialogTitle>{editingId === null ? "新增店铺" : "编辑店铺配置"}</DialogTitle>
            <DialogDescription>
              {editingId === null
                ? "选择平台并填写运行环境与凭据，凭据将加密保存。"
                : "凭据字段留空表示保持原值；eBay 环境变更后需要重新完成卖家授权；95分切换测试/生产环境会载入对应环境的 API 基址与凭据。"}
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={submitAccountForm} className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto p-5">
            {editingId === null ? (
              <div className="space-y-2">
                <Label htmlFor="account-platform">平台</Label>
                <select
                  id="account-platform"
                  value={form.platform_code}
                  onChange={(event) => selectPlatform(event.target.value)}
                  className="h-9 w-full rounded-md border bg-background px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
                >
                  <option value="ebay">eBay</option>
                  <option value="wechat_mp">微信小程序</option>
                  <option value="fen95">95分</option>
                </select>
              </div>
            ) : null}
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-2">
                <Label htmlFor="account-shop-name">店铺名称</Label>
                <Input
                  id="account-shop-name"
                  value={form.shop_name}
                  onChange={(event) => setForm((current) => ({ ...current, shop_name: event.target.value }))}
                  placeholder={
                    form.platform_code === "wechat_mp"
                      ? "例如 甄选商城小程序"
                      : form.platform_code === "fen95"
                        ? "例如 三奢集"
                        : "例如 eBay 生产店铺"
                  }
                  autoFocus
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="account-environment">运行环境</Label>
                <select
                  id="account-environment"
                  value={form.environment}
                  onChange={(event) => switchEnvironment(event.target.value)}
                  className="h-9 w-full rounded-md border bg-background px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
                >
                  <option value="sandbox">
                    {form.platform_code === "fen95" ? "测试环境（t1.95fenapp.com）" : "沙箱环境（Sandbox）"}
                  </option>
                  <option value="production">
                    {form.platform_code === "fen95" ? "生产环境（www.95fenapp.com）" : "生产环境（Production）"}
                  </option>
                </select>
              </div>
              <div className="space-y-2">
                <Label htmlFor="account-external-id">外部店铺 ID</Label>
                <Input
                  id="account-external-id"
                  value={form.external_shop_id}
                  onChange={(event) => setForm((current) => ({ ...current, external_shop_id: event.target.value }))}
                  placeholder={
                    form.platform_code === "wechat_mp"
                      ? "例如 mp-main"
                      : form.platform_code === "fen95"
                        ? "例如 sansheji"
                        : "例如 production-main"
                  }
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="account-currency">币种</Label>
                <Input
                  id="account-currency"
                  value={form.currency}
                  onChange={(event) => setForm((current) => ({ ...current, currency: event.target.value }))}
                  placeholder={form.platform_code === "ebay" ? "USD" : "CNY"}
                />
              </div>
              {form.platform_code === "ebay" ? (
                <>
                  <div className="space-y-2">
                    <Label htmlFor="account-ru-name">RuName</Label>
                    <Input
                      id="account-ru-name"
                      value={form.ru_name}
                      onChange={(event) => setForm((current) => ({ ...current, ru_name: event.target.value }))}
                      placeholder="eBay Sign-in 的 RuName"
                    />
                  </div>
                  <div className="space-y-2">
                    <Label htmlFor="account-market">市场</Label>
                    <Input
                      id="account-market"
                      value={form.market}
                      onChange={(event) => setForm((current) => ({ ...current, market: event.target.value }))}
                      placeholder="US"
                    />
                  </div>
                </>
              ) : (
                <div className="space-y-2 sm:col-span-2">
                  <Label htmlFor="account-base-url">API 基址</Label>
                  <Input
                    id="account-base-url"
                    value={form.base_url}
                    onChange={(event) => setForm((current) => ({ ...current, base_url: event.target.value }))}
                    placeholder={
                      form.platform_code === "fen95"
                        ? FEN95_BASE_URLS[form.environment] || "https://www.95fenapp.com"
                        : "http://127.0.0.1:5001/api/v1 或 https://<api-host>/api/v1"
                    }
                  />
                  {form.platform_code === "fen95" ? (
                    <p className="text-[11px] leading-relaxed text-muted-foreground">
                      切换测试/生产环境时自动填入对应 API 基址（测试：{FEN95_BASE_URLS.sandbox}，生产：{FEN95_BASE_URLS.production}），也可手动覆盖。
                    </p>
                  ) : null}
                </div>
              )}
            </div>
            {form.platform_code === "ebay" ? (
              <div className="rounded-lg border bg-muted/40 p-3">
                <p className="text-xs font-medium">eBay 开发者凭据</p>
                <p className="mt-1 text-xs text-muted-foreground">
                  {form.environment === "production"
                    ? "生产环境的 App ID / Cert ID 为 PRD 类型，不能包含 SBX。"
                    : "沙箱环境的 App ID / Cert ID 需为 SBX 类型。"}
                  {editingId !== null ? "留空表示不修改。" : ""}
                </p>
                <div className="mt-3 grid gap-3 sm:grid-cols-2">
                  <div className="space-y-2">
                    <Label htmlFor="account-app-id">App ID</Label>
                    <Input
                      id="account-app-id"
                      value={form.app_id}
                      onChange={(event) => setForm((current) => ({ ...current, app_id: event.target.value }))}
                      placeholder="App ID"
                    />
                  </div>
                  <div className="space-y-2">
                    <Label htmlFor="account-cert-id">Cert ID</Label>
                    <Input
                      id="account-cert-id"
                      value={form.cert_id}
                      onChange={(event) => setForm((current) => ({ ...current, cert_id: event.target.value }))}
                      placeholder="Cert ID"
                    />
                  </div>
                  <div className="space-y-2 sm:col-span-2">
                    <Label htmlFor="account-dev-id">Dev ID（可选）</Label>
                    <Input
                      id="account-dev-id"
                      value={form.dev_id}
                      onChange={(event) => setForm((current) => ({ ...current, dev_id: event.target.value }))}
                      placeholder="Dev ID"
                    />
                  </div>
                </div>
              </div>
            ) : null}
            {form.platform_code === "ebay" ? (
              <EbayListingPolicyForm
                form={form}
                setForm={setForm}
                setup={listingSetup}
                loading={listingSetupLoading}
                canDetect={editAuthorized && editingId !== null && !environmentChanged}
                onDetect={() => (editingId ? void fetchEbayListingSetup(editingId).then((row) => row && setListingSetup(row)) : undefined)}
                onBootstrap={
                  // 创建沙箱政策仅限沙箱环境，生产店铺不展示
                  editingId && canAuthorize && form.environment !== "production"
                    ? () =>
                        void bootstrapEbayPolicies(editingId).then((row) => {
                          if (!row) return
                          setListingSetup(row)
                          setForm((current) => ({
                            ...current,
                            fulfillment_policy_id: row.configured.fulfillment_policy_id || current.fulfillment_policy_id,
                            payment_policy_id: row.configured.payment_policy_id || current.payment_policy_id,
                            return_policy_id: row.configured.return_policy_id || current.return_policy_id,
                          }))
                        })
                    : undefined
                }
              />
            ) : null}
            {form.platform_code === "wechat_mp" ? (
              <div className="rounded-lg border bg-muted/40 p-3">
                <p className="text-xs font-medium">小程序开放接口凭据</p>
                <p className="mt-1 text-xs text-muted-foreground">
                  Token 由小程序后台「系统管理 → 开放接口」签发，以 pat_ 开头。
                  {editingId !== null ? "留空表示不修改。" : ""}
                </p>
                <div className="mt-3 grid gap-3 sm:grid-cols-2">
                  <div className="space-y-2">
                    <Label htmlFor="account-token">
                      Token
                      {savedCredentials.token ? <span className="ml-2 text-[11px] font-normal text-muted-foreground">已保存</span> : null}
                    </Label>
                    <Input
                      id="account-token"
                      value={form.token}
                      onChange={(event) => setForm((current) => ({ ...current, token: event.target.value }))}
                      placeholder="pat_xxx"
                    />
                  </div>
                  <div className="space-y-2">
                    <Label htmlFor="account-webhook-secret">
                      Webhook Secret（可选）
                      {savedCredentials.webhookSecret ? <span className="ml-2 text-[11px] font-normal text-muted-foreground">已保存</span> : null}
                    </Label>
                    <Input
                      id="account-webhook-secret"
                      value={form.webhook_secret}
                      onChange={(event) => setForm((current) => ({ ...current, webhook_secret: event.target.value }))}
                      placeholder="订单推送签名密钥"
                    />
                  </div>
                </div>
              </div>
            ) : null}
            {form.platform_code === "fen95" ? (
              <div className="rounded-lg border bg-muted/40 p-3">
                <p className="text-xs font-medium">95分开放平台凭据</p>
                <p className="mt-1 text-xs text-muted-foreground">
                  ERP 标识（平台标识，header: fen95-external-third-erp-name，如 sansheji）与 ERP 密钥由 95 分提供；商家标识（平台商户应用标识，header: fen95-external-third，如 155702090079932503）与商家密钥通过商家入驻绑定平台后获取。测试环境与生产环境分别保存 API 基址与凭据，切换环境后自动带入。
                  {editingId !== null ? "密钥留空表示不修改。" : ""}
                </p>
                <div className="mt-3 grid gap-3 sm:grid-cols-2">
                  <div className="space-y-2">
                    <Label htmlFor="account-erp-header">ERP 标识（平台标识）</Label>
                    <Input
                      id="account-erp-header"
                      value={form.erp_header_name}
                      onChange={(event) => setForm((current) => ({ ...current, erp_header_name: event.target.value }))}
                      placeholder="平台标识，例如 sansheji"
                    />
                  </div>
                  <div className="space-y-2">
                    <Label htmlFor="account-merchant-header">商家标识（商户应用标识）</Label>
                    <Input
                      id="account-merchant-header"
                      value={form.merchant_header_name}
                      onChange={(event) => setForm((current) => ({ ...current, merchant_header_name: event.target.value }))}
                      placeholder="平台商户应用标识，入驻返回"
                    />
                  </div>
                  <div className="space-y-2">
                    <Label htmlFor="account-erp-secret">
                      ERP 密钥
                      {savedCredentials.erpSecret ? <span className="ml-2 text-[11px] font-normal text-muted-foreground">已保存</span> : null}
                    </Label>
                    <Input
                      id="account-erp-secret"
                      value={form.erp_secret}
                      onChange={(event) => setForm((current) => ({ ...current, erp_secret: event.target.value }))}
                      placeholder="ERP 密钥"
                    />
                  </div>
                  <div className="space-y-2">
                    <Label htmlFor="account-merchant-secret">
                      商家密钥
                      {savedCredentials.merchantSecret ? <span className="ml-2 text-[11px] font-normal text-muted-foreground">已保存</span> : null}
                    </Label>
                    <Input
                      id="account-merchant-secret"
                      value={form.merchant_secret}
                      onChange={(event) => setForm((current) => ({ ...current, merchant_secret: event.target.value }))}
                      placeholder="商家入驻后由 95 分下发"
                    />
                  </div>
                </div>
              </div>
            ) : null}
            {form.platform_code === "fen95" ? <Fen95CallbackPanel /> : null}
            {editingId !== null && form.platform_code === "ebay" ? (
              <div className="rounded-lg border bg-muted/40 p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="text-xs font-medium">卖家授权（OAuth）</p>
                  <span
                    className={cn(
                      "rounded-md border px-2 py-0.5 text-xs",
                      editAuthorized ? "text-emerald-700 dark:text-emerald-400" : "text-muted-foreground",
                    )}
                  >
                    {editAuthorized ? "已授权" : "未授权"}
                  </span>
                </div>
                <div className="mt-3 space-y-1.5">
                  <Label htmlFor="account-callback-base" className="text-xs">授权回调基址（可选）</Label>
                  <Input
                    id="account-callback-base"
                    value={form.callback_base_url}
                    onChange={(event) => setForm((current) => ({ ...current, callback_base_url: event.target.value }))}
                    placeholder="留空使用系统默认公网地址"
                  />
                  <p className="text-[11px] leading-relaxed text-muted-foreground">
                    {environmentLabel(form.environment)}的 RuName 与回调基址独立保存；回调接口 = 基址 + /api/v1/platforms/ebay/oauth/callback。
                  </p>
                </div>
                {callbackUrl ? (
                  <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                    <span>回调地址（填到 eBay Developer）：</span>
                    <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-[11px]">{callbackUrl}</code>
                    <a href={callbackUrl} className="inline-flex items-center gap-1 underline" target="_blank" rel="noreferrer">
                      打开
                      <ExternalLink className="size-3" />
                    </a>
                  </div>
                ) : null}
                {editSetup?.hint ? (
                  <p className="mt-1 text-xs leading-relaxed text-muted-foreground">{editSetup.hint}</p>
                ) : null}
                {canAuthorize ? (
                  <div className="mt-3 space-y-2">
                    {environmentChanged ? (
                      <p className="text-[11px] leading-relaxed text-amber-700 dark:text-amber-400">
                        已切换到{environmentLabel(form.environment)}，请先保存配置，再完成该环境的卖家授权。
                      </p>
                    ) : editAuthorized ? (
                      <p className="text-[11px] leading-relaxed text-muted-foreground">
                        Scope 变更或 Token 失效时，保存配置后也可直接重新授权（无需清空凭据）。
                      </p>
                    ) : null}
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      disabled={connecting || environmentChanged}
                      onClick={() => void connectEbay(editingId)}
                    >
                      {connecting ? <Loader2 className="size-4 animate-spin" /> : null}
                      {editAuthorized && !environmentChanged ? "重新授权" : "卖家授权"}
                    </Button>
                  </div>
                ) : null}
              </div>
            ) : null}
            <div className="mt-auto flex gap-2 border-t pt-4">
              <Button type="button" variant="outline" className="flex-1" onClick={() => setFormOpen(false)} disabled={formSaving}>
                取消
              </Button>
              <Button type="submit" className="flex-1" disabled={formSaving}>
                {formSaving ? <Loader2 className="size-4 animate-spin" /> : editingId === null ? "创建店铺" : "保存修改"}
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  )
}

function DetailItem({ label, value, mono }: { label: string; value: string; mono?: boolean }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className={cn("mt-0.5 break-all", mono && "font-mono text-xs")}>{value}</dd>
    </div>
  )
}

async function copyToClipboard(text: string, label = "内容") {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text)
    } else {
      const textarea = document.createElement("textarea")
      textarea.value = text
      textarea.style.position = "fixed"
      textarea.style.opacity = "0"
      document.body.appendChild(textarea)
      textarea.select()
      document.execCommand("copy")
      document.body.removeChild(textarea)
    }
    toast.success(`${label}已复制`)
  } catch {
    toast.error("复制失败，请手动复制")
  }
}

function Fen95CallbackPanel() {
  const allText = FEN95_CALLBACKS.map((item) => `${item.label}：${item.url}`).join("\n")
  return (
    <div className="rounded-lg border bg-muted/40 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs font-medium">回调通知配置</p>
        <Button
          type="button"
          size="sm"
          variant="outline"
          className="h-7 text-xs"
          onClick={() => void copyToClipboard(allText, "回调通知配置")}
        >
          复制全部
        </Button>
      </div>
      <p className="mt-1 text-xs text-muted-foreground">
        在 95分开放平台按以下地址配置回调通知（POST）：
      </p>
      <ul className="mt-2 space-y-1.5">
        {FEN95_CALLBACKS.map((item) => (
          <li
            key={item.url}
            className="flex items-start justify-between gap-2 rounded-md border bg-background px-2.5 py-1.5"
          >
            <div className="min-w-0">
              <p className="text-xs font-medium">{item.label}</p>
              <p className="break-all font-mono text-[11px] text-muted-foreground">{item.url}</p>
            </div>
            <Button
              type="button"
              size="sm"
              variant="ghost"
              className="h-7 shrink-0 px-2 text-xs"
              onClick={() => void copyToClipboard(item.url, item.label)}
            >
              复制
            </Button>
          </li>
        ))}
      </ul>
    </div>
  )
}

const EBAY_POLICY_KEYS = [
  { formKey: "fulfillment_policy_id" as const, checkKey: "fulfillment_policy_id", policyKey: "fulfillment" as const, label: "配送（运费）政策" },
  { formKey: "payment_policy_id" as const, checkKey: "payment_policy_id", policyKey: "payment" as const, label: "付款政策" },
  { formKey: "return_policy_id" as const, checkKey: "return_policy_id", policyKey: "return" as const, label: "退货政策" },
]

function EbayListingPolicyPanel({
  setup,
  loading,
  onDetect,
  onBootstrap,
  canDetect,
}: {
  setup: EbayListingSetup | null
  loading: boolean
  onDetect?: () => void
  onBootstrap?: () => void
  canDetect: boolean
}) {
  return (
    <section>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-xs font-semibold text-muted-foreground">刊登政策（付款 / 配送 / 退货）</h3>
        {canDetect ? (
          <div className="flex flex-wrap gap-2">
            {onBootstrap ? (
              <Button type="button" size="sm" variant="secondary" disabled={loading} onClick={onBootstrap}>
                {loading ? <Loader2 className="size-4 animate-spin" /> : null}
                创建沙箱政策
              </Button>
            ) : null}
            {onDetect ? (
              <Button type="button" size="sm" variant="outline" disabled={loading} onClick={onDetect}>
                {loading ? <Loader2 className="size-4 animate-spin" /> : null}
                检测政策
              </Button>
            ) : null}
          </div>
        ) : null}
      </div>
      {setup?.fetch_error ? (
        <p className="mt-2 text-xs text-amber-700 dark:text-amber-400">{setup.fetch_error}</p>
      ) : setup && ebayPoliciesConfigured(setup) && !setup.ready_for_listing ? (
        <p className="mt-2 text-xs text-muted-foreground">付款/配送/退货政策已保存，请点击「检测政策」与 eBay 远端核对。</p>
      ) : null}
      {setup ? (
        <div className="mt-2 space-y-2">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="text-muted-foreground">Marketplace</span>
            <code className="rounded bg-muted px-1.5 py-0.5 font-mono">{setup.marketplace_id}</code>
            <span
              className={cn(
                "rounded-md border px-2 py-0.5",
                setup.ready_for_listing ? "text-emerald-700 dark:text-emerald-400" : "text-amber-700 dark:text-amber-400",
              )}
            >
              {setup.ready_for_listing ? "可挂售" : "政策未齐备"}
            </span>
          </div>
          <dl className="grid gap-2 text-sm sm:grid-cols-2">
            {EBAY_POLICY_KEYS.map((row) => row.checkKey).map((key) => {
              const check = setup.checks[key]
              const status = ebayPolicyStatus(key, check)
              return (
                <div key={key} className="rounded-md border px-3 py-2">
                  <dt className="text-xs text-muted-foreground">{check?.label || key}</dt>
                  <dd className="mt-1 font-mono text-[11px] break-all">{check?.policy_id || "—"}</dd>
                  <p className={cn("mt-1 text-xs", status.ok ? "text-emerald-700 dark:text-emerald-400" : "text-muted-foreground")}>
                    {status.text}
                  </p>
                </div>
              )
            })}
          </dl>
        </div>
      ) : (
        <p className="mt-2 text-xs text-muted-foreground">{canDetect ? "点击「检测政策」从 eBay 拉取并核对。" : "完成卖家授权后可检测政策。"}</p>
      )}
    </section>
  )
}

function EbayListingPolicyForm({
  form,
  setForm,
  setup,
  loading,
  canDetect,
  onDetect,
  onBootstrap,
}: {
  form: Pick<AccountFormState, "fulfillment_policy_id" | "payment_policy_id" | "return_policy_id">
  setForm: React.Dispatch<React.SetStateAction<AccountFormState>>
  setup: EbayListingSetup | null
  loading: boolean
  canDetect: boolean
  onDetect: () => void
  onBootstrap?: () => void
}) {
  const selectClass =
    "h-9 w-full rounded-md border bg-background px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"

  function renderPolicySelect(
    formKey: "fulfillment_policy_id" | "payment_policy_id" | "return_policy_id",
    label: string,
    options: EbayPolicyOption[],
  ) {
    const value = form[formKey]
    return (
      <div className="space-y-2">
        <Label>{label}</Label>
        {options.length > 0 ? (
          <select
            className={selectClass}
            value={value}
            onChange={(event) => setForm((current) => ({ ...current, [formKey]: event.target.value }))}
          >
            <option value="">请选择…</option>
            {options.map((option) => (
              <option key={option.id} value={option.id}>
                {option.name} ({option.id})
              </option>
            ))}
          </select>
        ) : (
          <Input
            value={value}
            onChange={(event) => setForm((current) => ({ ...current, [formKey]: event.target.value }))}
            placeholder="政策 ID"
          />
        )}
      </div>
    )
  }

  return (
    <div className="rounded-lg border bg-muted/40 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <p className="text-xs font-medium">刊登政策</p>
          <p className="mt-1 text-xs text-muted-foreground">挂售前须配置付款、配送、退货政策；类目在挂售时按商品选择。</p>
        </div>
        {canDetect ? (
          <div className="flex flex-wrap gap-2">
            {onBootstrap ? (
              <Button type="button" size="sm" variant="secondary" disabled={loading} onClick={onBootstrap}>
                {loading ? <Loader2 className="size-4 animate-spin" /> : null}
                创建沙箱政策
              </Button>
            ) : null}
            <Button type="button" size="sm" variant="outline" disabled={loading} onClick={onDetect}>
              {loading ? <Loader2 className="size-4 animate-spin" /> : null}
              检测并拉取
            </Button>
          </div>
        ) : (
          <span className="text-xs text-muted-foreground">创建后完成 OAuth 再检测</span>
        )}
      </div>
      {setup?.fetch_error ? (
        <p className="mt-2 text-xs text-amber-700 dark:text-amber-400">{setup.fetch_error}</p>
      ) : setup && ebayPoliciesConfigured(setup) && !setup.ready_for_listing ? (
        <p className="mt-2 text-xs text-muted-foreground">付款/配送/退货政策已保存，请点击「检测并拉取」与 eBay 远端核对。</p>
      ) : null}
      {setup ? (
        <p className="mt-2 text-xs text-muted-foreground">
          Marketplace <code className="font-mono">{setup.marketplace_id}</code>
          {setup.ready_for_listing ? " · 政策已齐备" : " · 请补全或重新检测"}
        </p>
      ) : null}
      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        {renderPolicySelect("fulfillment_policy_id", "配送（运费）政策", setup?.policies.fulfillment ?? [])}
        {renderPolicySelect("payment_policy_id", "付款政策", setup?.policies.payment ?? [])}
        {renderPolicySelect("return_policy_id", "退货政策", setup?.policies.return ?? [])}
      </div>
    </div>
  )
}
