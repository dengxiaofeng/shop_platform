"use client"

import { useCallback, useEffect, useMemo, useState } from "react"

import { MenusPanel } from "@/components/layout/system-menus-panel"
import { RolesPanel } from "@/components/layout/system-roles-panel"
import { SettingsPanel } from "@/components/layout/system-settings-panel"
import { TracesPanel } from "@/components/layout/system-traces-panel"
import { UsersPanel } from "@/components/layout/system-users-panel"
import { WebhooksPanel } from "@/components/layout/system-webhooks-panel"
import { Button } from "@/components/ui/button"
import { FilterSelect, toolbarFieldClass } from "@/components/ui/filter-select"
import { api } from "@/lib/api"
import { cn } from "@/lib/utils"

type LogRow = {
  id: number
  actor: string | null
  action: string
  object_type: string
  object_id: string | null
  result: string
  ip: string | null
  changes: Record<string, unknown> | null
  created_at: string | null
}

const actionLabel: Record<string, string> = {
  "user.create": "新建账号",
  "user.update": "更新账号",
  "user.status": "启用/停用账号",
  "user.delete": "删除账号",
  "user.reset_password": "重置密码",
  "role.create": "新建角色",
  "role.update": "更新角色",
  "role.delete": "删除角色",
  "role.permissions": "调整角色权限",
  "permission.create": "新建菜单",
  "permission.update": "更新菜单",
  "permission.delete": "删除菜单",
  "settings.update": "更新系统参数",
}

export function SystemWorkspace({ pathname }: { pathname: string }) {
  return (
    <div className="space-y-4">
      {pathname === "/system/users" ? <UsersPanel /> : null}
      {pathname === "/system/roles" || pathname === "/system/permissions" ? <RolesPanel /> : null}
      {pathname === "/system/menus" ? <MenusPanel /> : null}
      {pathname === "/system/logs" ? <LogsPanel /> : null}
      {pathname === "/system/settings" ? <SettingsPanel /> : null}
      {pathname === "/system/traces" ? <TracesPanel /> : null}
      {pathname === "/system/webhooks" ? <WebhooksPanel /> : null}
    </div>
  )
}

