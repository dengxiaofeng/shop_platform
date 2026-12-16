"use client"

import { ChevronDown } from "lucide-react"

import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { cn } from "@/lib/utils"

export const toolbarFieldClass =
  "h-9 rounded-lg border border-input bg-background text-sm outline-none transition-colors placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 dark:bg-input/30"

const dotClass = {
  neutral: "bg-foreground/20",
  success: "bg-emerald-500",
  muted: "bg-foreground/35",
  warning: "bg-amber-500",
  danger: "bg-rose-500",
} as const

export type FilterDot = keyof typeof dotClass

export type FilterSelectOption = {
  value: string
  label: string
  dot?: FilterDot
}

export function FilterSelect({
  label,
  value,
  onValueChange,
  options,
  className,
  disabled,
  id,
  highlight,
}: {
  label: string
  value: string
  onValueChange: (value: string) => void
  options: readonly FilterSelectOption[]
  className?: string
  disabled?: boolean
  id?: string
  /** 未传时，当前值不是第一项就加深边框。传 false 则始终保持默认外观。 */
  highlight?: boolean
}) {
  const current = options.find((option) => option.value === value)
  const text = current?.label ?? (value || options[0]?.label || "")
  const emphasized = highlight ?? (options[0] ? value !== options[0].value : false)
  const showDots = options.some((option) => option.dot)

  return (
    // Keep the popup's focus guards inside the field so they cannot add spacing between form fields.
    <span className="inline-flex max-w-full shrink-0 has-[>.w-full]:w-full">
      <DropdownMenu modal={false}>
        <DropdownMenuTrigger
          disabled={disabled}
          render={
            <button
              id={id}
              type="button"
              disabled={disabled}
              aria-label={`${label}：${text}`}
              className={cn(
                toolbarFieldClass,
                "inline-flex min-w-36 shrink-0 items-center justify-between gap-2 px-3 hover:bg-muted/60 disabled:cursor-not-allowed disabled:opacity-50 data-popup-open:border-ring data-popup-open:[&_svg]:rotate-180",
                emphasized && "border-foreground/25 bg-muted/40",
                className,
              )}
            />
          }
        >
          <span className="flex min-w-0 items-center gap-2">
            {showDots ? <FilterDotMark tone={current?.dot ?? "neutral"} /> : null}
            <span className="truncate">{text}</span>
          </span>
          <ChevronDown className="size-3.5 shrink-0 text-muted-foreground transition-transform duration-150" />
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start" className="min-w-36">
          <DropdownMenuRadioGroup value={value} onValueChange={onValueChange}>
            {options.map((option) => (
              <DropdownMenuRadioItem key={option.value || option.label} value={option.value} closeOnClick>
                {showDots ? <FilterDotMark tone={option.dot ?? "neutral"} /> : null}
                {option.label}
              </DropdownMenuRadioItem>
            ))}
          </DropdownMenuRadioGroup>
        </DropdownMenuContent>
      </DropdownMenu>
    </span>
  )
}

function FilterDotMark({ tone }: { tone: FilterDot }) {
  return <span aria-hidden className={cn("size-1.5 shrink-0 rounded-full", dotClass[tone])} />
}
