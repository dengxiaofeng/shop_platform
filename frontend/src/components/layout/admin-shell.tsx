"use client"

import Link from "next/link"
import { usePathname, useRouter } from "next/navigation"
import { FormEvent, useCallback, useEffect, useState } from "react"
import { KeyRound, LogOut, Moon, Sun, X } from "lucide-react"
import { useTheme } from "next-themes"
import { toast } from "sonner"

import { findPage } from "@/config/navigation"
import { findMenuSection } from "@/config/menu"
import { api } from "@/lib/api"
import { clearSession, readSession, writeSession, type AuthUser, type Session } from "@/lib/session"
import { AppSidebar } from "@/components/layout/app-sidebar"
import { GlobalSearch } from "@/components/layout/global-search"
import { NotificationBell } from "@/components/layout/notification-bell"
import { PermissionsContext } from "@/components/layout/permissions-context"
import { Avatar, AvatarFallback } from "@/components/ui/avatar"
import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator,
} from "@/components/ui/breadcrumb"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Separator } from "@/components/ui/separator"
import { SidebarInset, SidebarProvider, SidebarTrigger } from "@/components/ui/sidebar"

export function AdminShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname()
  const router = useRouter()
  const { resolvedTheme, setTheme } = useTheme()
  const [session, setSession] = useState<Session | null>(null)
  const [loading, setLoading] = useState(true)
  const [oldPassword, setOldPassword] = useState("")
  const [newPassword, setNewPassword] = useState("")
  const [savingPassword, setSavingPassword] = useState(false)
  const [passwordDialogOpen, setPasswordDialogOpen] = useState(false)

  useEffect(() => {
    if (!loading && !session) {
      router.replace("/login")
    }
  }, [loading, session, router])

  // 拉取最新会话（权限、隐藏菜单、菜单名称覆盖）；菜单管理保存后由 access:changed 事件触发刷新
  const refreshProfile = useCallback(() => {
    const stored = readSession()
    if (!stored) {
      queueMicrotask(() => setLoading(false))
      router.replace("/login")
      return Promise.resolve()
    }
    return api<AuthUser>("/auth/profile")
      .then((body) => {
        if (body.code !== 0 || !body.data) {
          clearSession()
          setSession(null)
          router.replace("/login")
          return
        }
        const next = { ...stored, user: body.data }
        writeSession(next)
        setSession(next)
      })
      .catch(() => setSession(stored))
      .finally(() => setLoading(false))
  }, [router])

  useEffect(() => {
    void refreshProfile()
  }, [refreshProfile])

  useEffect(() => {
    const handler = () => void refreshProfile()
    window.addEventListener("access:changed", handler)
    return () => window.removeEventListener("access:changed", handler)
  }, [refreshProfile])

  async function logout() {
    const current = readSession()
    try {
      await api("/auth/logout", {
        method: "POST",
        body: JSON.stringify({ refresh_token: current?.refresh_token ?? "" }),
      })
    } catch {
      // 本地会话仍然清除，避免停在已退出的页面。
    }
    clearSession()
    router.replace("/login")
  }

  async function changePassword(event: FormEvent) {
    event.preventDefault()
    setSavingPassword(true)
    try {
      const body = await api<{ must_change_password: boolean }>("/auth/change-password", {
        method: "POST",
        body: JSON.stringify({ old_password: oldPassword, new_password: newPassword }),
      })
      if (body.code !== 0) {
        toast.error(body.message)
        return
      }
      if (session) {
        const next = {
          ...session,
          user: { ...session.user, must_change_password: false },
        }
        writeSession(next)
        setSession(next)
      }
      setOldPassword("")
      setNewPassword("")
      setPasswordDialogOpen(false)
      toast.success("密码已更新")
    } catch {
      toast.error("无法连接服务器")
    } finally {
      setSavingPassword(false)
    }
  }

  if (loading) {
    return (
      <div className="flex min-h-svh items-center justify-center text-sm text-muted-foreground">
        正在验证登录
      </div>
    )
  }

  if (!session) {
    return null
  }

  const current = findPage(pathname)
  const menuSection = findMenuSection(pathname)
  const isProductDetail = /^\/products\/\d+$/.test(pathname)
  const allowed = isProductDetail ? session.user.permissions.includes("menu.products") : !current || session.user.permissions.includes(current.item.permission)
  const initial = session.user.display_name.slice(0, 1) || "用"

  return (
    <PermissionsContext.Provider value={session.user.permissions}>
    <SidebarProvider style={{ "--sidebar-width": "16.5rem" } as React.CSSProperties}>
      <AppSidebar permissions={session.user.permissions} hiddenMenus={session.user.hidden_menus} menuTitles={session.user.menu_titles} />
      <SidebarInset className="min-w-0">
        <header className="flex h-16 shrink-0 items-center gap-2 border-b bg-background px-4 md:px-6">
          <SidebarTrigger />
          <Separator orientation="vertical" className="h-4" />
          <Breadcrumb>
            <BreadcrumbList>
              <BreadcrumbItem>
                <BreadcrumbLink render={<Link href="/dashboard" />}>工作台</BreadcrumbLink>
              </BreadcrumbItem>
              {current || isProductDetail ? (
                <>
                  <BreadcrumbSeparator />
                  <BreadcrumbItem>
                    <BreadcrumbPage>{isProductDetail ? "商品管理 / 商品详情" : `${menuSection?.title ?? current?.group} / ${["/products/new", "/ai/recognition", "/import"].includes(pathname) ? "新增商品" : current?.item.title}`}</BreadcrumbPage>
                  </BreadcrumbItem>
                </>
              ) : null}
            </BreadcrumbList>
          </Breadcrumb>
          <div className="ml-auto flex items-center gap-2">
            <GlobalSearch permissions={session.user.permissions} />
            <Button variant="ghost" size="icon" aria-label="切换深浅主题" onClick={() => setTheme(resolvedTheme === "dark" ? "light" : "dark")}>{resolvedTheme === "dark" ? <Sun /> : <Moon />}</Button>
            {session.user.permissions.includes("menu.system.notifications") && <NotificationBell />}
            <DropdownMenu>
              <DropdownMenuTrigger
                render={
                  <Button variant="ghost" className="h-8 gap-2 px-2" />
                }
              >
                <Avatar size="sm">
                  <AvatarFallback>{initial}</AvatarFallback>
                </Avatar>
                <span className="hidden text-sm md:inline">{session.user.display_name}</span>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-52">
                <DropdownMenuLabel>
                  <div className="grid">
                    <span>{session.user.display_name}</span>
                    <span className="text-xs font-normal text-muted-foreground">
                      {session.user.roles.map((role) => role.name).join("、") || session.user.username}
                    </span>
                  </div>
                </DropdownMenuLabel>
                <DropdownMenuSeparator />
                <DropdownMenuItem onClick={() => setPasswordDialogOpen(true)}>
                  <KeyRound />
                  修改密码
                </DropdownMenuItem>
                <DropdownMenuItem onClick={logout}>
                  <LogOut />
                  退出登录
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        </header>
        <main className="flex min-w-0 w-full flex-1 flex-col gap-5 px-4 py-5 md:px-5 md:py-6">
          {allowed ? (
            children
          ) : (
            <div className="rounded-xl border bg-card p-6">
              <h1 className="text-lg font-medium">没有访问权限</h1>
              <p className="mt-2 text-sm text-muted-foreground">
                当前账号不能打开这个页面。需要对应菜单权限后再进入。
              </p>
            </div>
          )}
        </main>
        {passwordDialogOpen && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" onMouseDown={(event) => { if (event.target === event.currentTarget) setPasswordDialogOpen(false) }}>
            <div role="dialog" aria-modal="true" aria-labelledby="password-dialog-title" className="w-full max-w-md rounded-xl border bg-card p-6 shadow-xl">
              <div className="flex items-start justify-between gap-4">
                <div><h2 id="password-dialog-title" className="text-lg font-semibold">修改密码</h2><p className="mt-1 text-sm text-muted-foreground">输入原密码和新密码以更新账号密码。</p></div>
                <button type="button" aria-label="关闭" onClick={() => setPasswordDialogOpen(false)} className="rounded-md p-1 hover:bg-accent"><X className="size-4" /></button>
              </div>
              <form onSubmit={changePassword} className="mt-6 grid gap-4">
                <div className="grid gap-2"><Label htmlFor="old-password">原密码</Label><Input id="old-password" type="password" autoComplete="current-password" value={oldPassword} onChange={(event) => setOldPassword(event.target.value)} required /></div>
                <div className="grid gap-2"><Label htmlFor="new-password">新密码</Label><Input id="new-password" type="password" autoComplete="new-password" minLength={8} value={newPassword} onChange={(event) => setNewPassword(event.target.value)} required /></div>
                <div className="mt-2 flex justify-end gap-2"><Button type="button" variant="outline" onClick={() => setPasswordDialogOpen(false)}>取消</Button><Button type="submit" disabled={savingPassword}>{savingPassword ? "保存中" : "更新密码"}</Button></div>
              </form>
            </div>
          </div>
        )}
      </SidebarInset>
    </SidebarProvider>
    </PermissionsContext.Provider>
  )
}
