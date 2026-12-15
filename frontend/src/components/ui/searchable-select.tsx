"use client"

import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties } from "react"
import { createPortal } from "react-dom"
import { ChevronDown, Loader2, X } from "lucide-react"

import { cn } from "@/lib/utils"

const useIsomorphicLayoutEffect = typeof window !== "undefined" ? useLayoutEffect : useEffect

const LIST_GAP = 4
const VIEWPORT_MARGIN = 8
const MAX_LIST_HEIGHT = 240
// 初始隐藏：等 layout effect 根据触发器位置完成定位后再显示，避免首帧闪烁
const HIDDEN_LIST_STYLE: CSSProperties = {
  position: "fixed",
  left: 0,
  top: 0,
  maxHeight: MAX_LIST_HEIGHT,
  zIndex: 100,
  visibility: "hidden",
}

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
  /** 展开/收起时回调（可用于下拉展开时按需加载数据） */
  onOpenChange?: (open: boolean) => void
  /** 允许自由输入：候选无精确匹配时，回车/失焦保留输入值 */
  allowCustom?: boolean
  /** 未选值（value 为空）时的默认展示文案，用于「不关联」等空值选项 */
  emptyOptionLabel?: string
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
  onOpenChange,
  allowCustom,
  emptyOptionLabel,
}: SearchableSelectProps) {
  const autoId = useId()
  const inputId = idProp ?? autoId
  const listboxId = `${inputId}-listbox`
  const rootRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  const listRef = useRef<HTMLUListElement>(null)

  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState("")
  const [options, setOptions] = useState<SearchableSelectOption[]>([])
  const [loading, setLoading] = useState(false)
  const [activeIndex, setActiveIndex] = useState(-1)
  const [displayLabel, setDisplayLabel] = useState(selectedLabel ?? (value ? "" : emptyOptionLabel ?? ""))
  const [listStyle, setListStyle] = useState<CSSProperties>(HIDDEN_LIST_STYLE)

  const selected = options.find((option) => option.value === value)

  const onOpenChangeRef = useRef(onOpenChange)
  useEffect(() => {
    onOpenChangeRef.current = onOpenChange
  }, [onOpenChange])
  useEffect(() => {
    onOpenChangeRef.current?.(open)
  }, [open])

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
      setDisplayLabel(emptyOptionLabel ?? "")
      return
    }
    if (selected) setDisplayLabel(selected.label)
  }, [value, selected, emptyOptionLabel])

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
      const target = event.target as Node
      if (rootRef.current?.contains(target) || listRef.current?.contains(target)) return
      setOpen(false)
    }
    document.addEventListener("mousedown", onPointerDown)
    return () => document.removeEventListener("mousedown", onPointerDown)
  }, [open])

  // 下拉列表渲染到 body 并使用 fixed 定位：避免被卡片 overflow-hidden / 滚动容器裁剪遮挡
  const updateListPosition = useCallback(() => {
    const anchor = rootRef.current
    if (!anchor) return
    const rect = anchor.getBoundingClientRect()
    const width = Math.min(rect.width, window.innerWidth - VIEWPORT_MARGIN * 2)
    const spaceBelow = window.innerHeight - rect.bottom - LIST_GAP - VIEWPORT_MARGIN
    const spaceAbove = rect.top - LIST_GAP - VIEWPORT_MARGIN
    const openUp = spaceBelow < 120 && spaceAbove > spaceBelow
    const maxHeight = Math.max(80, Math.min(MAX_LIST_HEIGHT, openUp ? spaceAbove : spaceBelow))
    setListStyle({
      position: "fixed",
      left: Math.max(VIEWPORT_MARGIN, Math.min(rect.left, window.innerWidth - width - VIEWPORT_MARGIN)),
      top: openUp ? undefined : rect.bottom + LIST_GAP,
      bottom: openUp ? window.innerHeight - rect.top + LIST_GAP : undefined,
      width,
      maxHeight,
      zIndex: 100,
    })
  }, [])

  useIsomorphicLayoutEffect(() => {
    if (!open) {
      setListStyle(HIDDEN_LIST_STYLE)
      return
    }
    updateListPosition()
    const handleResize = () => updateListPosition()
    const handleScroll = (event: Event) => {
      if (event.target instanceof Node && listRef.current?.contains(event.target)) return
      updateListPosition()
    }
    window.addEventListener("resize", handleResize)
    window.addEventListener("scroll", handleScroll, true)
    return () => {
      window.removeEventListener("resize", handleResize)
      window.removeEventListener("scroll", handleScroll, true)
    }
  }, [open, updateListPosition])

  function choose(option: SearchableSelectOption) {
    onValueChange(option.value)
    setDisplayLabel(option.label)
    setQuery("")
    setOpen(false)
  }

  const customText = query.trim()
  const showCustom =
    Boolean(allowCustom) &&
    open &&
    customText !== "" &&
    !options.some((option) => option.value.toLowerCase() === customText.toLowerCase())
  const totalRows = options.length + (showCustom ? 1 : 0)

  function chooseCustom(text: string) {
    choose({ value: text, label: text })
  }

  function clearSelection(event: React.MouseEvent) {
    event.stopPropagation()
    onValueChange("")
    setDisplayLabel(emptyOptionLabel ?? "")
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
          onBlur={(event) => {
            // 失焦到组件外时，自由输入有内容则保留为自定义值
            const next = event.relatedTarget as Node | null
            if (rootRef.current?.contains(next) || listRef.current?.contains(next)) return
            if (allowCustom && customText) chooseCustom(customText)
          }}
          onKeyDown={(event) => {
            if (event.key === "Escape") {
              setOpen(false)
              setQuery("")
              return
            }
            if (event.key === "Enter") {
              if (options[activeIndex]) {
                event.preventDefault()
                choose(options[activeIndex])
              } else if (showCustom && activeIndex >= options.length) {
                event.preventDefault()
                chooseCustom(customText)
              } else if (allowCustom && customText) {
                event.preventDefault()
                chooseCustom(customText)
              }
              return
            }
            if (!totalRows) return
            if (event.key === "ArrowDown") {
              event.preventDefault()
              setActiveIndex((current) => (current + 1) % totalRows)
            }
            if (event.key === "ArrowUp") {
              event.preventDefault()
              setActiveIndex((current) => (current - 1 + totalRows) % totalRows)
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

      {showList && typeof document !== "undefined"
        ? createPortal(
            <ul
              ref={listRef}
              id={listboxId}
              role="listbox"
              style={listStyle}
              className="overflow-auto rounded-md border bg-card py-1 text-foreground shadow-md"
            >
              {loading && !options.length ? (
                <li className="px-3 py-2 text-sm text-muted-foreground">加载中…</li>
              ) : null}
              {!loading && !options.length && !showCustom ? (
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
              {showCustom ? (
                <li role="option" aria-selected={false}>
                  <button
                    type="button"
                    className={cn(
                      "flex w-full items-center gap-1 px-3 py-2 text-left text-sm hover:bg-muted",
                      activeIndex === options.length && "bg-muted",
                    )}
                    onMouseEnter={() => setActiveIndex(options.length)}
                    onClick={() => chooseCustom(customText)}
                  >
                    使用自定义值「{customText}」
                  </button>
                </li>
              ) : null}
            </ul>,
            document.body,
          )
        : null}
    </div>
  )
}