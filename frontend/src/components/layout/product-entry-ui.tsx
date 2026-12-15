"use client"

import Link from "next/link"
import type { LucideIcon } from "lucide-react"
import { Check, Circle } from "lucide-react"

import { cn } from "@/lib/utils"

export const ENTRY_FIELD_CLASS =
  "h-9 w-full rounded-md border border-input bg-background px-3 text-sm outline-none transition-colors focus-visible:border-ring focus-visible:ring-2 focus-visible:ring-ring/40 disabled:cursor-not-allowed disabled:bg-muted/40"
export const ENTRY_TEXTAREA_CLASS =
  "min-h-24 w-full rounded-md border border-input bg-background px-3 py-2 text-sm outline-none transition-colors focus-visible:border-ring focus-visible:ring-2 focus-visible:ring-ring/40"
/** eBay Inventory API 标准成色（Condition）枚举，商品库成色字段统一存储该值 */
export const EBAY_CONDITION_OPTIONS = [
  { value: "NEW", label: "全新（NEW）" },
  { value: "LIKE_NEW", label: "几乎全新（LIKE_NEW）" },
  { value: "NEW_OTHER", label: "全新-其他（NEW_OTHER）" },
  { value: "NEW_WITH_DEFECTS", label: "全新-有瑕疵（NEW_WITH_DEFECTS）" },
  { value: "MANUFACTURER_REFURBISHED", label: "制造商翻新（MANUFACTURER_REFURBISHED）" },
  { value: "CERTIFIED_REFURBISHED", label: "认证翻新（CERTIFIED_REFURBISHED）" },
  { value: "EXCELLENT_REFURBISHED", label: "翻新-极佳（EXCELLENT_REFURBISHED）" },
  { value: "VERY_GOOD_REFURBISHED", label: "翻新-很好（VERY_GOOD_REFURBISHED）" },
  { value: "GOOD_REFURBISHED", label: "翻新-良好（GOOD_REFURBISHED）" },
  { value: "SELLER_REFURBISHED", label: "卖家翻新（SELLER_REFURBISHED）" },
  { value: "USED_EXCELLENT", label: "二手-极佳（USED_EXCELLENT）" },
  { value: "USED_VERY_GOOD", label: "二手-很好（USED_VERY_GOOD）" },
  { value: "USED_GOOD", label: "二手-良好（USED_GOOD）" },
  { value: "USED_ACCEPTABLE", label: "二手-可接受（USED_ACCEPTABLE）" },
  { value: "FOR_PARTS_OR_NOT_WORKING", label: "配件/无法使用（FOR_PARTS_OR_NOT_WORKING）" },
] as const
export const CONDITION_OPTIONS: readonly string[] = EBAY_CONDITION_OPTIONS.map((item) => item.value)

// 旧数据（本地 8 级 N/NS/S/A/AB/B/BC/C 与 AI 识别 S/A/B/C/D）→ eBay Condition
const LEGACY_CONDITION_MAP: Record<string, string> = {
  N: "NEW",
  NS: "LIKE_NEW",
  S: "USED_EXCELLENT",
  A: "USED_VERY_GOOD",
  AB: "USED_GOOD",
  B: "USED_GOOD",
  BC: "USED_ACCEPTABLE",
  C: "USED_ACCEPTABLE",
  D: "USED_ACCEPTABLE",
}

/** 把 eBay Condition 枚举或旧成色代号统一解析为 eBay Condition 枚举；无法识别返回空串 */
export function resolveConditionOption(value: string | null | undefined): string {
  const text = String(value || "").trim()
  if (!text) return ""
  const upper = text.toUpperCase()
  if (CONDITION_OPTIONS.includes(upper)) return upper
  return LEGACY_CONDITION_MAP[upper] || ""
}

/** 成色展示文案（中文说明 + eBay 枚举）；无法识别时原样返回 */
export function conditionLabel(value: string | null | undefined): string {
  const resolved = resolveConditionOption(value)
  const item = EBAY_CONDITION_OPTIONS.find((option) => option.value === resolved)
  return item ? item.label : String(value || "")
}

type MethodTab = {
  href: string
  title: string
  description: string
  icon: LucideIcon
}

/** 与商品库列表一致的下划线切换，避免反色胶囊显得突兀 */
export function EntryMethodTabs({ pathname, methods }: { pathname: string; methods: MethodTab[] }) {
  if (!methods.length) return null
  return (
    <nav aria-label="新增商品方式" className="-mb-px flex flex-wrap gap-6 border-b text-sm">
      {methods.map((item) => {
        const Icon = item.icon
        const active = item.href === pathname
        return (
          <Link
            key={item.href}
            href={item.href}
            aria-current={active ? "page" : undefined}
            title={item.description}
            className={cn(
              "inline-flex items-center gap-2 border-b-2 py-3 transition-colors focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-ring",
              active ? "border-foreground font-medium text-foreground" : "border-transparent text-muted-foreground hover:text-foreground",
            )}
          >
            <Icon className="size-4 shrink-0 opacity-70" aria-hidden />
            {item.title}
          </Link>
        )
      })}
    </nav>
  )
}

export function EntryChecklist({
  title,
  completed,
  total,
  items,
  hint,
  className,
}: {
  title: string
  completed: number
  total: number
  items: { id: string; label: string; done: boolean }[]
  hint?: string
  className?: string
}) {
  return (
    <div className={cn("space-y-3", className)}>
      <div className="flex items-baseline justify-between gap-2">
        <p className="text-sm font-medium">{title}</p>
        <p className="text-xs tabular-nums text-muted-foreground">
          {completed}/{total}
        </p>
      </div>
      <ul className="space-y-1.5">
        {items.map((item) => (
          <li key={item.id} className="flex items-center gap-2 text-sm">
            {item.done ? (
              <Check className="size-3.5 shrink-0 text-emerald-600" aria-hidden />
            ) : (
              <Circle className="size-3.5 shrink-0 text-muted-foreground/40" aria-hidden />
            )}
            <span className={item.done ? "text-foreground" : "text-muted-foreground"}>{item.label}</span>
          </li>
        ))}
      </ul>
      {hint ? <p className="text-xs leading-5 text-muted-foreground">{hint}</p> : null}
    </div>
  )
}

/** @deprecated 使用 EntryChecklist 嵌入选框侧栏即可 */
export function EntryProgressCard(props: Parameters<typeof EntryChecklist>[0]) {
  return (
    <section className="rounded-xl border bg-card p-5 shadow-xs">
      <EntryChecklist {...props} />
    </section>
  )
}

export function confidenceText(confidence: number | null) {
  if (confidence == null) return "置信度 —"
  return `置信度 ${Math.round(confidence * 100)}%`
}