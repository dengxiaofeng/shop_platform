"use client"

import { useCallback, useEffect, useRef, useState } from "react"
import { ChevronDown, ChevronRight, Pencil, Plus, RefreshCw, Trash2 } from "lucide-react"
import { toast } from "sonner"

import { useConfirm } from "@/components/layout/confirm-provider"
import { usePermissions } from "@/components/layout/permissions-context"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { api } from "@/lib/api"
import { cn } from "@/lib/utils"

type RoleRow = {
  id: number
  code: string
  name: string
  description: string | null
  is_system: boolean
  user_count: number
  permission_count: number
}
type PermNode = {
  id: number
  code: string
  name: string
  perm_type: string
  type_label: string
  parent_id: number | null
  sort_order: number
  status: string
  visible: boolean
  path: string | null
  icon: string | null
  children: PermNode[]
}

type CheckState = "all" | "none" | "partial"

function collectIds(node: PermNode, into: number[] = []) {
  into.push(node.id)
  node.children.forEach((child) => collectIds(child, into))
  return into
}

function collectIdsOf(nodes: PermNode[]) {
  return nodes.flatMap((node) => collectIds(node))
}

function checkStateOf(node: PermNode, checked: Set<number>): CheckState {
  const ids = collectIds(node, [])
  const hit = ids.filter((id) => checked.has(id)).length
  if (hit === 0) return "none"
  return hit === ids.length ? "all" : "partial"
}

function nodeKind(node: PermNode) {
  if (node.perm_type === "menu") return node.path ? "菜单" : "目录"
  return node.type_label
}

