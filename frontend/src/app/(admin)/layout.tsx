import { Suspense } from "react"

import { AdminShell } from "@/components/layout/admin-shell"

export default function AdminLayout({ children }: { children: React.ReactNode }) {
  return (
    <Suspense
      fallback={
        <div className="flex min-h-svh items-center justify-center text-sm text-muted-foreground">
          正在打开页面
        </div>
      }
    >
      <AdminShell>{children}</AdminShell>
    </Suspense>
  )
}
