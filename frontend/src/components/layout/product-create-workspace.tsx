"use client"

import Link from "next/link"
import { useState } from "react"
import { ArrowLeft, FileSpreadsheet, ImagePlus, PackagePlus, Upload } from "lucide-react"
import { usePermissions } from "@/components/layout/permissions-context"
import { EntryMethodTabs } from "@/components/layout/product-entry-ui"
import { ProductManualEntry } from "@/components/layout/product-manual-entry"
import { ProductRecognitionWorkspace } from "@/components/layout/product-recognition-workspace"
import { Button } from "@/components/ui/button"

const methods = [
  { href: "/products/new", title: "手工录入", description: "逐项填写商品资料", permission: "menu.products.create", icon: PackagePlus },
  { href: "/ai/recognition", title: "图片识别", description: "上传图片后人工确认字段", permission: "menu.ai.recognition", icon: ImagePlus },
  { href: "/import", title: "Excel 导入", description: "按模板批量校验商品", permission: "menu.import", icon: FileSpreadsheet },
] as const

export function ProductCreateWorkspace({ pathname }: { pathname: string }) {
  const permissions = usePermissions()
  const visibleMethods = methods.filter((method) => permissions.includes(method.permission))
  const method = methods.find((item) => item.href === pathname) ?? methods[0]
  const [filename, setFilename] = useState("")
  const isManual = pathname === "/products/new"
  const isImage = pathname === "/ai/recognition"

  const pageTitle = isManual ? "手工录入商品" : isImage ? "图片识别录入" : "新增商品"
  const pageDescription = isManual
    ? "按步骤填写商品资料，保存为草稿后可继续上传图片并提交审核。"
    : isImage
      ? "上传一组商品图片，核对字段建议后生成草稿；识别结果禁止直接发布。"
      : "选择资料录入方式。识别和导入结果均需人工确认。"

  return (
    <div className="space-y-4">
      <section className="overflow-hidden rounded-xl border bg-card shadow-xs">
        <div className="p-5">
          {permissions.includes("menu.procurement") && (
            <Link
              href="/products/procurement"
              className="inline-flex items-center gap-1.5 text-sm text-muted-foreground transition-colors hover:text-foreground"
            >
              <ArrowLeft className="size-4 shrink-0" />
              返回采购管理
            </Link>
          )}
          <h1 className="mt-3 text-xl font-semibold tracking-tight">{pageTitle}</h1>
          <p className="mt-1 max-w-2xl text-sm text-muted-foreground">{pageDescription}</p>
        </div>
        <div className="px-5">
          <EntryMethodTabs pathname={pathname} methods={visibleMethods} />
        </div>
      </section>

      {isManual ? (
        <ProductManualEntry />
      ) : isImage ? (
        <ProductRecognitionWorkspace />
      ) : (
        <section className="overflow-hidden rounded-xl border bg-card shadow-xs">
          <div className="border-b px-5 py-4 md:px-6">
            <h2 className="text-base font-semibold">{method.title}</h2>
            <p className="mt-1 text-sm text-muted-foreground">使用模板整理商品信息，逐行校验后生成商品草稿。</p>
          </div>
          <div className="p-5 md:p-6">
            <label className="flex min-h-52 cursor-pointer flex-col items-center justify-center rounded-xl border border-dashed bg-muted/15 px-6 text-center transition-colors hover:bg-muted/30">
              <Upload className="size-6 text-muted-foreground" />
              <span className="mt-3 text-sm font-medium">{filename || "选择 Excel 文件"}</span>
              <span className="mt-1 text-xs text-muted-foreground">支持 XLSX、XLS；重复 SKU 不会自动覆盖</span>
              <input
                type="file"
                accept=".xlsx,.xls"
                onChange={(event) => setFilename(Array.from(event.target.files ?? []).map((file) => file.name).join("、"))}
                className="sr-only"
              />
            </label>
          </div>
          <div className="flex flex-wrap items-center justify-between gap-3 border-t bg-muted/15 px-5 py-4 text-xs text-muted-foreground md:px-6">
            <span>导入接口尚未接入，当前仅提供流程预览。</span>
            <button type="button" disabled className="rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground opacity-50">
              校验并导入
            </button>
          </div>
        </section>
      )}
    </div>
  )
}