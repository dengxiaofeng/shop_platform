import type { Metadata } from "next"
import { Suspense } from "react"

export const metadata: Metadata = {
  title: "登录工作台",
}

export default function LoginLayout({ children }: { children: React.ReactNode }) {
  return <Suspense fallback={<div className="min-h-svh bg-white" />}>{children}</Suspense>
}
