"use client"

import { useState } from "react"
import { Popover } from "@base-ui/react/popover"
import { CalendarDays, ChevronLeft, ChevronRight, X } from "lucide-react"
import { cn } from "@/lib/utils"

const weekdays = ["一", "二", "三", "四", "五", "六", "日"]

function parseDate(value: string) {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value)
  if (!match) return null
  const date = new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]))
  return date.getFullYear() === Number(match[1]) && date.getMonth() === Number(match[2]) - 1 && date.getDate() === Number(match[3]) ? date : null
}

function dateValue(date: Date) {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`
}

export function DatePicker({ id, ariaLabel, value, onValueChange, placeholder = "选择日期", className }: { id?: string; ariaLabel?: string; value: string; onValueChange: (value: string) => void; placeholder?: string; className?: string }) {
  const [open, setOpen] = useState(false)
  const [month, setMonth] = useState(() => { const date = parseDate(value) ?? new Date(); return new Date(date.getFullYear(), date.getMonth(), 1) })
  const selected = parseDate(value)
  const today = new Date()
  const firstWeekday = (month.getDay() + 6) % 7
  const daysInMonth = new Date(month.getFullYear(), month.getMonth() + 1, 0).getDate()
  const cells = Array.from({ length: Math.ceil((firstWeekday + daysInMonth) / 7) * 7 }, (_, index) => index - firstWeekday + 1)

  function moveMonth(offset: number) { setMonth((current) => new Date(current.getFullYear(), current.getMonth() + offset, 1)) }
  function choose(date: Date) { onValueChange(dateValue(date)); setOpen(false) }

  return (
    // The popover inserts focus guards next to the trigger while it is open.
    <span className="flex w-full">
      <Popover.Root open={open} onOpenChange={(next) => { setOpen(next); if (next) { const date = parseDate(value) ?? new Date(); setMonth(new Date(date.getFullYear(), date.getMonth(), 1)) } }}>
        <Popover.Trigger id={id} aria-label={ariaLabel} className={cn("flex h-9 w-full items-center justify-between rounded-md border border-input bg-background px-3 text-left text-sm shadow-xs outline-none focus-visible:border-ring focus-visible:ring-2 focus-visible:ring-ring/40", className)}>
          <span className={value ? "text-foreground" : "text-muted-foreground"}>{selected ? `${selected.getFullYear()}年${selected.getMonth() + 1}月${selected.getDate()}日` : placeholder}</span>
          <CalendarDays className="size-4 shrink-0 text-muted-foreground" />
        </Popover.Trigger>
        <Popover.Portal>
          <Popover.Positioner positionMethod="fixed" sideOffset={6} align="start" className="z-[70]">
            <Popover.Popup className="w-72 rounded-lg border bg-popover p-3 text-popover-foreground shadow-xl outline-none">
              <div className="mb-3 flex items-center justify-between">
                <button type="button" aria-label="上个月" onClick={() => moveMonth(-1)} className="rounded-md p-1.5 hover:bg-muted"><ChevronLeft className="size-4" /></button>
                <span className="text-sm font-medium">{month.getFullYear()}年 {month.getMonth() + 1}月</span>
                <button type="button" aria-label="下个月" onClick={() => moveMonth(1)} className="rounded-md p-1.5 hover:bg-muted"><ChevronRight className="size-4" /></button>
              </div>
              <div role="grid" aria-label="选择日期" className="grid grid-cols-7 gap-1 text-center">
                {weekdays.map((day) => <span key={day} className="py-1 text-xs text-muted-foreground">{day}</span>)}
                {cells.map((day, index) => day > 0 && day <= daysInMonth ? (() => {
                  const date = new Date(month.getFullYear(), month.getMonth(), day)
                  const current = selected && dateValue(selected) === dateValue(date)
                  const isToday = dateValue(today) === dateValue(date)
                  return <button key={index} type="button" aria-label={dateValue(date)} aria-pressed={Boolean(current)} onClick={() => choose(date)} className={cn("flex size-8 items-center justify-center rounded-md text-sm hover:bg-muted", current && "bg-primary text-primary-foreground hover:bg-primary/90", isToday && !current && "font-semibold text-primary")}>{day}</button>
                })() : <span key={index} />)}
              </div>
              <div className="mt-3 flex items-center justify-between border-t pt-2 text-xs">
                <button type="button" onClick={() => choose(today)} className="rounded px-2 py-1.5 text-primary hover:bg-muted">今天</button>
                {value && <button type="button" onClick={() => { onValueChange(""); setOpen(false) }} className="inline-flex items-center gap-1 rounded px-2 py-1.5 text-muted-foreground hover:bg-muted"><X className="size-3" />清除</button>}
              </div>
            </Popover.Popup>
          </Popover.Positioner>
        </Popover.Portal>
      </Popover.Root>
    </span>
  )
}
