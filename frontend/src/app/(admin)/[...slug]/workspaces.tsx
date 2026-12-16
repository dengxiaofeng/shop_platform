import type { ReactElement } from "react"

import { CatalogTaxonomyWorkspace } from "@/components/layout/catalog-taxonomy-workspace"
import { CollectionWorkspace } from "@/components/layout/collection-workspace"
import { EbayCategoryWorkspace } from "@/components/layout/ebay-category-workspace"
import { InventoryWorkspace } from "@/components/layout/inventory-workspace"
import { NotificationsWorkspace } from "@/components/layout/notifications-workspace"
import { OrdersWorkspace } from "@/components/layout/orders-workspace"
import { PlatformWorkspace } from "@/components/layout/platform-workspace"
import { ProductCreateWorkspace } from "@/components/layout/product-create-workspace"
import { ProductDetailWorkspace } from "@/components/layout/product-detail-workspace"
import { ProductWorkspace } from "@/components/layout/product-workspace"
import { ProcurementWorkspace } from "@/components/layout/procurement-workspace"
import { PublishingWorkspace } from "@/components/layout/publishing-workspace"
import { SupplierWorkspace } from "@/components/layout/supplier-workspace"
import { SystemWorkspace } from "@/components/layout/system-workspace"
import { TasksWorkspace } from "@/components/layout/tasks-workspace"
import { findPage, type NavItem } from "@/config/navigation"

type PathWorkspace = (pathname: string) => ReactElement

type WorkspaceRegistration = {
  paths: string[]
  render: PathWorkspace
}

const PRODUCT_DETAIL_PATH = /^\/products\/(\d+)$/

/** 旧地址跳转到新地址，避免菜单/书签落到 404 */
const redirects: Record<string, string> = {
  "/system/permissions": "/system/roles",
  "/orders/conflicts": "/orders",
  "/products/archived": "/products",
  "/products/draft": "/products",
  "/products/pending-review": "/products",
}

/** 标题与导航目录不一致的页面（其余直接取 findPage） */
const titleOverrides: Record<string, string> = {
  "/import": "新增商品",
  "/system/permissions": "角色与权限",
}

/** 精确 pathname 到工作台组件的注册表 */
const registrations: WorkspaceRegistration[] = [
  {
    paths: ["/products/new", "/ai/recognition", "/import"],
    render: (pathname) => <ProductCreateWorkspace key={pathname} pathname={pathname} />,
  },
  {
    paths: ["/publishing", "/publishing/batch", "/publishing/records"],
    render: (pathname) => <PublishingWorkspace key={pathname} pathname={pathname} />,
  },
  {
    paths: ["/tasks", "/tasks/logs", "/tasks/failed"],
    render: (pathname) => <TasksWorkspace key={pathname} pathname={pathname} />,
  },
  {
    paths: ["/collection", "/collection/records"],
    render: (pathname) => <CollectionWorkspace key={pathname} pathname={pathname} />,
  },
  {
    paths: ["/products/procurement"],
    render: () => <ProcurementWorkspace />,
  },
  {
    paths: ["/products/suppliers"],
    render: () => <SupplierWorkspace />,
  },
  {
    paths: ["/products/brands"],
    render: () => <CatalogTaxonomyWorkspace pathname="/products/brands" />,
  },
  {
    paths: ["/products/categories"],
    render: () => <CatalogTaxonomyWorkspace pathname="/products/categories" />,
  },
  {
    paths: ["/system/users", "/system/roles", "/system/menus", "/system/logs", "/system/settings", "/system/traces", "/system/webhooks"],
    render: (pathname) => <SystemWorkspace pathname={pathname} />,
  },
  {
    paths: ["/system/notifications"],
    render: () => <NotificationsWorkspace />,
  },
  {
    paths: ["/platforms"],
    render: () => <PlatformWorkspace />,
  },
  {
    paths: ["/platforms/ebay/categories"],
    render: () => <EbayCategoryWorkspace />,
  },
  {
    paths: ["/inventory", "/inventory/logs", "/inventory/adjust", "/inventory/stocktake", "/inventory/alerts"],
    render: (pathname) => <InventoryWorkspace key={pathname} pathname={pathname} />,
  },
]

const exactWorkspaces = new Map<string, PathWorkspace>(
  registrations.flatMap(({ paths, render }) => paths.map((path) => [path, render] as const)),
)

/** 整组落到同一工作台的导航分组 */
const groupWorkspaces: Record<string, PathWorkspace> = {
  商品管理: (pathname) => <ProductWorkspace pathname={pathname} />,
  订单管理: (pathname) => <OrdersWorkspace pathname={pathname} />,
}

export function isProductDetail(pathname: string) {
  return PRODUCT_DETAIL_PATH.test(pathname)
}

function resolveWorkspace(pathname: string): ReactElement | null {
  const productDetail = PRODUCT_DETAIL_PATH.exec(pathname)
  if (productDetail) {
    return <ProductDetailWorkspace productId={Number(productDetail[1])} />
  }
  const exact = exactWorkspaces.get(pathname)
  if (exact) return exact(pathname)
  const page = findPage(pathname)
  const grouped = page ? groupWorkspaces[page.group] : undefined
  return grouped ? grouped(pathname) : null
}

export type SectionResolution =
  | { type: "redirect"; to: string }
  | { type: "workspace"; node: ReactElement }
  | { type: "page"; page: { group: string; item: NavItem } | null }

export function resolveSection(slug: string[]): SectionResolution {
  const pathname = `/${slug.join("/")}`
  const redirectTo = redirects[pathname]
  if (redirectTo) return { type: "redirect", to: redirectTo }
  const node = resolveWorkspace(pathname)
  if (node) return { type: "workspace", node }
  return { type: "page", page: findPage(pathname) }
}

export function sectionTitle(slug: string[]): string {
  const pathname = `/${slug.join("/")}`
  if (isProductDetail(pathname)) return "商品详情"
  return titleOverrides[pathname] ?? findPage(pathname)?.item.title ?? "未找到页面"
}
