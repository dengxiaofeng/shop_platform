"use client"

import { useCallback, useEffect, useMemo, useState } from "react"
import { Plus, Shield } from "lucide-react"
import { toast } from "sonner"

import { usePermissions } from "@/components/layout/permissions-context"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import { api } from "@/lib/api"
import { cn } from "@/lib/utils"

type RoleRef = { id: number; code: string; name: string }
type UserRow = {
  id: number
  username: string
  display_name: string
  email: string | null
  phone: string | null
  status: string
  must_change_password: boolean
  last_login_at: string | null
  created_at: string | null
  roles: RoleRef[]
}
type UserList = { items: UserRow[]; total: number; summary: { total: number; active: number; disabled: number } }
type RoleRow = { id: number; code: string; name: string; description: string | null; is_system: boolean; user_count: number; permission_count: number }
type PermissionRow = { id: number; code: string; name: string; perm_type: string; type_label: string }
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
type SettingRow = { key: string; value: unknown; description: string | null; updated_at: string | null; readonly: boolean }

const actionLabel: Record<string, string> = {
  "user.create": "新建员工",
  "user.update": "更新员工",
  "user.reset_password": "重置密码",
  "role.permissions": "调整角色权限",
  "settings.update": "更新系统参数",
}

export function SystemWorkspace({ pathname }: { pathname: string }) {
  return (
    <div className="space-y-4">
      {pathname === "/system/users" ? <UsersPanel /> : null}
      {pathname === "/system/roles" || pathname === "/system/permissions" ? <RolesPanel /> : null}
      {pathname === "/system/logs" ? <LogsPanel /> : null}
      {pathname === "/system/settings" ? <SettingsPanel /> : null}
    </div>
  )
}

