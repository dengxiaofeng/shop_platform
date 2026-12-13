"use client"

import { useCallback, useEffect, useState } from "react"
import { KeyRound, Pencil, Plus, RefreshCw, Trash2 } from "lucide-react"
import { toast } from "sonner"

import { useConfirm } from "@/components/layout/confirm-provider"
import { usePermissions } from "@/components/layout/permissions-context"
import { Button } from "@/components/ui/button"
import { FilterSelect, toolbarFieldClass } from "@/components/ui/filter-select"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { api } from "@/lib/api"
import { cn } from "@/lib/utils"

type RoleRef = { id: number; code: string; name: string }
type RoleOption = RoleRef & { is_system?: boolean }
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

function formatTime(value: string | null) {
  if (!value) return "—"
  return value.slice(0, 16).replace("T", " ")
}

export function UsersPanel() {
  const permissions = usePermissions()
  const confirm = useConfirm()
  const canManage = permissions.includes("user.manage")
  const [query, setQuery] = useState("")
  const [status, setStatus] = useState("all")
  const [data, setData] = useState<UserList | null>(null)
  const [roles, setRoles] = useState<RoleOption[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")
  const [busyId, setBusyId] = useState<number | null>(null)
  const [formOpen, setFormOpen] = useState(false)
  const [editing, setEditing] = useState<UserRow | null>(null)
  const [resetUser, setResetUser] = useState<UserRow | null>(null)

  const load = useCallback(() => {
    setLoading(true)
    const params = new URLSearchParams({ status })
    if (query.trim()) params.set("q", query.trim())
    return api<UserList>(`/users?${params}`)
      .then((result) => {
        if (result.code !== 0 || !result.data) {
          setError(result.message || "无法加载账号")
          return
        }
        setData(result.data)
        setError("")
      })
      .catch(() => setError("无法加载账号，请检查服务连接。"))
      .finally(() => setLoading(false))
  }, [query, status])

  useEffect(() => {
    const timer = window.setTimeout(() => void load(), query ? 300 : 0)
    return () => window.clearTimeout(timer)
  }, [load, query])

  useEffect(() => {
    api<{ items: RoleOption[] }>("/roles")
      .then((result) => {
        if (result.code === 0 && result.data) setRoles(result.data.items)
      })
      .catch(() => {})
  }, [])

  async function toggleStatus(user: UserRow) {
    const next = user.status === "active" ? "disabled" : "active"
    if (next === "disabled") {
      const confirmed = await confirm({
        title: "停用账号",
        description: `确定停用账号「${user.display_name}」？停用后无法登录。`,
        confirmText: "停用",
        destructive: true,
      })
      if (!confirmed) return
    }
    setBusyId(user.id)
    try {
      const result = await api<UserRow>(`/users/${user.id}/status`, {
        method: "POST",
        body: JSON.stringify({ status: next }),
      })
      if (result.code !== 0) {
        toast.error(result.message)
        return
      }
      toast.success(next === "active" ? "账号已启用" : "账号已停用")
      void load()
    } catch {
      toast.error("操作失败，请检查服务连接")
    } finally {
      setBusyId(null)
    }
  }

  async function remove(user: UserRow) {
    const confirmed = await confirm({
      title: "删除账号",
      description: `确定删除账号「${user.display_name}」（${user.username}）？删除后该账号无法登录。`,
      confirmText: "删除",
      destructive: true,
    })
    if (!confirmed) return
    setBusyId(user.id)
    try {
      const result = await api<{ id: number }>(`/users/${user.id}`, { method: "DELETE" })
      if (result.code !== 0) {
        toast.error(result.message)
        return
      }
      toast.success("账号已删除")
      void load()
    } catch {
      toast.error("删除失败，请检查服务连接")
    } finally {
      setBusyId(null)
    }
  }

  const filtered = Boolean(query || status !== "all")

  return (
    <>
      <section className="overflow-hidden rounded-xl border bg-card shadow-xs">
        <div className="flex flex-wrap items-center gap-2 border-b p-4">
          <input
            aria-label="搜索账号"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="姓名、用户名、邮箱或手机"
            className={cn(toolbarFieldClass, "min-w-48 flex-1 px-3 sm:max-w-xs")}
          />
          <FilterSelect
            label="账号状态"
            value={status}
            onValueChange={setStatus}
            options={[
              { value: "all", label: "全部状态", dot: "neutral" },
              { value: "active", label: "启用", dot: "success" },
              { value: "disabled", label: "已停用", dot: "muted" },
            ]}
          />
          <Button type="button" variant="outline" size="sm" className="gap-1.5" onClick={() => void load()}>
            <RefreshCw className="size-3.5" />
            刷新
          </Button>
          <span className="text-xs text-muted-foreground">
            共 {data?.summary.total ?? 0} 个 · 启用 {data?.summary.active ?? 0} · 停用 {data?.summary.disabled ?? 0}
          </span>
          {canManage ? (
            <Button
              type="button"
              className="ml-auto gap-1.5"
              onClick={() => {
                setEditing(null)
                setFormOpen(true)
              }}
            >
              <Plus className="size-4" />
              新建账号
            </Button>
          ) : null}
        </div>

        {error ? (
          <p className="p-8 text-center text-sm text-destructive">{error}</p>
        ) : loading && !data ? (
          <p className="p-12 text-center text-sm text-muted-foreground">正在加载…</p>
        ) : !data?.items.length ? (
          <div className="px-6 py-16 text-center">
            <p className="text-sm font-medium">{filtered ? "没有符合条件的账号" : "还没有账号"}</p>
            <p className="mx-auto mt-2 max-w-sm text-sm leading-6 text-muted-foreground">
              {filtered ? "换一个关键词或状态后再查。" : "创建后首次登录需要修改密码。"}
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[960px] text-left text-sm">
              <thead className="border-b bg-muted/35 text-xs text-muted-foreground">
                <tr>
                  {["账号", "角色", "状态", "最近登录", "操作"].map((name) => (
                    <th key={name} className="px-5 py-3 font-medium">
                      {name}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y">
                {data.items.map((user) => (
                  <tr key={user.id} className={cn("align-top", user.status !== "active" && "opacity-75")}>
                    <td className="px-5 py-3">
                      <p className="font-medium">{user.display_name}</p>
                      <p className="mt-0.5 text-xs text-muted-foreground">
                        {user.username}
                        {user.email ? ` · ${user.email}` : ""}
                        {user.phone ? ` · ${user.phone}` : ""}
                      </p>
                    </td>
                    <td className="px-5 py-3 text-muted-foreground">
                      {user.roles.map((role) => role.name).join("、") || "—"}
                    </td>
                    <td className="px-5 py-3">
                      <button
                        type="button"
                        onClick={() => void toggleStatus(user)}
                        disabled={!canManage || busyId === user.id}
                        title={user.status === "active" ? "点击停用" : "点击启用"}
                        className={cn(
                          "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium transition-colors disabled:opacity-60",
                          user.status === "active"
                            ? "border-emerald-600/25 bg-emerald-600/10 text-emerald-700 dark:text-emerald-400"
                            : "border-border bg-muted/50 text-muted-foreground"
                        )}
                      >
                        <span
                          className={cn("size-1.5 rounded-full", user.status === "active" ? "bg-emerald-600" : "bg-muted-foreground")}
                          aria-hidden
                        />
                        {user.status === "active" ? "启用" : "停用"}
                      </button>
                      {user.must_change_password ? <p className="mt-1 text-[11px] text-muted-foreground">待改密</p> : null}
                    </td>
                    <td className="px-5 py-3 text-xs text-muted-foreground">{formatTime(user.last_login_at)}</td>
                    <td className="px-5 py-3">
                      {canManage ? (
                        <div className="flex items-center gap-1">
                          <Button
                            type="button"
                            variant="outline"
                            size="xs"
                            className="gap-1"
                            onClick={() => {
                              setEditing(user)
                              setFormOpen(true)
                            }}
                          >
                            <Pencil className="size-3" />
                            编辑
                          </Button>
                          <Button
                            type="button"
                            variant="ghost"
                            size="icon-sm"
                            title="重置密码"
                            onClick={() => setResetUser(user)}
                          >
                            <KeyRound className="size-3.5" />
                          </Button>
                          <Button
                            type="button"
                            variant="ghost"
                            size="icon-sm"
                            title="删除账号"
                            className="text-destructive hover:text-destructive"
                            disabled={busyId === user.id}
                            onClick={() => void remove(user)}
                          >
                            <Trash2 className="size-3.5" />
                          </Button>
                        </div>
                      ) : (
                        <span className="text-muted-foreground">—</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {formOpen ? (
        <UserFormDialog
          key={editing?.id ?? "new"}
          user={editing}
          roles={roles}
          onClose={() => setFormOpen(false)}
          onSaved={load}
        />
      ) : null}
      {resetUser ? (
        <ResetPasswordDialog key={resetUser.id} user={resetUser} onClose={() => setResetUser(null)} />
      ) : null}
    </>
  )
}

function UserFormDialog({
  user,
  roles,
  onClose,
  onSaved,
}: {
  user: UserRow | null
  roles: RoleOption[]
  onClose: () => void
  onSaved: () => void
}) {
  const [username, setUsername] = useState(user?.username ?? "")
  const [displayName, setDisplayName] = useState(user?.display_name ?? "")
  const [email, setEmail] = useState(user?.email ?? "")
  const [phone, setPhone] = useState(user?.phone ?? "")
  const [password, setPassword] = useState("")
  const [status, setStatus] = useState(user?.status ?? "active")
  const [roleIds, setRoleIds] = useState<number[]>(() => user?.roles.map((role) => role.id) ?? [])
  const [saving, setSaving] = useState(false)

  async function save(event: React.FormEvent) {
    event.preventDefault()
    setSaving(true)
    try {
      const result = user
        ? await api<{ id: number }>(`/users/${user.id}`, {
            method: "PUT",
            body: JSON.stringify({
              display_name: displayName,
              email,
              phone,
              status,
              role_ids: roleIds,
            }),
          })
        : await api<{ id: number }>("/users", {
            method: "POST",
            body: JSON.stringify({
              username,
              display_name: displayName,
              email,
              phone,
              password,
              role_ids: roleIds,
            }),
          })
      if (result.code !== 0) {
        toast.error(result.message)
        return
      }
      toast.success(user ? "账号已更新" : "账号已创建")
      onSaved()
      onClose()
    } catch {
      toast.error("保存失败，请检查服务连接")
    } finally {
      setSaving(false)
    }
  }

  return (
    <Dialog open onOpenChange={(next) => !next && onClose()}>
      <DialogContent className="gap-0 p-0 sm:max-w-md">
        <DialogHeader className="border-b p-5 pr-10 pb-4">
          <DialogTitle>{user ? "编辑账号" : "新建账号"}</DialogTitle>
          <DialogDescription>
            {user ? "可调整姓名、联系方式、角色和状态。" : "创建后首次登录需要修改密码。"}
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={save} className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto p-5">
          {!user ? (
            <div className="space-y-2">
              <Label>用户名</Label>
              <Input value={username} onChange={(event) => setUsername(event.target.value)} required />
              <p className="text-xs text-muted-foreground">2-64 位字母、数字或 ._-</p>
            </div>
          ) : null}
          <div className="space-y-2">
            <Label>姓名</Label>
            <Input value={displayName} onChange={(event) => setDisplayName(event.target.value)} required />
          </div>
          <div className="space-y-2">
            <Label>邮箱</Label>
            <Input value={email} onChange={(event) => setEmail(event.target.value)} type="email" />
          </div>
          <div className="space-y-2">
            <Label>手机</Label>
            <Input value={phone} onChange={(event) => setPhone(event.target.value)} />
          </div>
          {!user ? (
            <div className="space-y-2">
              <Label>初始密码</Label>
              <Input
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                type="password"
                minLength={8}
                required
              />
            </div>
          ) : (
            <div className="space-y-2">
              <Label>状态</Label>
              <FilterSelect
                label="状态"
                value={status}
                highlight={false}
                onValueChange={setStatus}
                className="w-full"
                options={[
                  { value: "active", label: "启用", dot: "success" },
                  { value: "disabled", label: "停用", dot: "muted" },
                ]}
              />
            </div>
          )}
          <fieldset className="space-y-2">
            <legend className="mb-2 text-sm font-medium">角色</legend>
            <div className="grid gap-2">
              {roles.map((role) => (
                <label key={role.id} className="flex items-center gap-2 rounded-md border px-3 py-2 text-sm">
                  <input
                    type="checkbox"
                    checked={roleIds.includes(role.id)}
                    onChange={(event) =>
                      setRoleIds((current) =>
                        event.target.checked ? [...current, role.id] : current.filter((id) => id !== role.id)
                      )
                    }
                  />
                  <span>{role.name}</span>
                  <span className="ml-auto font-mono text-[11px] text-muted-foreground">{role.code}</span>
                </label>
              ))}
              {!roles.length ? <p className="text-xs text-muted-foreground">暂无可分配角色</p> : null}
            </div>
          </fieldset>
          <div className="mt-auto flex gap-2 border-t pt-4">
            <Button type="button" variant="outline" className="flex-1" onClick={onClose} disabled={saving}>
              取消
            </Button>
            <Button type="submit" className="flex-1" disabled={saving}>
              {saving ? "保存中…" : "保存"}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  )
}

function ResetPasswordDialog({ user, onClose }: { user: UserRow; onClose: () => void }) {
  const [password, setPassword] = useState("")
  const [confirm, setConfirm] = useState("")
  const [saving, setSaving] = useState(false)

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    if (password !== confirm) {
      toast.error("两次输入的密码不一致")
      return
    }
    setSaving(true)
    try {
      const result = await api(`/users/${user.id}/reset-password`, {
        method: "POST",
        body: JSON.stringify({ password }),
      })
      if (result.code !== 0) {
        toast.error(result.message)
        return
      }
      toast.success("密码已重置，账号下次登录需要改密")
      onClose()
    } catch {
      toast.error("重置失败，请检查服务连接")
    } finally {
      setSaving(false)
    }
  }

  return (
    <Dialog open onOpenChange={(next) => !next && onClose()}>
      <DialogContent className="gap-0 p-0 sm:max-w-sm">
        <DialogHeader className="border-b p-5 pr-10 pb-4">
          <DialogTitle>重置密码</DialogTitle>
          <DialogDescription>
            为 {user.display_name}（{user.username}）设置新密码，至少 8 位。
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="flex min-h-0 flex-1 flex-col gap-4 p-5">
          <div className="space-y-2">
            <Label>新密码</Label>
            <Input
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              type="password"
              minLength={8}
              required
            />
          </div>
          <div className="space-y-2">
            <Label>确认密码</Label>
            <Input
              value={confirm}
              onChange={(event) => setConfirm(event.target.value)}
              type="password"
              minLength={8}
              required
            />
          </div>
          <div className="mt-auto flex gap-2 border-t pt-4">
            <Button type="button" variant="outline" className="flex-1" onClick={onClose} disabled={saving}>
              取消
            </Button>
            <Button type="submit" className="flex-1" disabled={saving}>
              {saving ? "提交中…" : "重置密码"}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  )
}