export function RolesPanel() {
  const permissions = usePermissions()
  const confirm = useConfirm()
  const canManage = permissions.includes("role.manage")
  const [roles, setRoles] = useState<RoleRow[]>([])
  const [tree, setTree] = useState<PermNode[]>([])
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [checked, setChecked] = useState<Set<number>>(new Set())
  const [collapsed, setCollapsed] = useState<Set<number>>(new Set())
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [query, setQuery] = useState("")
  const [formOpen, setFormOpen] = useState(false)
  const [editing, setEditing] = useState<RoleRow | null>(null)

  const loadRoles = useCallback(() => {
    const params = new URLSearchParams()
    if (query.trim()) params.set("q", query.trim())
    return api<{ items: RoleRow[] }>(`/roles?${params}`)
      .then((result) => {
        if (result.code !== 0 || !result.data) {
          toast.error(result.message || "无法加载角色")
          return
        }
        setRoles(result.data.items)
        setSelectedId((current) => {
          if (current && result.data?.items.some((role) => role.id === current)) return current
          return result.data?.items[0]?.id ?? null
        })
      })
      .catch(() => toast.error("无法加载角色，请检查服务连接"))
      .finally(() => setLoading(false))
  }, [query])

  const loadTree = useCallback(() => {
    return api<{ items: PermNode[] }>("/permissions/tree")
      .then((result) => {
        if (result.code === 0 && result.data) setTree(result.data.items)
      })
      .catch(() => {})
  }, [])

  useEffect(() => {
    const timer = window.setTimeout(() => void loadRoles(), query ? 300 : 0)
    return () => window.clearTimeout(timer)
  }, [loadRoles, query])

  useEffect(() => {
    void loadTree()
  }, [loadTree])

  useEffect(() => {
    if (selectedId == null) return
    api<{ permission_ids: number[] }>(`/roles/${selectedId}`)
      .then((result) => {
        if (result.code === 0 && result.data) setChecked(new Set(result.data.permission_ids))
      })
      .catch(() => {})
  }, [selectedId])

  const selected = roles.find((role) => role.id === selectedId) ?? null
  const totalPermissions = collectIdsOf(tree).length

  function toggleNode(node: PermNode, next: boolean) {
    const ids = collectIds(node, [])
    setChecked((current) => {
      const copy = new Set(current)
      ids.forEach((id) => {
        if (next) copy.add(id)
        else copy.delete(id)
      })
      return copy
    })
  }

  function toggleCollapsed(id: number) {
    setCollapsed((current) => {
      const copy = new Set(current)
      if (copy.has(id)) copy.delete(id)
      else copy.add(id)
      return copy
    })
  }

  async function savePermissions() {
    if (selectedId == null) return
    setSaving(true)
    try {
      const result = await api(`/roles/${selectedId}/permissions`, {
        method: "PUT",
        body: JSON.stringify({ permission_ids: [...checked] }),
      })
      if (result.code !== 0) {
        toast.error(result.message)
        return
      }
      toast.success("角色权限已保存")
      void loadRoles()
      void loadTree()
    } catch {
      toast.error("保存失败，请检查服务连接")
    } finally {
      setSaving(false)
    }
  }

  async function removeRole() {
    if (!selected) return
    const confirmed = await confirm({
      title: "删除角色",
      description: `确定删除角色「${selected.name}」？该角色的权限配置会一并删除。`,
      confirmText: "删除",
      destructive: true,
    })
    if (!confirmed) return
    try {
      const result = await api<{ id: number }>(`/roles/${selected.id}`, { method: "DELETE" })
      if (result.code !== 0) {
        toast.error(result.message)
        return
      }
      toast.success("角色已删除")
      setSelectedId(null)
      void loadRoles()
    } catch {
      toast.error("删除失败，请检查服务连接")
    }
  }

  return (
    <>
      <section className="grid gap-4 xl:grid-cols-[320px_minmax(0,1fr)]">
        <aside className="flex min-h-[520px] flex-col overflow-hidden rounded-xl border bg-card shadow-xs">
          <div className="space-y-3 border-b p-4">
            <div className="flex items-center justify-between gap-2">
              <div>
                <h2 className="text-sm font-semibold">角色</h2>
                <p className="mt-0.5 text-xs text-muted-foreground">共 {roles.length} 个角色</p>
              </div>
              {canManage ? (
                <Button
                  type="button"
                  size="sm"
                  className="gap-1"
                  onClick={() => {
                    setEditing(null)
                    setFormOpen(true)
                  }}
                >
                  <Plus className="size-3.5" />
                  新建
                </Button>
              ) : null}
            </div>
            <input
              aria-label="搜索角色"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="角色名称或编码"
              className="h-9 w-full rounded-md border bg-background px-3 text-sm"
            />
          </div>
          <div className="flex-1 overflow-y-auto">
            {loading && !roles.length ? (
              <p className="p-8 text-center text-sm text-muted-foreground">正在加载…</p>
            ) : !roles.length ? (
              <p className="p-8 text-center text-sm text-muted-foreground">
                {query ? "没有匹配的角色" : "还没有角色"}
              </p>
            ) : (
              <div className="divide-y">
                {roles.map((role) => (
                  <button
                    key={role.id}
                    type="button"
                    onClick={() => setSelectedId(role.id)}
                    className={cn(
                      "flex w-full items-start justify-between gap-3 px-4 py-3 text-left hover:bg-muted/40",
                      selectedId === role.id && "bg-muted/50"
                    )}
                  >
                    <span className="min-w-0">
                      <span className="flex items-center gap-2 text-sm font-medium">
                        {role.name}
                        {role.is_system ? <Badge variant="secondary">内置</Badge> : null}
                      </span>
                      <span className="mt-0.5 block truncate font-mono text-[11px] text-muted-foreground">
                        {role.code} · {role.user_count} 人
                      </span>
                    </span>
                    <span className="shrink-0 text-xs text-muted-foreground">{role.permission_count} 权限</span>
                  </button>
                ))}
              </div>
            )}
          </div>
        </aside>

        <div className="overflow-hidden rounded-xl border bg-card shadow-xs">
          <div className="flex flex-wrap items-start justify-between gap-3 border-b p-5">
            <div>
              <h1 className="text-lg font-semibold tracking-tight">{selected?.name ?? "角色与权限"}</h1>
              <p className="mt-1 text-sm text-muted-foreground">
                {selected
                  ? selected.description || "勾选菜单与按钮权限，保存后立即生效。"
                  : "从左侧选择角色后配置权限。"}
              </p>
              {selected ? (
                <p className="mt-1 font-mono text-xs text-muted-foreground">
                  {selected.code} · 已选 {checked.size} / 共 {totalPermissions}
                </p>
              ) : null}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {selected && canManage ? (
                <>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    className="gap-1"
                    onClick={() => {
                      setEditing(selected)
                      setFormOpen(true)
                    }}
                  >
                    <Pencil className="size-3.5" />
                    编辑角色
                  </Button>
                  {!selected.is_system ? (
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      className="gap-1 text-destructive hover:text-destructive"
                      onClick={() => void removeRole()}
                    >
                      <Trash2 className="size-3.5" />
                      删除
                    </Button>
                  ) : null}
                </>
              ) : null}
              {canManage ? (
                <Button type="button" size="sm" disabled={!selected || saving} onClick={() => void savePermissions()}>
                  {saving ? "保存中…" : "保存权限"}
                </Button>
              ) : null}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 border-b bg-muted/25 px-4 py-2.5">
            <Button
              type="button"
              variant="ghost"
              size="xs"
              className="gap-1"
              onClick={() => void loadTree()}
            >
              <RefreshCw className="size-3" />
              刷新
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="xs"
              disabled={!selected || !canManage}
              onClick={() => setChecked(new Set(collectIdsOf(tree)))}
            >
              全选
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="xs"
              disabled={!selected || !canManage}
              onClick={() => setChecked(new Set())}
            >
              清空
            </Button>
            <span className="mx-1 h-4 w-px bg-border" aria-hidden />
            <Button type="button" variant="ghost" size="xs" onClick={() => setCollapsed(new Set())}>
              展开全部
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="xs"
              onClick={() => {
                const ids = collectIdsOf(tree).filter((id) => treeHasChildren(tree, id))
                setCollapsed(new Set(ids))
              }}
            >
              收起全部
            </Button>
          </div>

          <div className="max-h-[620px] overflow-y-auto p-3">
            {!selected ? (
              <p className="p-10 text-center text-sm text-muted-foreground">暂无角色</p>
            ) : !tree.length ? (
              <p className="p-10 text-center text-sm text-muted-foreground">暂无权限节点</p>
            ) : (
              <div role="tree" aria-label="权限树" className="rounded-lg border">
                {tree.map((node) => (
                  <PermTreeNode
                    key={node.id}
                    node={node}
                    depth={0}
                    checked={checked}
                    collapsed={collapsed}
                    disabled={!canManage}
                    onToggle={toggleNode}
                    onCollapse={toggleCollapsed}
                  />
                ))}
              </div>
            )}
          </div>
        </div>
      </section>

      {formOpen ? (
        <RoleFormDialog
          key={editing?.id ?? "new"}
          role={editing}
          onClose={() => setFormOpen(false)}
          onSaved={(newId) => {
            if (newId) setSelectedId(newId)
            void loadRoles()
          }}
        />
      ) : null}
    </>
  )
}