function UsersPanel() {
  const permissions = usePermissions()
  const canManage = permissions.includes("user.manage")
  const [query, setQuery] = useState("")
  const [status, setStatus] = useState("all")
  const [data, setData] = useState<UserList | null>(null)
  const [roles, setRoles] = useState<RoleRow[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")
  const [open, setOpen] = useState(false)
  const [editing, setEditing] = useState<UserRow | null>(null)

  const load = useCallback(() => {
    setLoading(true)
    const params = new URLSearchParams({ status })
    if (query.trim()) params.set("q", query.trim())
    return api<UserList>(`/users?${params}`)
      .then((result) => {
        if (result.code !== 0) {
          setError(result.message)
          return
        }
        setData(result.data as UserList)
        setError("")
      })
      .catch(() => setError("无法加载员工"))
      .finally(() => setLoading(false))
  }, [query, status])

  useEffect(() => {
    const timer = window.setTimeout(() => void load(), query ? 300 : 0)
    return () => window.clearTimeout(timer)
  }, [load, query])

  useEffect(() => {
    api<{ items: RoleRow[] }>("/roles")
      .then((result) => {
        if (result.code === 0 && result.data) setRoles(result.data.items)
      })
      .catch(() => {})
  }, [])

  return (
    <>
      <section className="overflow-hidden rounded-xl border bg-card shadow-xs">
        <div className="flex flex-wrap items-center gap-2 border-b p-4">
          <input
            aria-label="搜索员工"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="姓名、用户名或邮箱"
            className="h-9 min-w-48 flex-1 rounded-md border bg-background px-3 text-sm sm:max-w-xs"
          />
          <select aria-label="员工状态" value={status} onChange={(event) => setStatus(event.target.value)} className="h-9 rounded-md border bg-background px-3 text-sm">
            <option value="all">全部状态</option>
            <option value="active">在职</option>
            <option value="disabled">已停用</option>
          </select>
          {canManage ? (
            <Button type="button" className="ml-auto gap-2" onClick={() => { setEditing(null); setOpen(true) }}>
              <Plus className="size-4" />
              新建员工
            </Button>
          ) : null}
        </div>
        {error ? <p className="p-8 text-center text-sm text-destructive">{error}</p> : loading ? <p className="p-12 text-center text-sm text-muted-foreground">正在加载…</p> : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[860px] text-left text-sm">
              <thead className="border-b bg-muted/35 text-xs text-muted-foreground">
                <tr>
                  {["员工", "角色", "状态", "最近登录", "操作"].map((name) => <th key={name} className="px-5 py-3 font-medium">{name}</th>)}
                </tr>
              </thead>
              <tbody className="divide-y">
                {data?.items.map((user) => (
                  <tr key={user.id}>
                    <td className="px-5 py-3">
                      <p className="font-medium">{user.display_name}</p>
                      <p className="mt-1 text-xs text-muted-foreground">{user.username}{user.email ? ` · ${user.email}` : ""}</p>
                    </td>
                    <td className="px-5 py-3 text-muted-foreground">{user.roles.map((role) => role.name).join("、") || "—"}</td>
                    <td className="px-5 py-3">{user.status === "active" ? "在职" : "已停用"}{user.must_change_password ? " · 待改密" : ""}</td>
                    <td className="px-5 py-3 text-muted-foreground">{user.last_login_at?.slice(0, 16).replace("T", " ") || "—"}</td>
                    <td className="px-5 py-3">
                      {canManage ? <Button type="button" size="sm" variant="outline" onClick={() => { setEditing(user); setOpen(true) }}>编辑</Button> : <span className="text-muted-foreground">—</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!data?.items.length ? <p className="p-12 text-center text-sm text-muted-foreground">暂无员工</p> : null}
          </div>
        )}
      </section>
      <UserSheet open={open} user={editing} roles={roles} onOpenChange={setOpen} onSaved={load} />
    </>
  )
}

function UserSheet({ open, user, roles, onOpenChange, onSaved }: { open: boolean; user: UserRow | null; roles: RoleRow[]; onOpenChange: (open: boolean) => void; onSaved: () => void }) {
  const [displayName, setDisplayName] = useState("")
  const [username, setUsername] = useState("")
  const [email, setEmail] = useState("")
  const [phone, setPhone] = useState("")
  const [password, setPassword] = useState("")
  const [status, setStatus] = useState("active")
  const [roleIds, setRoleIds] = useState<number[]>([])
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    if (!open) return
    setDisplayName(user?.display_name || "")
    setUsername(user?.username || "")
    setEmail(user?.email || "")
    setPhone(user?.phone || "")
    setPassword("")
    setStatus(user?.status || "active")
    setRoleIds(user?.roles.map((role) => role.id) || [])
  }, [open, user])

  async function save(event: React.FormEvent) {
    event.preventDefault()
    setSaving(true)
    try {
      const result = user
        ? await api(`/users/${user.id}`, { method: "PUT", body: JSON.stringify({ display_name: displayName, email, phone, status, role_ids: roleIds }) })
        : await api("/users", { method: "POST", body: JSON.stringify({ username, display_name: displayName, email, phone, password, role_ids: roleIds }) })
      if (result.code !== 0) {
        toast.error(result.message)
        return
      }
      if (user && password) {
        const reset = await api(`/users/${user.id}/reset-password`, { method: "POST", body: JSON.stringify({ password }) })
        if (reset.code !== 0) {
          toast.error(reset.message)
          return
        }
      }
      toast.success(user ? "员工已更新" : "员工已创建")
      onOpenChange(false)
      onSaved()
    } catch {
      toast.error("保存失败")
    } finally {
      setSaving(false)
    }
  }

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent className="flex w-full flex-col sm:max-w-md">
        <SheetHeader className="border-b pb-4">
          <SheetTitle>{user ? "编辑员工" : "新建员工"}</SheetTitle>
          <SheetDescription>{user ? "可调整角色、状态，留空则不重置密码。" : "创建后首次登录需要修改密码。"}</SheetDescription>
        </SheetHeader>
        <form onSubmit={save} className="flex flex-1 flex-col gap-4 overflow-y-auto p-4">
          {!user ? <Field label="用户名"><Input value={username} onChange={(event) => setUsername(event.target.value)} required /></Field> : null}
          <Field label="姓名"><Input value={displayName} onChange={(event) => setDisplayName(event.target.value)} required /></Field>
          <Field label="邮箱"><Input value={email} onChange={(event) => setEmail(event.target.value)} type="email" /></Field>
          <Field label="手机"><Input value={phone} onChange={(event) => setPhone(event.target.value)} /></Field>
          <Field label={user ? "重置密码（可选）" : "初始密码"}><Input value={password} onChange={(event) => setPassword(event.target.value)} type="password" minLength={user ? undefined : 8} required={!user} /></Field>
          {user ? (
            <Field label="状态">
              <select value={status} onChange={(event) => setStatus(event.target.value)} className="h-9 w-full rounded-md border bg-background px-3 text-sm">
                <option value="active">在职</option>
                <option value="disabled">停用</option>
              </select>
            </Field>
          ) : null}
          <fieldset className="space-y-2">
            <legend className="text-sm font-medium">角色</legend>
            <div className="space-y-2">
              {roles.map((role) => (
                <label key={role.id} className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={roleIds.includes(role.id)}
                    onChange={(event) => setRoleIds((current) => event.target.checked ? [...current, role.id] : current.filter((id) => id !== role.id))}
                  />
                  {role.name}
                </label>
              ))}
            </div>
          </fieldset>
          <Button type="submit" disabled={saving} className="mt-auto">{saving ? "保存中…" : "保存"}</Button>
        </form>
      </SheetContent>
    </Sheet>
  )
}

