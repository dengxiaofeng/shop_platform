"use client"

import { useCallback, useEffect, useMemo, useState } from "react"
import {
  Coins,
  Cpu,
  Eye,
  EyeOff,
  Globe,
  Image as ImageIcon,
  Info,
  ListTodo,
  RefreshCw,
  RotateCcw,
  Rows3,
  Save,
  Settings2,
  Sparkles,
  X,
  type LucideIcon,
} from "lucide-react"
import { toast } from "sonner"

import { useConfirm } from "@/components/layout/confirm-provider"
import { usePermissions } from "@/components/layout/permissions-context"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { FilterSelect } from "@/components/ui/filter-select"
import { Input } from "@/components/ui/input"
import { api } from "@/lib/api"
import { readSession } from "@/lib/session"
import { cn } from "@/lib/utils"

type SettingItem = {
  key: string
  value: unknown
  description: string | null
  updated_at: string | null
  updated_by: string | null
  readonly: boolean
  secret: boolean
}

type DraftValue = string | boolean | string[]

type GroupMeta = {
  code: string
  name: string
  icon: LucideIcon
  description: string
  prefix: string
}

const GROUP_META: GroupMeta[] = [
  { code: "model", name: "模型配置", icon: Cpu, prefix: "ai.model.", description: "视觉识别使用的大模型服务商、密钥与生成参数；关闭启用开关时识别任务回退演示模式。" },
  { code: "site", name: "站点信息", icon: Globe, prefix: "site.", description: "站点名称、描述、版权与备案信息，用于品牌展示。" },
  { code: "upload", name: "上传与图片", icon: ImageIcon, prefix: "upload.", description: "商品主图存储方式，以及识别与商品图片的数量、体积与格式限制。" },
  { code: "ai", name: "AI 识别", icon: Sparkles, prefix: "ai.", description: "AI 识别任务的超时与执行参数。" },
  { code: "task", name: "任务与队列", icon: ListTodo, prefix: "task.", description: "批量任务的容量与调度参数。" },
  { code: "page", name: "分页与列表", icon: Rows3, prefix: "page.", description: "列表页默认与最大分页条数。" },
  { code: "fx", name: "汇率与金额", icon: Coins, prefix: "fx.", description: "金额汇总使用的报价币种。" },
  { code: "schema", name: "系统信息", icon: Info, prefix: "schema.", description: "数据库基线与只读的系统标识。" },
  { code: "__other", name: "其他", icon: Settings2, prefix: "", description: "未归入固定分组的参数。" },
]

const CURRENCY_OPTIONS = ["CNY", "USD", "EUR", "GBP", "JPY", "HKD", "AUD", "CAD"]

const PRODUCT_STORAGE_OPTIONS: [string, string][] = [
  ["local", "仅本地目录"],
  ["cos", "仅腾讯云 COS"],
  ["both", "本地 + COS 双写"],
]

const PROVIDER_OPTIONS: [string, string][] = [
  ["openai", "OpenAI"],
  ["azure", "Azure OpenAI"],
  ["dashscope", "通义千问（DashScope）"],
  ["deepseek", "DeepSeek"],
  ["ollama", "Ollama 本地"],
  ["custom", "自定义 OpenAI 兼容接口"],
]

function groupOf(key: string) {
  const hit = GROUP_META.filter((group) => group.prefix && key.startsWith(group.prefix)).sort(
    (a, b) => b.prefix.length - a.prefix.length
  )[0]
  return hit?.code ?? "__other"
}

function toDraft(value: unknown): DraftValue {
  if (typeof value === "number") return String(value)
  if (typeof value === "boolean") return value
  if (typeof value === "string") return value
  if (Array.isArray(value) && value.every((entry) => typeof entry === "string")) return [...value]
  return JSON.stringify(value, null, 2)
}

function fromDraft(original: unknown, draft: DraftValue): unknown {
  if (typeof original === "number") {
    const next = Number(draft)
    if (!Number.isFinite(next)) throw new Error("数字格式无效")
    return next
  }
  if (typeof original === "boolean") return Boolean(draft)
  if (typeof original === "string") return String(draft)
  if (Array.isArray(original)) return Array.isArray(draft) ? draft : JSON.parse(String(draft))
  return JSON.parse(String(draft))
}

