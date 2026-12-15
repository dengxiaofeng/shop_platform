const SYNC_FIELD_LABELS: Record<string, string> = {
  title: "标题",
  description: "描述",
  brand_id: "品牌",
  category_id: "类目",
  condition_grade: "成色",
  material: "材质",
  specification: "规格",
  defects: "瑕疵说明",
  sale_price: "售价",
  images: "商品图片",
  ebay_aspects: "类目属性",
  fen95_properties: "95分属性",
  wechat_mp_attributes: "小程序属性",
}

/** 把后端下发的变更字段翻译成中文，用于「待同步」提示。 */
export function listingSyncFieldLabels(fields?: string[] | null) {
  return (fields ?? []).map((field) => SYNC_FIELD_LABELS[field] ?? field).join("、")
}

export function listingSyncHint(fields?: string[] | null, platformCode?: string | null) {
  const labels = listingSyncFieldLabels(fields)
  const changed = labels ? `商品资料已修改（${labels}）` : "商品资料已修改"
  if (platformCode === "fen95") return `${changed}，请先下架再「修改商品信息」提交审核`
  return `${changed}，重新挂售可同步`
}