function RolesPanel() {
  const permissions = usePermissions()
  const canManage = permissions.includes("role.manage")
  const [roles, setRoles] = useState<RoleRow[]>([])
  const [catalog, setCatalog] = useState<PermissionRow[]>([])
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [checked, setChecked] = useState<number[]>([])
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)

  const load = useCallback(() => {
    setLoading(true)
    Promise.all([api<{ items: RoleRow[] }>("/roles"), api<{ items: PermissionRow[] }>("/permissions")])
      .then(([roleResult, permissionResult]) => {
        if (roleResult.code !== 0 || !roleResult.data) {
          toast.error(roleResult.message)
          return
        }
        setRoles(roleResult.data.items)
        setCatalog(permissionResult.data?.items || [])
        setSelectedId((current) => current ?? roleResult.data?.items[0]?.id ?? null)
      })
      .catch(() => toast.error("无法加载角色"))
      .finally(() => setLoading(false))
  }, [])

  useEffect(() => { void load() }, [load])

  useEffect(() => {
    if (selectedId == null) return
    api<{ permission_ids: number[] }>(`/roles/${selectedId}`)
      .then((result) => {
        if (result.code === 0 && result.data) setChecked(result.data.permission_ids)
      })
      .catch(() => {})
  }, [selectedId])

  const groups = useMemo(() => {
    const map = new Map<string, PermissionRow[]>()
    catalog.forEach((item) => {
      const list = map.get(item.type_label) || []
      list.push(item)
      map.set(item.type_label, list)
    })
    return [...map.entries()]
  }, [catalog])

  const selected = roles.find((role) => role.id === selectedId)

  async function savePermissions() {
    if (selectedId == null) return
    setSaving(true)
    try {
      const result = await api(`/roles/${selectedId}/permissions`, { method: "PUT", body: JSON.stringify({ permission_ids: checked }) })
      if (result.code !== 0) {
        toast.error(result.message)
        return
      }
      toast.success("角色权限已保存")
      void load()
    } catch {
      toast.error("保存失败")
    } finally {
      setSaving(false)
    }
  }

  return (
    <section className="overflow-hidden rounded-xl border bg-card shadow-xs">
      <div className="flex items-center justify-between gap-3 border-b p-5">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">角色与权限</h1>
          <p className="mt-1 text-sm text-muted-foreground">选择角色后勾选权限。系统角色编码不可改，权限可以调整。</p>
        </div>
        {canManage ? <Button type="button" disabled={!selected || saving} onClick={savePermissions}>{saving ? "保存中…" : "保存权限"}</Button> : null}
      </div>
      {loading ? <p className="p-12 text-center text-sm text-muted-foreground">正在加载…</p> : (
        <div className="grid min-h-[480px] lg:grid-cols-[280px_minmax(0,1fr)]">
          <div className="border-b lg:border-r lg:border-b-0">
            {roles.map((role) => (
              <button
                key={role.id}
                type="button"
                onClick={() => setSelectedId(role.id)}
                className={cn("flex w-full items-start justify-between gap-3 px-5 py-4 text-left hover:bg-muted/40", selectedId === role.id && "bg-muted/50")}
              >
                <span>
                  <span className="block text-sm font-medium">{role.name}</span>
                  <span className="mt-1 block text-xs text-muted-foreground">{role.code} · {role.user_count} 人</span>
                </span>
                <span className="text-xs text-muted-foreground">{role.permission_count}</span>
              </button>
            ))}
          </div>
          <div className="space-y-5 p-5">
            {selected ? (
              <>
                <div>
                  <p className="flex items-center gap-2 text-sm font-medium"><Shield className="size-4 text-muted-foreground" />{selected.name}</p>
                  <p className="mt-1 text-sm text-muted-foreground">{selected.description || "暂无说明"}</p>
                </div>
                {groups.map(([label, items]) => (
                  <fieldset key={label}>
                    <legend className="mb-2 text-xs font-medium tracking-wide text-muted-foreground uppercase">{label}</legend>
                    <div className="grid gap-2 sm:grid-cols-2">
                      {items.map((item) => (
                        <label key={item.id} className="flex items-start gap-2 rounded-md border px-3 py-2 text-sm">
                          <input
                            type="checkbox"
                            className="mt-0.5"
                            disabled={!canManage}
                            checked={checked.includes(item.id)}
                            onChange={(event) => setChecked((current) => event.target.checked ? [...current, item.id] : current.filter((id) => id !== item.id))}
                          />
                          <span>
                            <span className="block">{item.name}</span>
                            <span className="block font-mono text-[11px] text-muted-foreground">{item.code}</span>
                          </span>
                        </label>
                      ))}
                    </div>
                  </fieldset>
                ))}
              </>
            ) : <p className="text-sm text-muted-foreground">暂无角色</p>}
          </div>
        </div>
      )}
    </section>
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
          <input aria-label="搜索日志" value={query} onChange={(event) => { setQuery(event.target.value); setPage(1) }} placeholder="姓名、用户名或对象" className="h-9 w-full rounded-md border bg-background px-3 text-sm" />
        </FilterField>
        <FilterField label="动作">
          <select aria-label="动作" value={action} onChange={(event) => { setAction(event.target.value); setPage(1) }} className="h-9 w-full rounded-md border bg-background px-3 text-sm">
            <option value="">全部动作</option>
            {actions.map((item) => <option key={item} value={item}>{actionLabel[item] || item}</option>)}
          </select>
        </FilterField>
        <FilterField label="开始日期">
          <input type="date" aria-label="开始日期" value={createdFrom} onChange={(event) => { setCreatedFrom(event.target.value); setPage(1) }} className="h-9 w-full rounded-md border bg-background px-3 text-sm" />
        </FilterField>
        <FilterField label="结束日期">
          <input type="date" aria-label="结束日期" value={createdTo} onChange={(event) => { setCreatedTo(event.target.value); setPage(1) }} className="h-9 w-full rounded-md border bg-background px-3 text-sm" />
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
            {filtered ? "换一个动作或日期范围后再查。" : "员工、角色权限和系统参数的变更会按时间记在这里。"}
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
  if (changes.status === "active") bits.push("在职")
  if (changes.status === "disabled") bits.push("已停用")
  if (Array.isArray(changes.roles) && changes.roles.length) bits.push(`角色 ${changes.roles.join("、")}`)
  if (typeof changes.code === "string") bits.push(`角色 ${changes.code}`)
  if (typeof changes.count === "number") bits.push(`${changes.count} 项权限`)
  if (Array.isArray(changes.keys) && changes.keys.length) bits.push(changes.keys.join("、"))
  return bits.length ? bits.join(" · ") : fallback
}

