import Link from "next/link"
import { ArrowRight, Package, PackagePlus, Send, ShoppingBag, TriangleAlert } from "lucide-react"

export const instant = false
export const metadata = { title: "数据概览" }

const overview = [
  { title: "商品总数", detail: "商品库中的全部商品", icon: Package, href: "/products" },
  { title: "今日订单", detail: "查看订单处理情况", icon: ShoppingBag, href: "/orders" },
  { title: "可售商品", detail: "查看可售商品资料", icon: Package, href: "/products" },
  { title: "失败任务", detail: "需要关注的任务", icon: TriangleAlert, href: "/tasks/failed" },
]
const actions = [
  { title: "新增商品", detail: "录入、识别或导入商品资料", icon: PackagePlus, href: "/products/new" },
  { title: "订单发货", detail: "处理已付款的待发货订单", icon: ShoppingBag, href: "/orders/pending-shipment" },
  { title: "发布商品", detail: "选择店铺并校验发布内容", icon: Send, href: "/publishing" },
]

export default function DashboardPage() {
  return <div className="space-y-7">
    <div><h1 className="text-3xl font-bold tracking-tight">工作台</h1><p className="mt-1.5 text-sm text-muted-foreground">查看经营概况，处理今天的运营事项。</p></div>
    <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4" aria-label="经营指标">
      {overview.map((item) => { const Icon = item.icon; return <Link key={item.href} href={item.href} className="rounded-xl border bg-card p-5 shadow-xs transition-colors hover:bg-accent focus-visible:outline-2 focus-visible:outline-ring"><div className="flex items-center justify-between"><h2 className="text-sm font-medium">{item.title}</h2><Icon className="size-4 text-muted-foreground" /></div><p className="mt-5 text-2xl font-semibold tabular-nums">—</p><p className="mt-1 text-xs text-muted-foreground">{item.detail}</p></Link> })}
    </section>
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1.7fr)_minmax(300px,1fr)]">
      <section className="rounded-xl border bg-card p-6 shadow-xs"><div className="flex items-center justify-between"><div><h2 className="text-lg font-semibold">经营趋势</h2><p className="mt-1 text-sm text-muted-foreground">订单与销售数据</p></div><Link href="/reports" className="text-sm font-medium underline-offset-4 hover:underline">查看报表</Link></div><div className="mt-6 flex h-72 items-center justify-center rounded-lg border border-dashed bg-muted/30 px-4 text-center"><div><p className="text-sm font-medium">暂无报表数据</p><p className="mt-1 text-xs text-muted-foreground">报表接口接入后将在这里显示趋势。</p></div></div></section>
      <section className="rounded-xl border bg-card p-6 shadow-xs"><h2 className="text-lg font-semibold">快捷处理</h2><p className="mt-1 text-sm text-muted-foreground">常用运营流程</p><div className="mt-5 divide-y">{actions.map((item) => { const Icon = item.icon; return <Link key={item.href} href={item.href} className="flex items-center gap-3 py-4 first:pt-0 last:pb-0 hover:text-primary focus-visible:outline-2 focus-visible:outline-ring"><span className="flex size-9 shrink-0 items-center justify-center rounded-md bg-muted"><Icon className="size-4" /></span><span className="min-w-0 flex-1"><span className="block text-sm font-medium">{item.title}</span><span className="mt-0.5 block text-xs text-muted-foreground">{item.detail}</span></span><ArrowRight className="size-4 text-muted-foreground" /></Link> })}</div></section>
    </div>
  </div>
}
