"use client"

import { useCallback } from "react"

import { SearchableSelect, type SearchableSelectOption } from "@/components/ui/searchable-select"
import { api } from "@/lib/api"

type BrandRow = { id: number; name: string; product_count?: number }

export function BrandSearchSelect({
  id,
  value,
  onValueChange,
  disabled,
  initialName,
}: {
  id?: string
  value: string
  onValueChange: (value: string) => void
  disabled?: boolean
  initialName?: string
}) {
  const loadOptions = useCallback(
    async (query: string): Promise<SearchableSelectOption[]> => {
      const params = new URLSearchParams()
      if (query.trim()) params.set("q", query.trim())
      if (value) params.set("id", value)
      const path = params.toString() ? `/brands?${params}` : "/brands"
      const response = await api<{ items: BrandRow[] }>(path)
      if (response.code !== 0 || !response.data) return []
      return response.data.items.map((brand) => ({
        value: String(brand.id),
        label: brand.name,
        hint: brand.product_count != null ? `${brand.product_count} 件商品` : undefined,
      }))
    },
    [value],
  )

  return (
    <SearchableSelect
      id={id}
      value={value}
      disabled={disabled}
      placeholder="选择品牌（可留空）"
      searchPlaceholder="输入品牌名称搜索"
      emptyText="未找到品牌，请换个关键词"
      selectedLabel={initialName}
      loadOptions={loadOptions}
      onValueChange={onValueChange}
    />
  )
}