const objectName: Record<string, string> = {
  user: "员工",
  role: "角色",
  system_config: "系统参数",
}

function SettingsPanel() {
  const permissions = usePermissions()
  const canManage = permissions.includes("settings.manage")
  const [items, setItems] = useState<SettingRow[]>([])
  const [draft, setDraft] = useState<Record<string, string>>({})
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    api<{ items: SettingRow[] }>("/settings")
      .then((result) => {
        if (result.code !== 0 || !result.data) {
          toast.error(result.message)
          return
        }
        setItems(result.data.items)
        setDraft(Object.fromEntries(result.data.items.map((item) => [item.key, stringifySetting(item.value)])))
      })
      .catch(() => toast.error("无法加载系统参数"))
      .finally(() => setLoading(false))
  }, [])

  async function save() {
    setSaving(true)
    try {
      const payload = items.filter((item) => !item.readonly).map((item) => ({ key: item.key, value: parseSetting(item.value, draft[item.key] ?? "") }))
      const result = await api("/settings", { method: "PUT", body: JSON.stringify({ items: payload }) })
      if (result.code !== 0) {
        toast.error(result.message)
        return
      }
      toast.success("系统参数已保存")
    } catch {
      toast.error("保存失败，请检查数字和 JSON 格式")
    } finally {
      setSaving(false)
    }
  }

  return (
    <section className="overflow-hidden rounded-xl border bg-card shadow-xs">
      <div className="flex items-center justify-between gap-3 border-b p-5">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">系统参数</h1>
          <p className="mt-1 text-sm text-muted-foreground">图片、任务、分页与识别超时。版本号只读。</p>
        </div>
        {canManage ? <Button type="button" disabled={saving || loading} onClick={save}>{saving ? "保存中…" : "保存参数"}</Button> : null}
      </div>
      {loading ? <p className="p-12 text-center text-sm text-muted-foreground">正在加载…</p> : (
        <div className="divide-y">
          {items.map((item) => (
            <label key={item.key} className="grid gap-2 px-5 py-4 md:grid-cols-[minmax(0,1fr)_minmax(220px,360px)] md:items-center">
              <span>
                <span className="block text-sm font-medium">{item.description || item.key}</span>
                <span className="mt-1 block font-mono text-xs text-muted-foreground">{item.key}</span>
              </span>
              <Input
                aria-label={item.key}
                value={draft[item.key] ?? ""}
                disabled={item.readonly || !canManage}
                onChange={(event) => setDraft((current) => ({ ...current, [item.key]: event.target.value }))}
              />
            </label>
          ))}
        </div>
      )}
    </section>
  )
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return <div className="space-y-2"><Label>{label}</Label>{children}</div>
}

function stringifySetting(value: unknown) {
  if (typeof value === "string") return value
  return JSON.stringify(value)
}

function parseSetting(original: unknown, text: string) {
  if (typeof original === "number") {
    const value = Number(text)
    if (!Number.isFinite(value)) throw new Error("invalid number")
    return value
  }
  if (typeof original === "string") return text
  return JSON.parse(text)
}
