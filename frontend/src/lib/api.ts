import { clearSession, readSession, writeSession, type Session } from "@/lib/session"

export type ApiEnvelope<T> = {
  code: number
  message: string
  data: T
  request_id: string | null
}

let refreshing: Promise<Session | null> | null = null

function isSessionExpired(status: number, body: ApiEnvelope<unknown> | null) {
  return body?.code === 40100 || (status === 401 && body?.code !== 40101)
}

function skipSessionRecovery(path: string) {
  return path.startsWith("/auth/login") || path.startsWith("/auth/refresh") || path.startsWith("/auth/logout")
}

function isPublicAuthPath(path: string) {
  return path.startsWith("/auth/login") || path.startsWith("/auth/logout")
}

function redirectToLogin(): never {
  clearSession()
  if (typeof window !== "undefined" && !window.location.pathname.startsWith("/login")) {
    const next = `${window.location.pathname}${window.location.search}`
    window.location.assign(`/login?next=${encodeURIComponent(next)}`)
    throw new Error("正在跳转登录页")
  }
  throw new Error("登录已过期，请重新登录")
}

async function refreshSession() {
  const current = readSession()
  if (!current?.refresh_token) return null
  if (!refreshing) {
    refreshing = fetch("/api/v1/auth/refresh", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: current.refresh_token }),
    })
      .then(async (response) => {
        const body = (await response.json()) as ApiEnvelope<Session>
        if (!response.ok || body.code !== 0 || !body.data?.access_token) return null
        const next = { ...current, ...body.data, user: body.data.user ?? current.user }
        writeSession(next)
        return readSession()
      })
      .catch(() => null)
      .finally(() => {
        refreshing = null
      })
  }
  return refreshing
}

async function request<T>(path: string, init: RequestInit, retry: boolean): Promise<ApiEnvelope<T>> {
  const headers = new Headers(init.headers)
  const session = readSession()
  if (session?.access_token && !isPublicAuthPath(path)) {
    headers.set("Authorization", `Bearer ${session.access_token}`)
  }
  const response = await fetch(`/api/v1${path}`, { ...init, headers })
  const raw = await response.text()
  let body: ApiEnvelope<T> | null = null
  try {
    body = raw ? (JSON.parse(raw) as ApiEnvelope<T>) : null
  } catch {
    body = null
  }
  if (isSessionExpired(response.status, body) && !skipSessionRecovery(path)) {
    if (retry) {
      const renewed = await refreshSession()
      if (renewed) return request(path, init, false)
    }
    return redirectToLogin()
  }
  if (!body) {
    if (response.status === 404 || raw.includes("was not found on the server")) {
      throw new Error("API 路由未找到 (404)：请确认后端已重启，且 Next 代理指向正确端口")
    }
    if (response.status >= 500 || raw.trim() === "Internal Server Error") {
      throw new Error("后端 API 未响应，请在 backend 目录启动服务（默认 :5001）")
    }
    throw new Error(raw.trim().slice(0, 200) || "响应无法解析")
  }
  return body
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<ApiEnvelope<T>> {
  const headers = new Headers(init.headers)
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json")
  }
  return request<T>(path, { ...init, headers }, true)
}

/** 调用失败时不抛错，便于多路径回退（如政策检测）。 */
export async function apiTry<T>(path: string, init: RequestInit = {}): Promise<ApiEnvelope<T> | null> {
  try {
    return await api<T>(path, init)
  } catch {
    return null
  }
}

export async function apiForm<T>(path: string, body: FormData, init: RequestInit = {}): Promise<ApiEnvelope<T>> {
  return request<T>(path, { ...init, method: init.method ?? "POST", body }, true)
}