function sameDraft(a: DraftValue, b: DraftValue) {
  return JSON.stringify(a) === JSON.stringify(b)
}

function formatTime(value: string | null) {
  if (!value) return "尚未修改"
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  })
}

function hintOf(key: string, draft: DraftValue | undefined) {
  if (typeof draft !== "string") return null
  const number = Number(draft)
  if (!Number.isFinite(number)) return null
  if (key === "upload.max_bytes") return `约 ${(number / 1024 / 1024).toFixed(1)} MB`
  if (key === "ai.recognition_timeout_seconds") return `${Math.round(number)} 秒`
  if (key === "page.default_size" || key === "page.max_size") return `${number} 条/页`
  if (key === "task.batch_sku_limit") return `${number} 个 SKU`
  if (key === "upload.max_files") return `${number} 张图片`
  if (key === "ai.model.max_tokens") return `最多 ${number} tokens`
  if (key === "fx.usd_cny_rate") return `1 USD = ${number} CNY`
  return null
}

export function SettingsPanel() {
  const permissions = usePermissions()
  const confirm = useConfirm()
  const canManage = permissions.includes("settings.manage")
  const [items, setItems] = useState<SettingItem[]>([])
  const [draft, setDraft] = useState<Record<string, DraftValue>>({})
  const [activeGroup, setActiveGroup] = useState("site")
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)

  const load = useCallback(() => {
    setLoading(true)
    return api<{ items: SettingItem[] }>("/settings")
      .then((result) => {
        if (result.code !== 0 || !result.data) {
          toast.error(result.message || "无法加载系统参数")
          return
        }
        setItems(result.data.items)
        setDraft(Object.fromEntries(result.data.items.map((item) => [item.key, toDraft(item.value)])))
      })
      .catch(() => toast.error("无法加载系统参数，请检查服务连接"))
      .finally(() => setLoading(false))
  }, [])

  useEffect(() => {
    const timer = window.setTimeout(() => void load(), 0)
    return () => window.clearTimeout(timer)
  }, [load])

  const grouped = useMemo(() => {
    const map = new Map<string, SettingItem[]>()
    for (const item of items) {
      const code = groupOf(item.key)
      const bucket = map.get(code)
      if (bucket) bucket.push(item)
      else map.set(code, [item])
    }
    return map
  }, [items])

  const groups = useMemo(() => GROUP_META.filter((group) => grouped.has(group.code)), [grouped])
  const currentGroup = groups.find((group) => group.code === activeGroup) ?? groups[0] ?? null
  const currentItems = currentGroup ? grouped.get(currentGroup.code) ?? [] : []

  const dirtyItems = useMemo(
    () => items.filter((item) => !sameDraft(draft[item.key] ?? toDraft(item.value), toDraft(item.value))),
    [draft, items]
  )
  const currentDirty = currentItems.filter((item) =>
    dirtyItems.some((entry) => entry.key === item.key)
  )

  async function save() {
    if (!currentDirty.length) {
      toast.info("当前分组没有需要保存的修改")
      return
    }
    const payload: { key: string; value: unknown }[] = []
    for (const item of currentDirty) {
      try {
        payload.push({ key: item.key, value: fromDraft(item.value, draft[item.key] ?? toDraft(item.value)) })
      } catch {
        toast.error(`「${item.description || item.key}」格式不正确，请检查后再保存`)
        return
      }
    }
    setSaving(true)
    try {
      const result = await api<{ updated: string[] }>("/settings", {
        method: "PUT",
        body: JSON.stringify({ items: payload }),
      })
      if (result.code !== 0) {
        toast.error(result.message)
        return
      }
      const updater = readSession()?.user?.display_name ?? null
      const now = new Date().toISOString()
      setItems((prev) =>
        prev.map((item) => {
          const sent = payload.find((entry) => entry.key === item.key)
          return sent ? { ...item, value: sent.value, updated_at: now, updated_by: updater } : item
        })
      )
      toast.success(`已保存 ${payload.length} 项配置`)
    } catch {
      toast.error("保存失败，请检查服务连接")
    } finally {
      setSaving(false)
    }
  }

  function resetGroup() {
    if (!currentDirty.length) return
    setDraft((prev) => {
      const next = { ...prev }
      currentDirty.forEach((item) => {
        next[item.key] = toDraft(item.value)
      })
      return next
    })
    toast.success("已还原当前分组的修改")
  }

  async function refresh() {
    if (dirtyItems.length) {
      const confirmed = await confirm({
        title: "刷新配置",
        description: `有 ${dirtyItems.length} 项未保存的修改，刷新将丢弃这些修改，确定继续？`,
        confirmText: "继续刷新",
        destructive: true,
      })
      if (!confirmed) return
    }
    void load()
  }

  const displayGroup = currentGroup ?? GROUP_META[0]

  return (
    <section className="overflow-hidden rounded-xl border bg-card shadow-xs">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b p-5">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">系统设置</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            按分组维护站点、上传、识别与任务参数，保存只提交当前分组。
          </p>
          {dirtyItems.length ? (
            <p className="mt-1 flex items-center gap-1.5 text-xs text-amber-600">
              <span className="size-1.5 rounded-full bg-amber-500" aria-hidden />
              共 {dirtyItems.length} 项未保存，当前分组 {currentDirty.length} 项
            </p>
          ) : null}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button type="button" variant="outline" size="sm" className="gap-1.5" onClick={refresh} disabled={loading}>
            <RefreshCw className="size-3.5" />
            刷新
          </Button>
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="gap-1.5"
            onClick={resetGroup}
            disabled={!currentDirty.length || saving}
          >
            <RotateCcw className="size-3.5" />
            还原
          </Button>
          {canManage ? (
            <Button type="button" size="sm" className="gap-1.5" onClick={() => void save()} disabled={saving || loading || !currentDirty.length}>
              <Save className="size-3.5" />
              {saving ? "保存中…" : "保存配置"}
            </Button>
          ) : (
            <Badge variant="outline">只读查看</Badge>
          )}
        </div>
      </div>

      <div className="flex gap-1 overflow-x-auto border-b bg-muted/25 px-3 py-2">
        {groups.map((group) => {
          const Icon = group.icon
          const groupDirty = (grouped.get(group.code) ?? []).filter((item) =>
            dirtyItems.some((entry) => entry.key === item.key)
          ).length
          const active = displayGroup.code === group.code
          return (
            <button
              key={group.code}
              type="button"
              onClick={() => setActiveGroup(group.code)}
              className={cn(
                "flex shrink-0 items-center gap-1.5 rounded-md px-2.5 py-1.5 text-sm transition-colors",
                active ? "bg-background font-medium shadow-xs ring-1 ring-border" : "text-muted-foreground hover:bg-muted/60 hover:text-foreground"
              )}
            >
              <Icon className="size-3.5" />
              {group.name}
              <span className={cn("text-[11px]", active ? "text-muted-foreground" : "text-muted-foreground/70")}>
                {(grouped.get(group.code) ?? []).length}
              </span>
              {groupDirty ? <span className="size-1.5 rounded-full bg-amber-500" aria-label={`${groupDirty} 项未保存`} /> : null}
            </button>
          )
        })}
      </div>

      {loading && !items.length ? (
        <p className="p-12 text-center text-sm text-muted-foreground">正在加载…</p>
      ) : !currentItems.length ? (
        <p className="p-12 text-center text-sm text-muted-foreground">该分组暂无参数</p>
      ) : (
        <div className="p-5">
          <p className="text-sm text-muted-foreground">{displayGroup.description}</p>
          <div className="mt-4 divide-y rounded-lg border">
            {currentItems.map((item) => (
              <SettingField
                key={item.key}
                item={item}
                draft={draft[item.key] ?? toDraft(item.value)}
                disabled={!canManage || item.readonly}
                dirty={currentDirty.some((entry) => entry.key === item.key)}
                onChange={(value) => setDraft((prev) => ({ ...prev, [item.key]: value }))}
              />
            ))}
          </div>
          <p className="mt-3 text-xs text-muted-foreground">
            参数以 JSON 存储在 <span className="font-mono">system_configs</span> 表中，保存后立即对读取该参数的服务生效。
          </p>
        </div>
      )}
    </section>
  )
}

