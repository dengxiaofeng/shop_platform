import type { Metadata } from "next"
import { notFound, redirect } from "next/navigation"

import { ModulePage } from "@/components/layout/module-page"
import { CatalogTaxonomyWorkspace } from "@/components/layout/catalog-taxonomy-workspace"
import { ProductWorkspace } from "@/components/layout/product-workspace"
import { ProductCreateWorkspace } from "@/components/layout/product-create-workspace"
import { ProductDetailWorkspace } from "@/components/layout/product-detail-workspace"
import { CollectionWorkspace } from "@/components/layout/collection-workspace"
import { PublishingWorkspace } from "@/components/layout/publishing-workspace"
import { OrdersWorkspace } from "@/components/layout/orders-workspace"
import { SystemWorkspace } from "@/components/layout/system-workspace"
import { PlatformWorkspace } from "@/components/layout/platform-workspace"
import { findPage } from "@/config/navigation"

type PageProps = {
  params: Promise<{ slug: string[] }>
}

export const instant = false

export async function generateMetadata({ params }: PageProps): Promise<Metadata> {
  const { slug } = await params
  const page = findPage(`/${slug.join("/")}`)
  const pathname = `/${slug.join("/")}`
  if (slug.length === 2 && slug[0] === "products" && /^\d+$/.test(slug[1])) return { title: "商品详情" }
  if (pathname === "/ai/recognition") return { title: "图片识别" }
  if (pathname === "/collection" || pathname === "/collection/records")
    return { title: pathname === "/collection/records" ? "爬虫 Job 列表" : "Job 爬虫" }
  return { title: ["/products/new", "/import"].includes(pathname) ? "新增商品" : page?.item.title ?? "未找到页面" }
}

export default async function SectionPage({ params }: PageProps) {
  const { slug } = await params
  if (slug.length === 2 && slug[0] === "products" && /^\d+$/.test(slug[1])) {
    return <ProductDetailWorkspace productId={Number(slug[1])} />
  }
  const page = findPage(`/${slug.join("/")}`)
  if (!page) {
    notFound()
  }
  const pathname = `/${slug.join("/")}`
  if (pathname === "/orders/conflicts") {
    redirect("/orders")
  }
  if (["/products/new", "/ai/recognition", "/import"].includes(pathname)) {
    return <ProductCreateWorkspace key={pathname} pathname={pathname} />
  }
  if (["/publishing", "/publishing/batch", "/publishing/records"].includes(pathname)) {
    return <PublishingWorkspace key={pathname} pathname={pathname} />
  }
  if (pathname === "/platforms") {
    return <PlatformWorkspace />
  }
  if (pathname === "/collection" || pathname === "/collection/records") {
    return <CollectionWorkspace key={pathname} pathname={pathname} />
  }
  if (pathname === "/products/brands" || pathname === "/products/categories") {
    return <CatalogTaxonomyWorkspace pathname={pathname} />
  }
  if (page.group === "商品中心") {
    return <ProductWorkspace pathname={`/${slug.join("/")}`} />
  }
  if (page.group === "订单中心") {
    return <OrdersWorkspace pathname={pathname} />
  }
  if (["/system/users", "/system/roles", "/system/permissions", "/system/logs", "/system/settings"].includes(pathname)) {
    return <SystemWorkspace pathname={pathname} />
  }
  return (
    <ModulePage
      title={page.item.title}
      description={page.item.description}
    />
  )
}
