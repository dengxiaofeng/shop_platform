"use client"

import Link from "next/link"

import { productListPages } from "@/config/navigation"
import { usePermissions } from "@/components/layout/permissions-context"
import { cn } from "@/lib/utils"

const linkClass = (active: boolean) =>
  cn(
    "border-b-2 py-3 transition-colors",
    active ? "border-foreground font-medium text-foreground" : "border-transparent text-muted-foreground hover:text-foreground",
  )

const productListTabs: { href: string; label: string; permission?: string }[] = [
  { href: "/products", label: "全部商品" },
  { href: "/products/archived", label: "归档商品", permission: "menu.products.archived" },
  { href: "/products/selling", label: "已上架" },
  { href: "/products/offline", label: "已下架" },
  { href: "/products/draft", label: "草稿" },
  { href: "/products/pending-review", label: "待审核" },
]

export function CatalogSubNav({ pathname }: { pathname: string }) {
  const permissions = usePermissions()
  if (!(pathname in productListPages)) return null

  return (
      <nav aria-label="商品列表范围" className="flex flex-wrap gap-x-4 gap-y-1 border-b px-5 text-sm">
        {productListTabs.map((tab) => {
          if (tab.permission && !permissions.includes(tab.permission)) return null
          return (
            <Link key={tab.href} href={tab.href} aria-current={pathname === tab.href ? "page" : undefined} className={linkClass(pathname === tab.href)}>
              {tab.label}
            </Link>
          )
        })}
      </nav>
  )
}