function SettingField({
  item,
  draft,
  disabled,
  dirty,
  onChange,
}: {
  item: SettingItem
  draft: DraftValue
  disabled: boolean
  dirty: boolean
  onChange: (value: DraftValue) => void
}) {
  const hint = hintOf(item.key, draft)
  const isBoolean = typeof item.value === "boolean"
  const isStringArray =
    Array.isArray(item.value) && item.value.every((entry) => typeof entry === "string")
  const isNumber = typeof item.value === "number"
  return (
    <div className="grid gap-2 px-4 py-3.5 md:grid-cols-[minmax(0,1fr)_minmax(260px,420px)] md:items-start">
      <div className="min-w-0">
        <p className="flex flex-wrap items-center gap-1.5 text-sm font-medium">
          {item.description || item.key}
          {item.readonly ? <Badge variant="outline">只读</Badge> : null}
          {dirty ? <Badge variant="secondary">未保存</Badge> : null}
        </p>
        <p className="mt-0.5 truncate font-mono text-[11px] text-muted-foreground">{item.key}</p>
        <p className="mt-0.5 text-[11px] text-muted-foreground/80">
          {item.updated_by ? `${item.updated_by} · ` : ""}
          {formatTime(item.updated_at)}
        </p>
      </div>
      <div className="space-y-1">
        {isBoolean ? (
          <div className="flex h-9 items-center gap-2">
            <SwitchInput checked={Boolean(draft)} disabled={disabled} onChange={onChange} />
            <span className="text-xs text-muted-foreground">{draft ? "已启用" : "已停用"}</span>
          </div>
        ) : isStringArray ? (
          <TagInput
            values={Array.isArray(draft) ? draft : []}
            disabled={disabled}
            onChange={onChange}
          />
        ) : item.key === "fx.quote_currency" ? (
          <FilterSelect
            label={item.key}
            value={String(draft)}
            disabled={disabled}
            highlight={false}
            onValueChange={onChange}
            className="w-full"
            options={CURRENCY_OPTIONS.map((code) => ({ value: code, label: code }))}
          />
        ) : item.key === "ai.model.provider" ? (
          <FilterSelect
            label={item.key}
            value={String(draft)}
            disabled={disabled}
            highlight={false}
            onValueChange={onChange}
            className="w-full"
            options={PROVIDER_OPTIONS.map(([value, label]) => ({ value, label }))}
          />
        ) : item.key === "upload.product_storage" ? (
          <FilterSelect
            label={item.key}
            value={String(draft)}
            disabled={disabled}
            highlight={false}
            onValueChange={onChange}
            className="w-full"
            options={PRODUCT_STORAGE_OPTIONS.map(([value, label]) => ({ value, label }))}
          />
        ) : item.secret ? (
          <SecretInput value={String(draft)} disabled={disabled} onChange={onChange} />
        ) : item.key === "fx.usd_cny_rate" ? (
          // 汇率需支持小数：number 输入在部分浏览器/中文输入法下会吞掉小数点
          <Input
            aria-label={item.key}
            inputMode="decimal"
            placeholder="例如 7.2"
            value={String(draft)}
            disabled={disabled}
            onChange={(event) => onChange(event.target.value)}
          />
        ) : typeof item.value === "object" && item.value !== null ? (
          <JsonInput text={String(draft)} disabled={disabled} onChange={onChange} />
        ) : isNumber ? (
          <Input
            aria-label={item.key}
            type="number"
            step="any"
            value={String(draft)}
            disabled={disabled}
            onChange={(event) => onChange(event.target.value)}
          />
        ) : (
          <Input
            aria-label={item.key}
            value={String(draft)}
            disabled={disabled}
            onChange={(event) => onChange(event.target.value)}
          />
        )}
        {hint ? <p className="text-right text-[11px] text-muted-foreground">{hint}</p> : null}
      </div>
    </div>
  )
}

