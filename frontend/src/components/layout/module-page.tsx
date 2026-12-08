"use client"

import { Layers3 } from "lucide-react"

export function ModulePage({ title, description }: {
  title: string
  description: string
}) {
  return (
    <section className="min-h-[340px] rounded-xl border bg-card p-6 shadow-xs md:p-8">
      <div className="flex flex-wrap items-start justify-between gap-4 border-b pb-6">
        <div><p className="text-xs font-medium text-muted-foreground">当前功能</p><h2 className="mt-2 text-2xl font-semibold">{title}</h2><p className="mt-3 max-w-2xl text-sm leading-7 text-muted-foreground">{description}</p></div>
        <span className="rounded-full border px-3 py-1 text-xs font-medium text-muted-foreground">建设中</span>
      </div>
      <div className="flex min-h-48 flex-col items-center justify-center text-center"><span className="flex size-12 items-center justify-center rounded-xl bg-muted text-muted-foreground"><Layers3 className="size-5" /></span><p className="mt-4 text-sm font-medium">{title}即将开放</p><p className="mt-2 max-w-md text-xs leading-6 text-muted-foreground">业务接口接入后，这里将呈现对应的列表、表单或处理进度。</p></div>
    </section>
  )
}