function LogsPanel() {
  const [query, setQuery] = useState("")
  const [action, setAction] = useState("")
  const [createdFrom, setCreatedFrom] = useState("")
  const [createdTo, setCreatedTo] = useState("")
  const [page, setPage] = useState(1)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")
  const [items, setItems] = useState<LogRow[]>([])
  const [total, setTotal] = useState(0)
  const [actions, setActions] = useState<string[]>([])

  const load = useCallback(() => {
    setLoading(true)
    const params = new URLSearchParams({ page: String(page) })
    if (query.trim()) params.set("q", query.trim())
    if (action) params.set("action", action)
    if (createdFrom) params.set("created_from", createdFrom)
    if (createdTo) params.set("created_to", createdTo)
    return api<{ items: LogRow[]; total: number; filters?: { actions: string[] } }>(`/operation-logs?${params}`)
      .then((result) => {
        if (result.code !== 0 || !result.data) {
          setError(result.message || "无法加载操作日志")
          return
        }
        setItems(result.data.items)
        setTotal(result.data.total)
        setError("")
        if (result.data.filters?.actions) setActions(result.data.filters.actions)
      })
      .catch(() => setError("无法加载操作日志，请检查服务连接。"))
      .finally(() => setLoading(false))
  }, [action, createdFrom, createdTo, page, query])

  useEffect(() => {
    const timer = window.setTimeout(() => void load(), query ? 300 : 0)
    return () => window.clearTimeout(timer)
  }, [load, query])

  const groups = useMemo(() => {
    const map = new Map<string, { label: string; rows: LogRow[] }>()
    items.forEach((item) => {
      const clock = logClock(item.created_at)
      const group = map.get(clock.dateKey) ?? { label: clock.dateLabel, rows: [] }
      group.rows.push(item)
      map.set(clock.dateKey, group)
    })
    return [...map.values()]
  }, [items])

  const filtered = Boolean(query || action || createdFrom || createdTo)

  return (
    <section className="overflow-hidden rounded-xl border bg-card shadow-xs">
      <div className="grid gap-3 border-b p-4 sm:grid-cols-2 lg:grid-cols-5">
        <FilterField label="操作人或对象">
          <input aria-label="搜索日志" value={query} onChange={(event) => { setQuery(event.target.value); setPage(1) }} placeholder="姓名、用户名或对象" className={cn(toolbarFieldClass, "w-full px-3")} />
        </FilterField>
        <FilterField label="动作">
          <FilterSelect
            label="动作"
            value={action}
            onValueChange={(value) => { setAction(value); setPage(1) }}
            className="w-full"
            options={[{ value: "", label: "全部动作" }, ...actions.map((item) => ({ value: item, label: actionLabel[item] || item }))]}
          />
        </FilterField>
        <FilterField label="开始日期">
          <input type="date" aria-label="开始日期" value={createdFrom} onChange={(event) => { setCreatedFrom(event.target.value); setPage(1) }} className={cn(toolbarFieldClass, "w-full px-3")} />
        </FilterField>
        <FilterField label="结束日期">
          <input type="date" aria-label="结束日期" value={createdTo} onChange={(event) => { setCreatedTo(event.target.value); setPage(1) }} className={cn(toolbarFieldClass, "w-full px-3")} />
        </FilterField>
        <div className="flex items-end">
          <Button
            type="button"
            variant="ghost"
            className="h-9 w-full"
            disabled={!filtered}
            onClick={() => { setQuery(""); setAction(""); setCreatedFrom(""); setCreatedTo(""); setPage(1) }}
          >
            重置条件
          </Button>
        </div>
      </div>
      {error ? <p className="p-8 text-center text-sm text-destructive">{error}</p> : loading ? <p className="p-12 text-center text-sm text-muted-foreground">正在加载…</p> : !items.length ? (
        <div className="px-6 py-16 text-center">
          <p className="text-sm font-medium">{filtered ? "没有符合条件的记录" : "还没有操作记录"}</p>
          <p className="mx-auto mt-2 max-w-sm text-sm leading-6 text-muted-foreground">
            {filtered ? "换一个动作或日期范围后再查。" : "账号、角色权限和系统参数的变更会按时间记在这里。"}
          </p>
        </div>
      ) : (
        <div>
          {groups.map((group) => (
            <section key={group.label}>
              <h2 className="border-b bg-muted/30 px-5 py-2 font-mono text-xs tracking-wide text-muted-foreground">{group.label}</h2>
              <ol>
                {group.rows.map((log) => {
                  const clock = logClock(log.created_at)
                  const succeeded = log.result === "succeeded"
                  return (
                    <li key={log.id} className="grid grid-cols-[4.75rem_minmax(0,1fr)] gap-x-4 gap-y-1 border-b px-5 py-3.5 last:border-b-0 sm:grid-cols-[4.75rem_minmax(0,1fr)_7.5rem]">
                      <time dateTime={log.created_at || undefined} className="pt-0.5 font-mono text-xs tabular-nums text-muted-foreground">{clock.time}</time>
                      <div className="min-w-0">
                        <p className="text-sm">
                          <span className="font-medium">{log.actor || "系统"}</span>
                          <span className="text-muted-foreground"> · </span>
                          {actionLabel[log.action] || log.action}
                        </p>
                        <p className="mt-1 truncate text-xs text-muted-foreground">{logDetail(log)}</p>
                      </div>
                      <div className="col-start-2 flex items-center gap-3 text-xs sm:col-start-auto sm:flex-col sm:items-end sm:gap-1">
                        <span className={cn("inline-flex items-center gap-1.5", succeeded ? "text-foreground" : "text-destructive")}>
                          <span className={cn("size-1.5 rounded-full", succeeded ? "bg-foreground/70" : "bg-destructive")} aria-hidden />
                          {succeeded ? "已记录" : "未完成"}
                        </span>
                        <span className="font-mono text-[11px] text-muted-foreground">{log.ip || "无来源地址"}</span>
                      </div>
                    </li>
                  )
                })}
              </ol>
            </section>
          ))}
          {total > 20 ? (
            <div className="flex items-center justify-end gap-3 border-t px-5 py-3 text-sm">
              <span className="text-muted-foreground">共 {total} 条</span>
              <button type="button" disabled={page <= 1} onClick={() => setPage(page - 1)} className="rounded border px-3 py-1 disabled:opacity-40">上一页</button>
              <span>{page}</span>
              <button type="button" disabled={page * 20 >= total} onClick={() => setPage(page + 1)} className="rounded border px-3 py-1 disabled:opacity-40">下一页</button>
            </div>
          ) : null}
        </div>
      )}
    </section>
  )
}

function FilterField({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="space-y-1.5 text-xs text-muted-foreground">
      {label}
      {children}
    </label>
  )
}

function logClock(value: string | null) {
  if (!value) return { dateKey: "unknown", dateLabel: "时间未知", time: "—" }
  const [date, time = ""] = value.slice(0, 19).split("T")
  const [, month, day] = date.split("-")
  return { dateKey: date, dateLabel: `${Number(month)}月${Number(day)}日`, time: time.slice(0, 8) || "—" }
}

function logDetail(log: LogRow) {
  const changes = log.changes
  const fallback = `${objectName[log.object_type] || log.object_type}${log.object_id ? ` #${log.object_id}` : ""}`
  if (!changes) return fallback
  const bits: string[] = []
  if (typeof changes.username === "string") bits.push(`用户名 ${changes.username}`)
  if (typeof changes.display_name === "string") bits.push(`姓名 ${changes.display_name}`)
  if (typeof changes.name === "string" && typeof changes.code === "string") bits.push(`${changes.name}（${changes.code}）`)
  if (changes.status === "active") bits.push("启用")
  if (changes.status === "disabled") bits.push("停用")
  if (changes.status === "deleted") bits.push("已删除")
  if (Array.isArray(changes.roles) && changes.roles.length) bits.push(`角色 ${changes.roles.join("、")}`)
  if (typeof changes.code === "string" && typeof changes.name !== "string") bits.push(`角色 ${changes.code}`)
  if (typeof changes.count === "number") bits.push(`${changes.count} 项权限`)
  if (Array.isArray(changes.keys) && changes.keys.length) bits.push(changes.keys.join("、"))
  return bits.length ? bits.join(" · ") : fallback
}

const objectName: Record<string, string> = {
  user: "账号",
  role: "角色",
  permission: "菜单权限",
  system_config: "系统参数",
}