function SwitchInput({
  checked,
  disabled,
  onChange,
}: {
  checked: boolean
  disabled: boolean
  onChange: (value: boolean) => void
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={cn(
        "relative h-5 w-9 shrink-0 rounded-full border transition-colors",
        checked ? "border-primary bg-primary" : "border-input bg-muted",
        disabled && "opacity-50"
      )}
    >
      <span
        aria-hidden
        className={cn(
          "absolute top-1/2 size-4 -translate-y-1/2 rounded-full bg-background shadow-xs transition-all",
          checked ? "left-[calc(100%-18px)]" : "left-0.5"
        )}
      />
    </button>
  )
}

function SecretInput({
  value,
  disabled,
  onChange,
}: {
  value: string
  disabled: boolean
  onChange: (value: string) => void
}) {
  const [visible, setVisible] = useState(false)
  return (
    <div className="relative">
      <Input
        aria-label="密钥"
        type={visible ? "text" : "password"}
        value={value}
        disabled={disabled}
        placeholder="未配置，保存后仅服务端可见"
        autoComplete="off"
        onChange={(event) => onChange(event.target.value)}
        className="pr-9"
      />
      <button
        type="button"
        aria-label={visible ? "隐藏密钥" : "显示密钥"}
        onClick={() => setVisible((current) => !current)}
        className="absolute top-1/2 right-2 -translate-y-1/2 rounded-sm p-1 text-muted-foreground hover:text-foreground"
      >
        {visible ? <EyeOff className="size-3.5" /> : <Eye className="size-3.5" />}
      </button>
    </div>
  )
}

