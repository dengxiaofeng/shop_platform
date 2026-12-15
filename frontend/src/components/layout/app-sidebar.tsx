"use client"

import Link from "next/link"
import { usePathname, useRouter } from "next/navigation"
import { useState } from "react"
import { ChevronDown, Command } from "lucide-react"

import { findPage } from "@/config/navigation"
import { menuEntryMatches, menuSectionMatches, menuSections } from "@/config/menu"
import { Sidebar, SidebarContent, SidebarFooter, SidebarHeader, SidebarMenu, SidebarMenuButton, SidebarMenuItem, SidebarRail, useSidebar } from "@/components/ui/sidebar"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"

export function AppSidebar({ permissions, hiddenMenus, menuTitles }: { permissions: string[]; hiddenMenus?: string[]; menuTitles?: Record<string, string> }) {
  const pathname = usePathname()
  const router = useRouter()
  const { state } = useSidebar()
  const [openSection, setOpenSection] = useState<string | null>(null)
  const allowed = new Set(permissions)
  // 菜单管理里设为「隐藏」的菜单不出现在导航（仅影响展示，权限与接口不受影响）
  const hidden = new Set(hiddenMenus ?? [])
  // 菜单管理里修改的显示名称优先于前端默认文案
  const titleOf = (permission: string | undefined, fallback: string) =>
    (permission && menuTitles?.[permission]) || fallback
  const sections = menuSections.map((section) => ({
    ...section,
    title: titleOf(section.permission, section.title),
    entries: section.entries.flatMap((entry) => {
      // 菜单管理里隐藏了主菜单时整项不展示（子路由权限不能把被隐藏的菜单「复活」）
      if (hidden.has(findPage(entry.href)?.item.permission ?? "")) {
        return []
      }
      const permittedRoute = [entry.href, ...(entry.matches ?? [])].find((href) => allowed.has(findPage(href)?.item.permission ?? ""))
      return permittedRoute ? [{ ...entry, href: permittedRoute, title: titleOf(findPage(entry.href)?.item.permission, entry.title) }] : []
    }),
  })).filter((section) => section.entries.length > 0)
  const activeSection = sections.find((section) => menuSectionMatches(section, pathname))?.title

  return <Sidebar collapsible="icon" className="admin-sidebar">
    <SidebarHeader className="border-b border-sidebar-border px-3 py-4 transition-[padding] duration-300 ease-out motion-reduce:transition-none group-data-[collapsible=icon]:items-center group-data-[collapsible=icon]:px-0 group-data-[collapsible=icon]:py-3">
      <Tooltip>
        <TooltipTrigger
          render={
            <Link
              href="/dashboard"
              aria-label="商城运营"
              className="flex items-center gap-3 rounded-lg px-1.5 py-1 outline-none transition-[gap,padding] duration-300 ease-out focus-visible:outline-2 focus-visible:outline-ring motion-reduce:transition-none group-data-[collapsible=icon]:size-8 group-data-[collapsible=icon]:justify-center group-data-[collapsible=icon]:gap-0 group-data-[collapsible=icon]:p-0"
            />
          }
        >
          <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-primary text-primary-foreground transition-[width,height,border-radius] duration-300 ease-out motion-reduce:transition-none group-data-[collapsible=icon]:size-8 group-data-[collapsible=icon]:rounded-md">
            <Command className="size-5 transition-[width,height] duration-300 ease-out motion-reduce:transition-none group-data-[collapsible=icon]:size-4" />
          </span>
          <span className="min-w-0 max-w-40 overflow-hidden whitespace-nowrap transition-[max-width,opacity] duration-300 ease-out motion-reduce:transition-none group-data-[collapsible=icon]:max-w-0 group-data-[collapsible=icon]:opacity-0">
            <span className="block truncate text-sm font-semibold">商城运营</span>
            <span className="block text-xs text-sidebar-foreground/55">管理系统</span>
          </span>
        </TooltipTrigger>
        <TooltipContent side="right" align="center" hidden={state !== "collapsed"}>
          商城运营
        </TooltipContent>
      </Tooltip>
    </SidebarHeader>
    <SidebarContent className="px-2 py-5">
      <p className="max-h-8 overflow-hidden px-3 pb-3 text-xs font-medium whitespace-nowrap text-sidebar-foreground/55 transition-[max-height,padding,opacity] duration-300 ease-out motion-reduce:transition-none group-data-[collapsible=icon]:max-h-0 group-data-[collapsible=icon]:pb-0 group-data-[collapsible=icon]:opacity-0">业务导航</p>
      <SidebarMenu className="gap-1">
        {sections.map((section) => {
          const Icon = section.icon
          const expanded = (openSection ?? activeSection) === section.title
          const first = section.entries[0]
          return <SidebarMenuItem key={section.title}>
            <SidebarMenuButton
              type="button"
              isActive={activeSection === section.title}
              tooltip={section.title}
              aria-expanded={expanded}
              aria-label={`${expanded ? "收起" : "展开"}${section.title}`}
              onClick={() => {
                if (state === "collapsed") {
                  setOpenSection(section.title)
                  router.push(first.href)
                  return
                }
                setOpenSection(expanded ? "" : section.title)
              }}
              className="admin-nav-item h-10 w-full gap-3 px-3 text-sm"
            >
              <Icon className="size-[18px] shrink-0" />
              <span className="min-w-0 flex-1 overflow-hidden text-left whitespace-nowrap transition-[flex-grow,width,opacity] duration-300 ease-out motion-reduce:transition-none group-data-[collapsible=icon]:w-0 group-data-[collapsible=icon]:flex-none group-data-[collapsible=icon]:opacity-0">{section.title}</span>
              <ChevronDown className={`size-3.5 shrink-0 text-sidebar-foreground/60 transition-[transform,width,opacity] duration-300 ease-out motion-reduce:transition-none group-data-[collapsible=icon]:w-0 group-data-[collapsible=icon]:opacity-0 ${expanded ? "rotate-180" : ""}`} />
            </SidebarMenuButton>
            <div className={`grid transition-[grid-template-rows,opacity] duration-300 ease-out motion-reduce:transition-none ${expanded && state !== "collapsed" ? "grid-rows-[1fr] opacity-100" : "grid-rows-[0fr] opacity-0"}`}>
              <div className="overflow-hidden" inert={!expanded || state === "collapsed"}>
                <div className="ml-5 border-l border-sidebar-border py-1 pl-2">
                  {section.entries.map((entry) => <Link key={entry.href} href={entry.href} aria-current={menuEntryMatches(entry, pathname) ? "page" : undefined} onClick={() => setOpenSection(section.title)} className={`block rounded-md px-3 py-2 text-[13px] transition-colors focus-visible:outline-2 focus-visible:outline-ring ${menuEntryMatches(entry, pathname) ? "bg-sidebar-accent font-medium text-sidebar-accent-foreground" : "text-sidebar-foreground/70 hover:bg-sidebar-accent hover:text-sidebar-accent-foreground"}`}>{entry.title}</Link>)}
                </div>
              </div>
            </div>
          </SidebarMenuItem>
        })}
      </SidebarMenu>
    </SidebarContent>
    <SidebarFooter className="max-h-16 overflow-hidden border-t border-sidebar-border px-4 py-3 text-xs whitespace-nowrap text-sidebar-foreground/55 transition-[max-height,padding,opacity] duration-300 ease-out motion-reduce:transition-none group-data-[collapsible=icon]:max-h-0 group-data-[collapsible=icon]:border-transparent group-data-[collapsible=icon]:py-0 group-data-[collapsible=icon]:opacity-0">多平台运营管理</SidebarFooter>
    <SidebarRail />
  </Sidebar>
}
