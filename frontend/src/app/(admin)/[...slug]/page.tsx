import type { Metadata } from "next"
import { notFound, redirect } from "next/navigation"

import { ModulePage } from "@/components/layout/module-page"
import { resolveSection, sectionTitle } from "./workspaces"

type PageProps = {
  params: Promise<{ slug: string[] }>
}

export const instant = false

export async function generateMetadata({ params }: PageProps): Promise<Metadata> {
  const { slug } = await params
  return { title: sectionTitle(slug) }
}

export default async function SectionPage({ params }: PageProps) {
  const { slug } = await params
  const section = resolveSection(slug)
  if (section.type === "redirect") {
    redirect(section.to)
  }
  if (section.type === "workspace") {
    return section.node
  }
  if (!section.page) {
    notFound()
  }
  return (
    <ModulePage
      title={section.page.item.title}
      description={section.page.item.description}
    />
  )
}
