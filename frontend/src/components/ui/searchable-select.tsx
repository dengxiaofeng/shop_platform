"use client"

import { useCallback, useEffect, useId, useRef, useState } from "react"
import { ChevronDown, Loader2, X } from "lucide-react"

import { cn } from "@/lib/utils"

export type SearchableSelectOption = {
  value: string
  label: string
  hint?: string
}

type SearchableSelectProps = {
  id?: string
  value: string
  onValueChange: (value: string) => void
  placeholder?: string
  searchPlaceholder?: string
  disabled?: boolean
  emptyText?: string
  className?: string
  loadOptions: (query: string) => Promise<SearchableSelectOption[]>
  /** 已选 id 对应展示名（父级已知时传入，避免额外请求） */
  selectedLabel?: string
}

export function SearchableSelect({
  id: idProp,
  value,
  onValueChange,
  placeholder = "请选择",
  searchPlaceholder = "搜索…",
  disabled,
  emptyText = "无匹配结果",
  className,
  loadOptions,
  selectedLabel,
}: SearchableSelectProps) {
  const autoId = useId()
  const inputId = idProp ?? autoId
  const listboxId = `${inputId}-listbox`
  const rootRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)

  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState("")
  const [options, setOptions] = useState<SearchableSelectOption[]>([])
  const [loading, setLoading] = useState(false)
  const [activeIndex, setActiveIndex] = useState(-1)
  const [displayLabel, setDisplayLabel] = useState(selectedLabel ?? "")

  const selected = options.find((option) => option.value === value)

  useEffect(() => {
    if (selectedLabel) setDisplayLabel(selectedLabel)
  }, [selectedLabel])

  useEffect(() => {
    if (!value || selectedLabel || displayLabel) return
    let cancelled = false
    void (async () => {
      const items = await loadOptions("")
      if (cancelled) return
      const match = items.find((item) => item.value === value)
      if (match) setDisplayLabel(match.label)
    })()
    return () => {
      cancelled = true
    }
  }, [value, selectedLabel, displayLabel, loadOptions])

  useEffect(() => {
    if (selected && !open) setDisplayLabel(selected.label)
  }, [selected, open])

  useEffect(() => {
    if (!value) {
      setDisplayLabel("")
      return
    }
    if (selected) setDisplayLabel(selected.label)
  }, [value, selected])

  const runSearch = useCallback(
    async (nextQuery: string) => {
      setLoading(true)
      try {
        const items = await loadOptions(nextQuery)
        setOptions(items)
        if (value) {
          const match = items.find((item) => item.value === value)
          if (match) setDisplayLabel(match.label)
        }
        setActiveIndex(items.length ? 0 : -1)
      } finally {
        setLoading(false)
      }
    },
    [loadOptions, value],
  )

  useEffect(() => {
    if (!open) return
    const timer = window.setTimeout(() => void runSearch(query), query ? 200 : 0)
    return () => window.clearTimeout(timer)
  }, [open, query, runSearch])

  useEffect(() => {
    if (!open) return
    function onPointerDown(event: MouseEvent) {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false)
    }
    document.addEventListener("mousedown", onPointerDown)
    return () => document.removeEventListener("mousedown", onPointerDown)
  }, [open])

  function choose(option: SearchableSelectOption) {
    onValueChange(option.value)
    setDisplayLabel(option.label)
    setQuery("")
    setOpen(false)
  }

  function clearSelection(event: React.MouseEvent) {
    event.stopPropagation()
    onValueChange("")
    setDisplayLabel("")
    setQuery("")
    inputRef.current?.focus()
  }

  const showList = open && !disabled
  const inputValue = open ? query : displayLabel

  return (
    <div ref={rootRef} className={cn("relative", className)}>
      <div
        className={cn(
          "flex h-9 w-full items-center gap-1 rounded-md border border-input bg-background pl-3 pr-1 text-sm shadow-xs transition-colors",
          "focus-within:border-ring focus-within:ring-2 focus-within:ring-ring/40",
          disabled && "cursor-not-allowed bg-muted/40 opacity-70",
        )}
      >
        <input
          ref={inputRef}
          id={inputId}
          type="text"
          role="combobox"
          aria-expanded={showList}
          aria-controls={listboxId}
          aria-autocomplete="list"
          disabled={disabled}
          value={inputValue}
          placeholder={open ? searchPlaceholder : value ? undefined : placeholder}
          className="min-w-0 flex-1 bg-transparent py-1 outline-none placeholder:text-muted-foreground disabled:cursor-not-allowed"
          onFocus={() => {
            if (disabled) return
            setOpen(true)
            setQuery("")
          }}
          onChange={(event) => {
            setQuery(event.target.value)
            if (!open) setOpen(true)
          }}
          onKeyDown={(event) => {
            if (event.key === "Escape") {
              setOpen(false)
              setQuery("")
              return
            }
            if (!options.length) return
            if (event.key === "ArrowDown") {
              event.preventDefault()
              setActiveIndex((current) => (current + 1) % options.length)
            }
            if (event.key === "ArrowUp") {
              event.preventDefault()
              setActiveIndex((current) => (current - 1 + options.length) % options.length)
            }
            if (event.key === "Enter" && activeIndex >= 0 && options[activeIndex]) {
              event.preventDefault()
              choose(options[activeIndex])
            }
          }}
        />
        {value && !disabled ? (
          <button
            type="button"
            aria-label="清除选择"
            className="rounded-md p-1.5 text-muted-foreground hover:bg-muted hover:text-foreground"
            onClick={clearSelection}
          >
            <X className="size-3.5" />
          </button>
        ) : null}
        <button
          type="button"
          tabIndex={-1}
          aria-label="展开选项"
          disabled={disabled}
          className="rounded-md p-1.5 text-muted-foreground hover:bg-muted disabled:pointer-events-none"
          onClick={() => {
            if (disabled) return
            setOpen((current) => !current)
            if (!open) inputRef.current?.focus()
          }}
        >
          {loading ? <Loader2 className="size-3.5 animate-spin" /> : <ChevronDown className="size-3.5" />}
        </button>
      </div>

      {showList ? (
        <ul
          id={listboxId}
          role="listbox"
          className="absolute z-50 mt-1 max-h-60 w-full overflow-auto rounded-md border bg-card py-1 text-foreground shadow-md"
        >
          {loading && !options.length ? (
            <li className="px-3 py-2 text-sm text-muted-foreground">加载中…</li>
          ) : null}
          {!loading && !options.length ? (
            <li className="px-3 py-2 text-sm text-muted-foreground">{emptyText}</li>
          ) : null}
          {options.map((option, index) => (
            <li key={option.value} role="option" aria-selected={option.value === value}>
              <button
                type="button"
                className={cn(
                  "flex w-full flex-col items-start gap-0.5 px-3 py-2 text-left text-sm hover:bg-muted",
                  option.value === value && "bg-muted/60",
                  index === activeIndex && "bg-muted",
                )}
                onMouseEnter={() => setActiveIndex(index)}
                onClick={() => choose(option)}
              >
                <span>{option.label}</span>
                {option.hint ? <span className="text-xs text-muted-foreground">{option.hint}</span> : null}
              </button>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  )
}