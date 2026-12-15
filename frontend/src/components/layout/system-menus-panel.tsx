"use client"

import { Fragment, useCallback, useEffect, useMemo, useState } from "react"
import { ChevronDown, ChevronRight, Pencil, Plus, RefreshCw, Trash2 } from "lucide-react"
import { toast } from "sonner"

import { useConfirm } from "@/components/layout/confirm-provider"
import { usePermissions } from "@/components/layout/permissions-context"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { FilterSelect, toolbarFieldClass } from "@/components/ui/filter-select"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { api } from "@/lib/api"
import { cn } from "@/lib/utils"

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

type MenuKind = "directory" | "menu" | "button" | "api" | "data"

const kindLabels: Record<MenuKind, string> = {
  directory: "目录",
  menu: "菜单",
  button: "按钮",
  api: "接口",
  data: "数据",
}

const kindBadge: Record<MenuKind, "default" | "secondary" | "destructive" | "outline"> = {
  directory: "outline",
  menu: "default",
  button: "secondary",
  api: "outline",
  data: "outline",
}

function kindOf(node: PermNode): MenuKind {
  if (node.perm_type === "menu") return node.path ? "menu" : "directory"
  if (node.perm_type === "button") return "button"
  if (node.perm_type === "api") return "api"
  return "data"
}

function filterTree(nodes: PermNode[], pattern: string, status: string): PermNode[] {
  const result: PermNode[] = []
  for (const node of nodes) {
    const children = filterTree(node.children, pattern, status)
    const text = `${node.name} ${node.code} ${node.path ?? ""}`.toLowerCase()
    const matched =
      (status === "all" || node.status === status) && (!pattern || text.includes(pattern.toLowerCase()))
    if (matched || children.length) result.push({ ...node, children })
  }
  return result
}

function flattenParents(nodes: PermNode[], exclude: Set<number>, depth = 0): { id: number; label: string }[] {
  const options: { id: number; label: string }[] = []
  for (const node of nodes) {
    if (exclude.has(node.id) || node.perm_type !== "menu") continue
    options.push({ id: node.id, label: `${"　".repeat(depth)}${node.name}` })
    options.push(...flattenParents(node.children, exclude, depth + 1))
  }
  return options
}

function subtreeIds(node: PermNode): number[] {
  return [node.id, ...node.children.flatMap((child) => subtreeIds(child))]
}

