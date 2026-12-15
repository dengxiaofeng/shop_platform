import { Bell, Boxes, ClipboardList, LayoutDashboard, ScrollText, Settings2, Store, type LucideIcon } from "lucide-react"

export type MenuEntry = { title: string; href: string; matches?: string[] }
export type MenuSection = { title: string; icon: LucideIcon; entries: MenuEntry[]; contextPaths?: string[]; permission?: string }

// The sidebar is organized by the operator's workflow. The complete route catalog
// remains in navigation.ts for page metadata, permissions, and global search.
export const menuSections: MenuSection[] = [
  {
    title: "工作台", icon: LayoutDashboard, permission: "group.workspace",
    entries: [
      { title: "数据概览", href: "/dashboard" },
    ],
  },
  {
    title: "商品管理", icon: Boxes, permission: "group.products",
    contextPaths: ["/products/new", "/ai/recognition", "/ai/records", "/import"],
    entries: [
      { title: "商品库", href: "/products", matches: ["/products/selling", "/products/offline"] },
      { title: "采购管理", href: "/products/procurement" },
      { title: "供应商", href: "/products/suppliers" },
      { title: "商品类目", href: "/products/categories" },
      { title: "品牌", href: "/products/brands" },
      { title: "库存", href: "/inventory", matches: ["/inventory/adjust", "/inventory/logs", "/inventory/stocktake", "/inventory/alerts"] },
    ],
  },
  {
    title: "渠道与刊登", icon: Store, permission: "group.publishing",
    entries: [
      { title: "店铺账号", href: "/platforms", matches: ["/platforms/wechat", "/platforms/fen95", "/platforms/ebay", "/platforms/hongbulin", "/platforms/mappings", "/platforms/auth"] },
      { title: "多平台挂售", href: "/publishing", matches: ["/publishing/batch", "/publishing/unpublish", "/publishing/store"] },
      { title: "挂售任务", href: "/publishing/records" },
    ],
  },
  {
    title: "订单管理", icon: ClipboardList, permission: "group.orders",
    entries: [
      { title: "订单", href: "/orders", matches: ["/orders/unpaid", "/orders/pending-shipment", "/orders/shipped", "/orders/completed", "/orders/cancelled", "/orders/aftersales"] },
    ],
  },
  {
    title: "任务与提醒", icon: Bell, permission: "group.tasks",
    entries: [
      { title: "任务中心", href: "/tasks", matches: ["/tasks/recognition", "/tasks/collection", "/tasks/publish", "/tasks/unpublish", "/tasks/sync", "/tasks/failed"] },
      { title: "通知", href: "/system/notifications" },
    ],
  },
  {
    title: "系统管理", icon: Settings2, permission: "group.system",
    entries: [
      { title: "账号管理", href: "/system/users" },
      { title: "角色与权限", href: "/system/roles", matches: ["/system/permissions"] },
      { title: "菜单管理", href: "/system/menus" },
      { title: "系统设置", href: "/system/settings" },
    ],
  },
  {
    title: "日志管理", icon: ScrollText, permission: "group.logs",
    entries: [
      { title: "操作日志", href: "/system/logs" },
      { title: "接口追踪", href: "/system/traces" },
      { title: "Webhook 回调", href: "/system/webhooks" },
    ],
  },
]

export function menuEntryMatches(entry: MenuEntry, pathname: string) {
  return entry.href === pathname || entry.matches?.includes(pathname) === true || (entry.href === "/products" && /^\/products\/\d+$/.test(pathname))
}

export function menuSectionMatches(section: MenuSection, pathname: string) {
  return section.contextPaths?.includes(pathname) === true || section.entries.some((entry) => menuEntryMatches(entry, pathname))
}

export function findMenuSection(pathname: string) {
  return menuSections.find((section) => menuSectionMatches(section, pathname))
}