function TagInput({
  values,
  disabled,
  onChange,
}: {
  values: string[]
  disabled: boolean
  onChange: (value: string[]) => void
}) {
  const [text, setText] = useState("")

  function commit() {
    const value = text.trim()
    if (!value) return
    if (!values.includes(value)) onChange([...values, value])
    setText("")
  }

  return (
    <div className="flex min-h-9 flex-wrap items-center gap-1.5 rounded-md border bg-background px-2 py-1.5">
      {values.map((value) => (
        <span key={value} className="inline-flex items-center gap-1 rounded bg-muted px-1.5 py-0.5 font-mono text-[11px]">
          {value}
          {disabled ? null : (
            <button
              type="button"
              aria-label={`移除 ${value}`}
              onClick={() => onChange(values.filter((entry) => entry !== value))}
              className="rounded-sm text-muted-foreground hover:text-foreground"
            >
              <X className="size-3" />
            </button>
          )}
        </span>
      ))}
      {disabled ? null : (
        <input
          value={text}
          onChange={(event) => setText(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter") {
              event.preventDefault()
              commit()
            }
          }}
          placeholder="输入后回车添加"
          aria-label="添加取值"
          className="h-6 min-w-28 flex-1 bg-transparent text-xs outline-none placeholder:text-muted-foreground/70"
        />
      )}
    </div>
  )
}

function JsonInput({
  text,
  disabled,
  onChange,
}: {
  text: string
  disabled: boolean
  onChange: (value: string) => void
}) {
  let valid = true
  try {
    JSON.parse(text)
  } catch {
    valid = false
  }
  return (
    <div className="space-y-1">
      <textarea
        aria-label="JSON 取值"
        value={text}
        disabled={disabled}
        onChange={(event) => onChange(event.target.value)}
        rows={4}
        spellCheck={false}
        className={cn(
          "w-full rounded-md border bg-background px-3 py-2 font-mono text-xs",
          !valid && "border-destructive focus-visible:border-destructive"
        )}
      />
      {!valid ? <p className="text-right text-[11px] text-destructive">JSON 格式有误</p> : null}
    </div>
  )
}