function treeHasChildren(nodes: PermNode[], id: number): boolean {
  for (const node of nodes) {
    if (node.id === id) return node.children.length > 0
    if (treeHasChildren(node.children, id)) return true
  }
  return false
}

function TreeCheckbox({
  state,
  disabled,
  onChange,
}: {
  state: CheckState
  disabled: boolean
  onChange: (next: boolean) => void
}) {
  const ref = useRef<HTMLInputElement>(null)
  useEffect(() => {
    if (ref.current) ref.current.indeterminate = state === "partial"
  }, [state])
  return (
    <input
      ref={ref}
      type="checkbox"
      className="mt-1 size-4"
      disabled={disabled}
      checked={state === "all"}
      onChange={(event) => onChange(event.target.checked)}
    />
  )
}

function PermTreeNode({
  node,
  depth,
  checked,
  collapsed,
  disabled,
  onToggle,
  onCollapse,
}: {
  node: PermNode
  depth: number
  checked: Set<number>
  collapsed: Set<number>
  disabled: boolean
  onToggle: (node: PermNode, next: boolean) => void
  onCollapse: (id: number) => void
}) {
  const state = checkStateOf(node, checked)
  const hasChildren = node.children.length > 0
  return (
    <div role="treeitem" aria-selected={state === "all"} aria-expanded={hasChildren ? !collapsed.has(node.id) : undefined}>
      <div
        className={cn(
          "flex items-start gap-2 py-2 pr-3 hover:bg-muted/30",
          node.status !== "active" && "opacity-60"
        )}
        style={{ paddingLeft: 10 + depth * 18 }}
      >
        {hasChildren ? (
          <button
            type="button"
            aria-label={collapsed.has(node.id) ? "展开" : "收起"}
            onClick={() => onCollapse(node.id)}
            className="mt-0.5 rounded p-0.5 text-muted-foreground hover:bg-muted"
          >
            {collapsed.has(node.id) ? <ChevronRight className="size-4" /> : <ChevronDown className="size-4" />}
          </button>
        ) : (
          <span className="mt-0.5 size-5" aria-hidden />
        )}
        <TreeCheckbox state={state} disabled={disabled} onChange={(next) => onToggle(node, next)} />
        <div className="min-w-0 flex-1">
          <p className="flex flex-wrap items-center gap-1.5 text-sm">
            <span>{node.name}</span>
            <Badge variant="outline">{nodeKind(node)}</Badge>
            {node.status !== "active" ? <Badge variant="secondary">已停用</Badge> : null}
            {node.perm_type === "menu" && !node.visible ? <Badge variant="secondary">隐藏</Badge> : null}
          </p>
          <p className="mt-0.5 truncate font-mono text-[11px] text-muted-foreground">
            {node.code}
            {node.path ? ` · ${node.path}` : ""}
          </p>
        </div>
      </div>
      {hasChildren && !collapsed.has(node.id)
        ? node.children.map((child) => (
            <PermTreeNode
              key={child.id}
              node={child}
              depth={depth + 1}
              checked={checked}
              collapsed={collapsed}
              disabled={disabled}
              onToggle={onToggle}
              onCollapse={onCollapse}
            />
          ))
        : null}
    </div>
  )
}