export function MenusPanel() {
  const permissions = usePermissions()
  const confirm = useConfirm()
  const canManage = permissions.includes("menu.manage")
  const [tree, setTree] = useState<PermNode[]>([])
  const [loading, setLoading] = useState(true)
  const [query, setQuery] = useState("")
  const [status, setStatus] = useState("all")
  const [collapsed, setCollapsed] = useState<Set<number>>(new Set())
  const [formOpen, setFormOpen] = useState(false)
  const [editing, setEditing] = useState<PermNode | null>(null)
  const [parentPreset, setParentPreset] = useState<number | null>(null)
  const [busyId, setBusyId] = useState<number | null>(null)

  const load = useCallback(() => {
    setLoading(true)
    return api<{ items: PermNode[] }>("/permissions/tree")
      .then((result) => {
        if (result.code !== 0 || !result.data) {
          toast.error(result.message || "无法加载菜单")
          return
        }
        setTree(result.data.items)
      })
      .catch(() => toast.error("无法加载菜单，请检查服务连接"))
      .finally(() => setLoading(false))
  }, [])

  useEffect(() => {
    const timer = window.setTimeout(() => void load(), 0)
    return () => window.clearTimeout(timer)
  }, [load])

  const filtered = useMemo(() => filterTree(tree, query.trim(), status), [query, status, tree])
  const filtering = Boolean(query.trim()) || status !== "all"
  const collapsedView = filtering ? new Set<number>() : collapsed

  function toggleCollapsed(id: number) {
    setCollapsed((current) => {
      const copy = new Set(current)
      if (copy.has(id)) copy.delete(id)
      else copy.add(id)
      return copy
    })
  }

  function openCreate(parentId: number | null) {
    setEditing(null)
    setParentPreset(parentId)
    setFormOpen(true)
  }

  async function remove(node: PermNode) {
    const confirmed = await confirm({
      title: "删除菜单",
      description: `确定删除「${node.name}」？角色上已授予的该权限会一并移除。`,
      confirmText: "删除",
      destructive: true,
    })
    if (!confirmed) return
    setBusyId(node.id)
    try {
      const result = await api<{ id: number }>(`/permissions/${node.id}`, { method: "DELETE" })
      if (result.code !== 0) {
        toast.error(result.message)
        return
      }
      toast.success("菜单已删除")
      // 通知后台骨架重新拉取会话，同步左侧导航的名称/隐藏状态
      window.dispatchEvent(new Event("access:changed"))
      void load()
    } catch {
      toast.error("删除失败，请检查服务连接")
    } finally {
      setBusyId(null)
    }
  }

  const total = useMemo(() => countNodes(tree), [tree])

  return (
    <>
      <section className="overflow-hidden rounded-xl border bg-card shadow-xs">
        <div className="flex flex-wrap items-center gap-2 border-b p-4">
          <input
            aria-label="搜索菜单"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="菜单名称、权限标识或路由"
            className={cn(toolbarFieldClass, "min-w-48 flex-1 px-3 sm:max-w-xs")}
          />
          <FilterSelect
            label="菜单状态"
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
          <Button type="button" variant="ghost" size="sm" onClick={() => setCollapsed(new Set())}>
            展开全部
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => setCollapsed(new Set(collectBranchIds(tree)))}
          >
            收起全部
          </Button>
          <span className="text-xs text-muted-foreground">共 {total} 个节点</span>
          {canManage ? (
            <Button type="button" className="ml-auto gap-1.5" onClick={() => openCreate(null)}>
              <Plus className="size-4" />
              新增菜单
            </Button>
          ) : null}
        </div>

        {loading && !tree.length ? (
          <p className="p-12 text-center text-sm text-muted-foreground">正在加载…</p>
        ) : !filtered.length ? (
          <div className="px-6 py-16 text-center">
            <p className="text-sm font-medium">{filtering ? "没有符合条件的菜单" : "还没有菜单"}</p>
            <p className="mx-auto mt-2 max-w-sm text-sm leading-6 text-muted-foreground">
              {filtering ? "换一个关键词或状态后再查。" : "新增目录、菜单和按钮节点，供角色授权使用。"}
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[1060px] text-left text-sm">
              <thead className="border-b bg-muted/35 text-xs text-muted-foreground">
                <tr>
                  {["菜单名称", "类型", "权限标识", "路由地址", "排序", "可见", "状态", "操作"].map((name) => (
                    <th key={name} className="px-4 py-3 font-medium">
                      {name}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y">
                <MenuRows
                  nodes={filtered}
                  depth={0}
                  collapsed={collapsedView}
                  canManage={canManage}
                  busyId={busyId}
                  onCollapse={toggleCollapsed}
                  onEdit={(node) => {
                    setEditing(node)
                    setParentPreset(node.parent_id)
                    setFormOpen(true)
                  }}
                  onCreateChild={(node) => openCreate(node.id)}
                  onRemove={remove}
                />
              </tbody>
            </table>
          </div>
        )}
      </section>

      {formOpen ? (
        <MenuFormDialog
          key={editing?.id ?? `new-${parentPreset ?? "root"}`}
          node={editing}
          presetParentId={parentPreset}
          tree={tree}
          onClose={() => setFormOpen(false)}
          onSaved={load}
        />
      ) : null}
    </>
  )
}

function countNodes(nodes: PermNode[]): number {
  return nodes.reduce((total, node) => total + 1 + countNodes(node.children), 0)
}

function collectBranchIds(nodes: PermNode[]): number[] {
  const ids: number[] = []
  for (const node of nodes) {
    if (node.children.length) {
      ids.push(node.id)
      ids.push(...collectBranchIds(node.children))
    }
  }
  return ids
}

function MenuRows({
  nodes,
  depth,
  collapsed,
  canManage,
  busyId,
  onCollapse,
  onEdit,
  onCreateChild,
  onRemove,
}: {
  nodes: PermNode[]
  depth: number
  collapsed: Set<number>
  canManage: boolean
  busyId: number | null
  onCollapse: (id: number) => void
  onEdit: (node: PermNode) => void
  onCreateChild: (node: PermNode) => void
  onRemove: (node: PermNode) => void
}) {
  return (
    <>
      {nodes.map((node) => {
        const kind = kindOf(node)
        const hasChildren = node.children.length > 0
        const isCollapsed = collapsed.has(node.id)
        return (
          <Fragment key={node.id}>
            <tr className={cn("align-top", node.status !== "active" && "opacity-65")}>
              <td className="px-4 py-3">
                <div className="flex items-start gap-1.5" style={{ paddingLeft: depth * 18 }}>
                  {hasChildren ? (
                    <button
                      type="button"
                      aria-label={isCollapsed ? "展开" : "收起"}
                      onClick={() => onCollapse(node.id)}
                      className="mt-0.5 rounded p-0.5 text-muted-foreground hover:bg-muted"
                    >
                      {isCollapsed ? <ChevronRight className="size-4" /> : <ChevronDown className="size-4" />}
                    </button>
                  ) : (
                    <span className="mt-0.5 size-5" aria-hidden />
                  )}
                  <div className="min-w-0">
                    <p className="font-medium">{node.name}</p>
                    {node.icon ? <p className="mt-0.5 text-[11px] text-muted-foreground">图标 {node.icon}</p> : null}
                  </div>
                </div>
              </td>
              <td className="px-4 py-3">
                <Badge variant={kindBadge[kind]}>{kindLabels[kind]}</Badge>
              </td>
              <td className="px-4 py-3 font-mono text-xs text-muted-foreground">{node.code}</td>
              <td className="px-4 py-3 font-mono text-xs text-muted-foreground">{node.path || "—"}</td>
              <td className="px-4 py-3 tabular-nums text-xs text-muted-foreground">{node.sort_order}</td>
              <td className="px-4 py-3 text-xs text-muted-foreground">
                {node.perm_type === "menu" ? (node.visible ? "显示" : "隐藏") : "—"}
              </td>
              <td className="px-4 py-3">
                <span
                  className={cn(
                    "inline-flex items-center gap-1.5 text-xs",
                    node.status === "active" ? "text-emerald-700 dark:text-emerald-400" : "text-muted-foreground"
                  )}
                >
                  <span
                    className={cn(
                      "size-1.5 rounded-full",
                      node.status === "active" ? "bg-emerald-600" : "bg-muted-foreground"
                    )}
                    aria-hidden
                  />
                  {node.status === "active" ? "启用" : "停用"}
                </span>
              </td>
              <td className="px-4 py-3">
                {canManage ? (
                  <div className="flex items-center gap-1">
                    {node.perm_type === "menu" ? (
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon-sm"
                        title="新增下级"
                        onClick={() => onCreateChild(node)}
                      >
                        <Plus className="size-3.5" />
                      </Button>
                    ) : null}
                    <Button type="button" variant="ghost" size="icon-sm" title="编辑" onClick={() => onEdit(node)}>
                      <Pencil className="size-3.5" />
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon-sm"
                      title="删除"
                      className="text-destructive hover:text-destructive"
                      disabled={busyId === node.id}
                      onClick={() => onRemove(node)}
                    >
                      <Trash2 className="size-3.5" />
                    </Button>
                  </div>
                ) : (
                  <span className="text-xs text-muted-foreground">—</span>
                )}
              </td>
            </tr>
            {hasChildren && !isCollapsed ? (
              <MenuRows
                nodes={node.children}
                depth={depth + 1}
                collapsed={collapsed}
                canManage={canManage}
                busyId={busyId}
                onCollapse={onCollapse}
                onEdit={onEdit}
                onCreateChild={onCreateChild}
                onRemove={onRemove}
              />
            ) : null}
          </Fragment>
        )
      })}
    </>
  )
}

function MenuFormDialog({
  node,
  presetParentId,
  tree,
  onClose,
  onSaved,
}: {
  node: PermNode | null
  presetParentId: number | null
  tree: PermNode[]
  onClose: () => void
  onSaved: () => void
}) {
  const initialKind = node ? kindOf(node) : presetParentId ? "menu" : "directory"
  const [kind, setKind] = useState<MenuKind>(initialKind)
  const [parentId, setParentId] = useState<string>(node?.parent_id ? String(node.parent_id) : presetParentId ? String(presetParentId) : "")
  const [name, setName] = useState(node?.name ?? "")
  const [code, setCode] = useState(node?.code ?? "")
  const [path, setPath] = useState(node?.path ?? "")
  const [icon, setIcon] = useState(node?.icon ?? "")
  const [sortOrder, setSortOrder] = useState(String(node?.sort_order ?? 0))
  const [status, setStatus] = useState(node?.status ?? "active")
  const [visible, setVisible] = useState(node ? node.visible : true)
  const [saving, setSaving] = useState(false)

  const parentOptions = useMemo(() => {
    const exclude = new Set<number>()
    if (node) {
      const findNode = (nodes: PermNode[]): PermNode | null => {
        for (const item of nodes) {
          if (item.id === node.id) return item
          const found = findNode(item.children)
          if (found) return found
        }
        return null
      }
      const current = findNode(tree)
      if (current) subtreeIds(current).forEach((id) => exclude.add(id))
    }
    return flattenParents(tree, exclude)
  }, [node, tree])

  const needPath = kind === "menu"
  const showVisibility = kind === "menu" || kind === "directory"

  async function save(event: React.FormEvent) {
    event.preventDefault()
    if (needPath && !path.trim()) {
      toast.error("菜单需要填写路由地址")
      return
    }
    setSaving(true)
    try {
      const payload = {
        name,
        code,
        perm_type: kind === "directory" || kind === "menu" ? "menu" : kind,
        parent_id: parentId ? Number(parentId) : null,
        path: needPath ? path : null,
        icon,
        sort_order: Number(sortOrder) || 0,
        status,
        visible: showVisibility ? visible : false,
      }
      const result = node
        ? await api<{ id: number }>(`/permissions/${node.id}`, { method: "PUT", body: JSON.stringify(payload) })
        : await api<{ id: number }>("/permissions", { method: "POST", body: JSON.stringify(payload) })
      if (result.code !== 0) {
        toast.error(result.message)
        return
      }
      toast.success(node ? "菜单已更新" : "菜单已创建")
      // 通知后台骨架重新拉取会话，同步左侧导航的名称/隐藏状态
      window.dispatchEvent(new Event("access:changed"))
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
      <DialogContent className="gap-0 p-0">
        <DialogHeader className="border-b p-5 pr-10 pb-4">
          <DialogTitle>{node ? "编辑菜单" : "新增菜单"}</DialogTitle>
          <DialogDescription>
            目录用于分组，菜单对应页面路由，按钮/数据节点用于按钮与数据权限校验。
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={save} className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto p-5">
          <div className="grid gap-2">
            <Label>节点类型</Label>
            <div className="flex flex-wrap gap-2">
              {(Object.keys(kindLabels) as MenuKind[]).map((item) => (
                <button
                  key={item}
                  type="button"
                  onClick={() => setKind(item)}
                  className={cn(
                    "rounded-md border px-3 py-1.5 text-sm",
                    kind === item ? "border-primary bg-primary/10 font-medium" : "bg-background hover:bg-muted/50"
                  )}
                >
                  {kindLabels[item]}
                </button>
              ))}
            </div>
          </div>
          <div className="grid gap-2">
            <Label>上级菜单</Label>
            <FilterSelect
              label="上级菜单"
              value={parentId}
              highlight={false}
              onValueChange={setParentId}
              className="w-full"
              options={[
                { value: "", label: "顶级" },
                ...parentOptions.map((option) => ({ value: String(option.id), label: option.label })),
              ]}
            />
          </div>
          <div className="grid gap-2 sm:grid-cols-2">
            <div className="grid gap-2">
              <Label>名称</Label>
              <Input value={name} onChange={(event) => setName(event.target.value)} required />
            </div>
            <div className="grid gap-2">
              <Label>权限标识</Label>
              <Input
                value={code}
                onChange={(event) => setCode(event.target.value)}
                placeholder="如 menu.products 或 product.create"
                required
              />
            </div>
          </div>
          <p className="-mt-2 text-xs text-muted-foreground">
            权限标识会被服务端与前端路由用于权限判断，修改后需同步调整对应代码。
          </p>
          {needPath ? (
            <div className="grid gap-2 sm:grid-cols-2">
              <div className="grid gap-2">
                <Label>路由地址</Label>
                <Input value={path} onChange={(event) => setPath(event.target.value)} placeholder="/products" />
              </div>
              <div className="grid gap-2">
                <Label>图标</Label>
                <Input value={icon} onChange={(event) => setIcon(event.target.value)} placeholder="可选，如 Package" />
              </div>
            </div>
          ) : null}
          <div className="grid gap-2 sm:grid-cols-2">
            <div className="grid gap-2">
              <Label>排序</Label>
              <Input
                type="number"
                value={sortOrder}
                onChange={(event) => setSortOrder(event.target.value)}
                min={-9999}
                max={9999}
              />
            </div>
            <div className="grid gap-2">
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
          </div>
          {showVisibility ? (
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={visible}
                onChange={(event) => setVisible(event.target.checked)}
              />
              在导航中显示
            </label>
          ) : null}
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
