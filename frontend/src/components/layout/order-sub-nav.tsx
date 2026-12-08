"use client"

import Link from "next/link"

import { cn } from "@/lib/utils"

const tabs = [
  { href: "/orders", label: "全部订单" },
  { href: "/orders/unpaid", label: "待付款" },
  { href: "/orders/pending-shipment", label: "待发货" },
  { href: "/orders/shipped", label: "已发货" },
  { href: "/orders/completed", label: "已完成" },
  { href: "/orders/aftersales", label: "售后" },
] as const

const linkClass = (active: boolean) =>
  cn(
    "shrink-0 border-b-2 py-3 transition-colors",
    active ? "border-foreground font-medium text-foreground" : "border-transparent text-muted-foreground hover:text-foreground",
  )

export function OrderSubNav({ pathname }: { pathname: string }) {
  return (
    <nav aria-label="订单列表范围" className="flex gap-x-4 gap-y-1 overflow-x-auto border-b px-5 text-sm">
      {tabs.map((tab) => (
        <Link key={tab.href} href={tab.href} aria-current={pathname === tab.href ? "page" : undefined} className={linkClass(pathname === tab.href)}>
          {tab.label}
        </Link>
      ))}
    </nav>
  )
}

export const orderViewByPath: Record<string, string> = Object.fromEntries(
  [
    ["/orders", "all"],
    ["/orders/unpaid", "unpaid"],
    ["/orders/pending-shipment", "pending_shipment"],
    ["/orders/shipped", "shipped"],
    ["/orders/completed", "completed"],
    ["/orders/aftersales", "aftersales"],
  ] as const,
)