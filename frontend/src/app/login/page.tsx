"use client"

import { FormEvent, useEffect, useState } from "react"
import { useRouter, useSearchParams } from "next/navigation"
import { Check, ChevronDown, Eye, EyeOff, Globe } from "lucide-react"
import { toast } from "sonner"

import { WorkspacePreview } from "@/components/login/workspace-preview"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { api } from "@/lib/api"
import { writeSession, type Session } from "@/lib/session"

const rememberedUsernameKey = "listora.remembered-username"

export default function LoginPage() {
  const router = useRouter()
  const searchParams = useSearchParams()
  const [username, setUsername] = useState("")
  const [password, setPassword] = useState("")
  const [remember, setRemember] = useState(false)
  const [showPassword, setShowPassword] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState("")

  useEffect(() => {
    const saved = window.localStorage.getItem(rememberedUsernameKey)
    if (!saved) {
      return
    }
    setUsername(saved)
    setRemember(true)
  }, [])

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    setSubmitting(true)
    setError("")
    if (remember) {
      window.localStorage.setItem(rememberedUsernameKey, username)
    } else {
      window.localStorage.removeItem(rememberedUsernameKey)
    }
    try {
      const body = await api<Session>("/auth/login", {
        method: "POST",
        body: JSON.stringify({ username, password }),
      })
      if (body.code !== 0 || !body.data) {
        const message = body.message || "登录失败"
        setError(message)
        toast.error(message)
        return
      }
      writeSession(body.data)
      const next = searchParams.get("next")
      router.replace(next && next.startsWith("/") && !next.startsWith("//") ? next : "/dashboard")
    } catch {
      setError("无法连接服务器")
      toast.error("无法连接服务器")
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <main className="flex min-h-svh flex-col bg-white text-[#171717] lg:h-svh lg:overflow-hidden">
      <header className="flex shrink-0 items-center justify-between px-6 py-4 sm:px-8 sm:py-5">
        <div className="flex items-center gap-2.5">
          <LogoMark />
          <span className="text-[15px] font-bold tracking-[0.08em]">LISTORA</span>
        </div>
        <LanguageSwitch />
      </header>

      <div className="grid min-h-0 flex-1 lg:grid-cols-[minmax(360px,0.86fr)_minmax(0,1.14fr)] lg:pr-4 lg:pb-4">
        <section className="flex items-center overflow-y-auto px-6 py-6 sm:px-12 lg:px-16 xl:pl-24">
          <form className="w-full max-w-[340px]" onSubmit={onSubmit}>
            <h1 className="text-[28px] leading-none font-semibold tracking-tight">登录工作台</h1>
            <p className="mt-3 text-sm text-[#8d8d8d]">请输入您的账号信息以继续</p>

            <div className="mt-8">
              <Label htmlFor="username" className="text-[13px] font-medium text-[#262626]">
                账号
              </Label>
              <Input
                id="username"
                autoComplete="username"
                placeholder="请输入账号或邮箱"
                value={username}
                onChange={(event) => setUsername(event.target.value)}
                required
                className="mt-2 h-10 rounded-lg border-[#ededed] bg-[#f6f6f6] px-3 text-[13px] text-[#171717] shadow-none placeholder:text-[#c4c4c4] focus-visible:border-[#d4d4d4] focus-visible:ring-0 md:text-[13px] dark:border-[#ededed] dark:bg-[#f6f6f6]"
              />
            </div>

            <div className="mt-4">
              <Label htmlFor="password" className="text-[13px] font-medium text-[#262626]">
                密码
              </Label>
              <div className="relative mt-2">
                <Input
                  id="password"
                  type={showPassword ? "text" : "password"}
                  autoComplete="current-password"
                  placeholder="请输入密码"
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  required
                  className="h-10 rounded-lg border-[#ededed] bg-[#f6f6f6] px-3 pr-10 text-[13px] text-[#171717] shadow-none placeholder:text-[#c4c4c4] focus-visible:border-[#d4d4d4] focus-visible:ring-0 md:text-[13px] dark:border-[#ededed] dark:bg-[#f6f6f6]"
                />
                <button
                  type="button"
                  className="absolute top-1/2 right-3 -translate-y-1/2 text-[#b0b0b0] outline-none hover:text-[#171717] focus-visible:text-[#171717]"
                  aria-label={showPassword ? "隐藏密码" : "显示密码"}
                  onClick={() => setShowPassword((current) => !current)}
                >
                  {showPassword ? <EyeOff className="size-4" /> : <Eye className="size-4" />}
                </button>
              </div>
            </div>

            <div className="mt-3.5 flex items-center justify-between">
              <label className="inline-flex cursor-pointer items-center gap-2 text-[13px] text-[#404040]">
                <span className="relative grid size-4 place-items-center">
                  <input
                    type="checkbox"
                    checked={remember}
                    onChange={(event) => setRemember(event.target.checked)}
                    className="peer size-4 appearance-none rounded-[3px] border border-[#d0d0d0] bg-white checked:border-[#171717] checked:bg-[#171717] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#171717]"
                  />
                  <Check className="pointer-events-none absolute size-3 text-white opacity-0 peer-checked:opacity-100" strokeWidth={3} />
                </span>
                记住账号
              </label>
              <button
                type="button"
                className="text-[13px] text-[#8a8a8a] outline-none hover:text-[#171717] focus-visible:text-[#171717]"
                onClick={() => toast.message("请联系管理员重置密码")}
              >
                忘记密码？
              </button>
            </div>

            {error ? (
              <p className="mt-3 text-sm text-red-600" role="alert">
                {error}
              </p>
            ) : null}

            <Button
              type="submit"
              disabled={submitting}
              className="mt-4 h-11 w-full rounded-lg bg-[#1c1c1c] text-sm font-medium text-white hover:bg-black"
            >
              {submitting ? "登录中" : "登录"}
            </Button>

            <p className="mt-8 text-center text-[13px] text-[#9a9a9a]">没有账号？联系管理员</p>
          </form>
        </section>

        <section className="m-4 min-h-[480px] overflow-hidden rounded-[28px] bg-[#f3f3f3] lg:m-0 lg:min-h-0">
          <WorkspacePreview />
        </section>
      </div>
    </main>
  )
}

function LogoMark() {
  return (
    <span className="grid size-8 place-items-center rounded-[7px] bg-[#171717] text-white">
      <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
        <rect x="1.6" y="1.6" width="5.6" height="5.6" rx="1.1" fill="white" />
        <rect x="8.8" y="1.6" width="5.6" height="5.6" rx="1.1" fill="white" />
        <rect x="1.6" y="8.8" width="5.6" height="5.6" rx="1.1" fill="white" />
        <rect x="8.8" y="8.8" width="5.6" height="5.6" rx="1.1" fill="white" />
      </svg>
    </span>
  )
}

function LanguageSwitch() {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        className="inline-flex h-9 items-center gap-1.5 rounded-full border border-[#e7e7e7] bg-white px-3 text-sm text-[#171717] shadow-[0_1px_2px_rgba(23,23,23,0.04)] outline-none hover:bg-[#fafafa] focus-visible:ring-2 focus-visible:ring-[#171717]/15 data-popup-open:bg-[#fafafa]"
        aria-label="语言"
      >
        <Globe className="size-4" strokeWidth={1.75} />
        简体中文
        <ChevronDown className="size-3.5 text-[#737373]" />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="min-w-36">
        <DropdownMenuItem className="justify-between">
          简体中文
          <Check className="size-4" />
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
