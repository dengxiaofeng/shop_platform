export type AuthUser = {
  id: number
  username: string
  display_name: string
  must_change_password: boolean
  roles: { code: string; name: string }[]
  permissions: string[]
  hidden_menus?: string[]
  // 菜单管理中修改的显示名称（permission code → name），覆盖导航默认文案
  menu_titles?: Record<string, string>
  shop_scope: "all" | "restricted"
  platform_account_ids: number[]
}

export type Session = {
  access_token: string
  refresh_token: string
  expires_in: number
  token_type: string
  user: AuthUser
}

const STORAGE_KEY = "mall_erp_session"

export function readSession(): Session | null {
  if (typeof window === "undefined") {
    return null
  }
  const raw = window.localStorage.getItem(STORAGE_KEY)
  if (!raw) {
    return null
  }
  try {
    return JSON.parse(raw) as Session
  } catch {
    window.localStorage.removeItem(STORAGE_KEY)
    return null
  }
}

export function writeSession(session: Session) {
  window.localStorage.setItem(STORAGE_KEY, JSON.stringify(session))
}

export function clearSession() {
  window.localStorage.removeItem(STORAGE_KEY)
}
