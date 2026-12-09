"use client"

import Link from "next/link"

import { cn } from "@/lib/utils"

type Summary = {
  total: number
  unpaid: number
  pending_shipment: number
  shipped: number
  completed: number
  cancelled: number
}

const tabs: { href: string; label: string; countKey: keyof Summary }[] = [
  { href: "/orders", label: "全部", countKey: "total" },
  { href: "/orders/unpaid", label: "待付款", countKey: "unpaid" },
  { href: "/orders/pending-shipment", label: "待发货", countKey: "pending_shipment" },
  { href: "/orders/shipped", label: "待收货", countKey: "shipped" },
  { href: "/orders/completed", label: "已完成", countKey: "completed" },
  { href: "/orders/cancelled", label: "已取消", countKey: "cancelled" },
]

const linkClass = (active: boolean) =>
  cn(
    "shrink-0 border-b-2 py-3 transition-colors",
    active ? "border-primary font-medium text-foreground" : "border-transparent text-muted-foreground hover:text-foreground",
  )

export function OrderSubNav({ pathname, summary }: { pathname: string; summary?: Summary | null }) {
  return (
    <nav aria-label="订单列表范围" className="flex gap-x-5 gap-y-1 overflow-x-auto border-b px-5 text-sm">
      {tabs.map((tab) => {
        const count = summary?.[tab.countKey]
        return (
          <Link
            key={tab.href}
            href={tab.href}
            aria-current={pathname === tab.href ? "page" : undefined}
            className={linkClass(pathname === tab.href)}
          >
            {tab.label}
            {count != null ? <span className="ml-1 tabular-nums text-muted-foreground">{count}</span> : null}
          </Link>
        )
      })}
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
    ["/orders/cancelled", "cancelled"],
  ] as const,
)