function RoleFormDialog({
  role,
  onClose,
  onSaved,
}: {
  role: RoleRow | null
  onClose: () => void
  onSaved: (newId?: number) => void
}) {
  const [name, setName] = useState(role?.name ?? "")
  const [code, setCode] = useState(role?.code ?? "")
  const [description, setDescription] = useState(role?.description ?? "")
  const [saving, setSaving] = useState(false)

  async function save(event: React.FormEvent) {
    event.preventDefault()
    setSaving(true)
    try {
      const result = role
        ? await api<{ id: number }>(`/roles/${role.id}`, {
            method: "PUT",
            body: JSON.stringify({ name, description }),
          })
        : await api<{ id: number }>("/roles", {
            method: "POST",
            body: JSON.stringify({ name, code, description }),
          })
      if (result.code !== 0) {
        toast.error(result.message)
        return
      }
      toast.success(role ? "角色已更新" : "角色已创建")
      onSaved(role ? role.id : result.data?.id)
      onClose()
    } catch {
      toast.error("保存失败，请检查服务连接")
    } finally {
      setSaving(false)
    }
  }

  return (
    <Dialog open onOpenChange={(next) => !next && onClose()}>
      <DialogContent className="gap-0 p-0">
        <DialogHeader className="border-b p-5 pr-10 pb-4">
          <DialogTitle>{role ? "编辑角色" : "新建角色"}</DialogTitle>
          <DialogDescription>{role ? "角色编码创建后不可修改。" : "编码用于权限判断，使用小写字母、数字和下划线。"}</DialogDescription>
        </DialogHeader>
        <form onSubmit={save} className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto p-5">
          <div className="space-y-2">
            <Label>角色名称</Label>
            <Input value={name} onChange={(event) => setName(event.target.value)} required />
          </div>
          <div className="space-y-2">
            <Label>角色编码</Label>
            <Input
              value={code}
              onChange={(event) => setCode(event.target.value)}
              disabled={Boolean(role)}
              pattern="[a-z][a-z0-9_]{1,63}"
              required
            />
          </div>
          <div className="space-y-2">
            <Label>说明</Label>
            <textarea
              value={description}
              onChange={(event) => setDescription(event.target.value)}
              rows={3}
              className="w-full rounded-md border bg-background px-3 py-2 text-sm"
            />
          </div>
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
