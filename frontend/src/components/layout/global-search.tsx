"use client"

import Link from "next/link"
import { useEffect, useRef, useState } from "react"
import { Search, X } from "lucide-react"
import { navigation } from "@/config/navigation"
import { findMenuSection } from "@/config/menu"

export function GlobalSearch({ permissions }: { permissions: string[] }) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState("")
  const inputRef = useRef<HTMLInputElement>(null)
  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") { event.preventDefault(); setOpen((value) => !value) }
      if (event.key === "Escape") setOpen(false)
    }
    window.addEventListener("keydown", onKeyDown)
    return () => window.removeEventListener("keydown", onKeyDown)
  }, [])
  useEffect(() => { if (open) inputRef.current?.focus() }, [open])
  const items = navigation.flatMap((group) => group.items.map((item) => ({ ...item, group: findMenuSection(item.href)?.title ?? group.title, title: item.href === "/ai/recognition" ? "新增商品 · 图片识别" : item.href === "/import" ? "新增商品 · Excel 导入" : item.title })))
    .filter((item) => permissions.includes(item.permission))
    .filter((item) => `${item.title} ${item.group}`.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()))
  return <>
    <button type="button" onClick={() => setOpen(true)} className="hidden h-9 w-56 items-center gap-2 rounded-md border bg-background px-3 text-sm text-muted-foreground shadow-xs hover:bg-accent focus-visible:outline-2 focus-visible:outline-ring sm:flex lg:w-72"><Search className="size-4" /><span className="flex-1 text-left">搜索功能...</span><kbd className="rounded border px-1.5 py-0.5 text-[10px]">⌘ K</kbd></button>
    <button type="button" onClick={() => setOpen(true)} aria-label="搜索功能" className="rounded-md p-2 hover:bg-accent sm:hidden"><Search className="size-4" /></button>
    {open && <div className="fixed inset-0 z-50 flex items-start justify-center bg-black/45 px-4 pt-[12vh]" onMouseDown={(event) => { if (event.target === event.currentTarget) setOpen(false) }}><div role="dialog" aria-modal="true" aria-label="搜索功能" className="w-full max-w-xl overflow-hidden rounded-xl border bg-popover shadow-2xl"><div className="flex items-center gap-3 border-b px-4"><Search className="size-4 text-muted-foreground" /><input ref={inputRef} value={query} onChange={(event) => setQuery(event.target.value)} placeholder="搜索页面或功能..." className="h-14 min-w-0 flex-1 bg-transparent text-sm outline-none" /><button onClick={() => setOpen(false)} aria-label="关闭搜索" className="rounded p-1 hover:bg-accent"><X className="size-4" /></button></div><div className="max-h-80 overflow-y-auto p-2">{items.length ? items.slice(0, 15).map((item) => <Link key={item.href} href={item.href} onClick={() => { setOpen(false); setQuery("") }} className="flex items-center justify-between rounded-md px-3 py-2.5 text-sm hover:bg-accent focus-visible:outline-2 focus-visible:outline-ring"><span>{item.title}</span><span className="text-xs text-muted-foreground">{item.group}</span></Link>) : <p className="px-3 py-8 text-center text-sm text-muted-foreground">没有找到匹配的功能</p>}</div><div className="border-t px-4 py-2 text-xs text-muted-foreground">按 Esc 关闭</div></div></div>}
  </>
}
