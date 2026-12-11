"use client"

import { useCallback } from "react"

import { SearchableSelect, type SearchableSelectOption } from "@/components/ui/searchable-select"
import { api } from "@/lib/api"

type CategoryRow = { id: number; name: string; parent_name?: string | null; product_count?: number }

/** 商品录入（采购/识别/手工录入）只允许选箱包根类目及其子类目 */
export const BAG_CATEGORY_ROOT_CODE = "fen95-25"

export function CategorySearchSelect({
  id,
  value,
  onValueChange,
  disabled,
  initialName,
  required,
  rootCode,
}: {
  id?: string
  value: string
  onValueChange: (value: string) => void
  disabled?: boolean
  initialName?: string
  required?: boolean
  /** 限定到指定根类目及其后代（传类目 code，如箱包 fen95-25） */
  rootCode?: string
}) {
  const loadOptions = useCallback(
    async (query: string): Promise<SearchableSelectOption[]> => {
      const params = new URLSearchParams()
      if (query.trim()) params.set("q", query.trim())
      if (value) params.set("id", value)
      if (rootCode) params.set("root_code", rootCode)
      const path = params.toString() ? `/categories?${params}` : "/categories"
      const response = await api<{ items: CategoryRow[] }>(path)
      if (response.code !== 0 || !response.data) return []
      return response.data.items.map((category) => ({
        value: String(category.id),
        label: category.parent_name ? `${category.parent_name} / ${category.name}` : category.name,
        hint: category.product_count != null ? `${category.product_count} 件商品` : undefined,
      }))
    },
    [value, rootCode],
  )

  return (
    <SearchableSelect
      id={id}
      value={value}
      disabled={disabled}
      placeholder={required ? "选择类目" : "选择类目（可留空）"}
      searchPlaceholder="输入类目名称搜索"
      emptyText="未找到类目，请换个关键词"
      selectedLabel={initialName}
      loadOptions={loadOptions}
      onValueChange={onValueChange}
    />
  )
}