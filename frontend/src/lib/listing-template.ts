export type ListingTemplatePayload = {
  lang: string
  html: string
  plain_text: string
  image_urls: string[]
  image_count?: number
  unique_image_count?: number
  suggested_title_en?: string
  needs_public_images?: boolean
  en_fields_omitted?: string[]
  ai_translated?: string[]
  translation_error?: string
  contains_cjk?: boolean
}

export function stripHtmlText(value: string) {
  return value
    .replace(/<[^>]+>/g, " ")
    .replace(/\s+/g, " ")
    .trim()
}