import Link from "next/link"

import { Button } from "@/components/ui/button"

export default function NotFound() {
  return (
    <main className="flex min-h-svh flex-col items-center justify-center gap-3 p-6 text-center">
      <h1 className="text-2xl font-semibold">页面不存在</h1>
      <p className="text-sm text-muted-foreground">请从侧边栏进入已规划的功能。</p>
      <Button render={<Link href="/dashboard" />}>返回工作台</Button>
    </main>
  )
}
