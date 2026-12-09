const MAX_PUBLISH_IDS_IN_QUERY = 50
const MAX_PUBLISH_IDS_IN_STORAGE = 200

export function parsePublishProductIds(
  searchParams: Pick<URLSearchParams, "get">,
  singleProductId: number | null,
): number[] {
  const storageKey = searchParams.get("product_ids_key")
  if (storageKey && typeof window !== "undefined") {
    try {
      const raw = sessionStorage.getItem(storageKey)
      if (raw) {
        const parsed: unknown = JSON.parse(raw)
        if (Array.isArray(parsed)) {
          return [...new Set(parsed.map((value) => Number(value)).filter((id) => id > 0))]
        }
      }
    } catch {
      /* ignore */
    }
  }
  const bulk = searchParams.get("product_ids") || ""
  const fromQuery = bulk
    .split(/[,，\s]+/)
    .map((part) => Number(part.trim()))
    .filter((id) => id > 0)
  if (fromQuery.length) return [...new Set(fromQuery)]
  if (singleProductId) return [singleProductId]
  return []
}

export function publishingBatchHref(productIds: number[], platform?: string): string {
  const unique = [...new Set(productIds)].filter((id) => id > 0)
  if (!unique.length) return "/publishing"
  const params = new URLSearchParams()
  if (platform) params.set("platform", platform)
  if (unique.length <= MAX_PUBLISH_IDS_IN_QUERY) {
    params.set("product_ids", unique.join(","))
  } else if (typeof window !== "undefined") {
    const key = `publish_batch_${Date.now()}`
    sessionStorage.setItem(key, JSON.stringify(unique.slice(0, MAX_PUBLISH_IDS_IN_STORAGE)))
    params.set("product_ids_key", key)
  }
  const query = params.toString()
  return query ? `/publishing?${query}` : "/publishing"
}