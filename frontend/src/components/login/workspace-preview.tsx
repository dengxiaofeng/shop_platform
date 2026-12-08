const channels = [
  {
    key: "ebay",
    icon: <span className="text-[15px] leading-none font-black tracking-[-0.04em]">ebay</span>,
    name: "eBay",
  },
  {
    key: "95",
    icon: <span className="text-[15px] leading-none font-bold tracking-tight">95分</span>,
    name: "95分",
  },
  {
    key: "hongbulin",
    icon: <HangerMark />,
    name: "红布林",
  },
  {
    key: "wechat",
    icon: <WechatMark />,
    name: "微信",
  },
] as const

export function WorkspacePreview() {
  return (
    <div className="flex h-full min-h-0 flex-col items-center justify-center px-6 py-8 sm:px-10">
      <div className="flex items-center">
        <ProductCard />
        <ChannelLinks />
        <ul className="flex w-[232px] flex-col gap-3">
          {channels.map((channel) => (
            <li
              key={channel.key}
              className="flex h-[52px] items-center gap-3 rounded-xl border border-[#e6e6e6] bg-white px-3.5 shadow-[0_1px_2px_rgba(23,23,23,0.04)]"
            >
              <span className="flex w-[52px] shrink-0 items-center text-[#171717]">{channel.icon}</span>
              <span className="text-sm text-[#171717]">{channel.name}</span>
              <CheckMark />
            </li>
          ))}
        </ul>
      </div>

      <div className="mt-8 max-w-md text-center sm:mt-10">
        <h2 className="text-[26px] leading-tight font-semibold tracking-tight text-[#171717] sm:text-[28px]">
          一个工作台，管理多个销售渠道
        </h2>
        <p className="mt-2.5 text-sm text-[#8a8a8a]">统一商品资料，高效完成多平台刊登。</p>
      </div>
    </div>
  )
}

function ProductCard() {
  return (
    <div className="flex h-[196px] w-[148px] flex-col rounded-2xl border border-[#e5e5e5] bg-white px-4 pt-4 pb-3.5 shadow-[0_1px_2px_rgba(23,23,23,0.04)]">
      <Handbag className="mx-auto mt-1 h-[86px] w-[86px] text-[#171717]" />
      <p className="mt-2 text-[11px] tracking-wide text-[#737373]">SKU: BAG-001</p>
      <div className="mt-auto space-y-1.5 pt-3">
        <div className="h-[5px] w-14 rounded-full bg-[#e5e5e5]" />
        <div className="h-[5px] w-9 rounded-full bg-[#ececec]" />
      </div>
    </div>
  )
}

function ChannelLinks() {
  return (
    <svg
      aria-hidden="true"
      className="shrink-0 text-[#171717]"
      width="68"
      height="244"
      viewBox="0 0 68 244"
      fill="none"
    >
      <g stroke="currentColor" strokeWidth="1.35" strokeLinecap="round" strokeLinejoin="round">
        <path d="M0 122H14Q22 122 22 114V34Q22 26 30 26H68" />
        <path d="M22 114V98Q22 90 30 90H68" />
        <path d="M14 122Q22 122 22 130V146Q22 154 30 154H68" />
        <path d="M22 146V210Q22 218 30 218H68" />
      </g>
    </svg>
  )
}

function Handbag({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 88 80" fill="none" aria-hidden="true">
      <path
        d="M31 27.5V23c0-7.2 5.2-12 13-12s13 4.8 13 12v4.5"
        stroke="currentColor"
        strokeWidth="1.7"
        strokeLinecap="round"
      />
      <path
        d="M20 28h48l5.5 40.5H14.5L20 28Z"
        stroke="currentColor"
        strokeWidth="1.7"
        strokeLinejoin="round"
      />
      <path d="M22.5 40.5h43" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
      <rect x="40" y="36.5" width="8" height="8" rx="1.4" stroke="currentColor" strokeWidth="1.5" />
      <path d="M44 38.6v3.6" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
    </svg>
  )
}

function HangerMark() {
  return (
    <span className="grid size-7 place-items-center rounded-full bg-[#171717]">
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true">
        <path
          d="M9.2 6.4a2.15 2.15 0 1 1 2.5 2.1c-.55.18-.7.45-.7.9"
          stroke="white"
          strokeWidth="1.8"
          strokeLinecap="round"
        />
        <path
          d="M11 9.6 4.4 16.7h15.2L11 9.6"
          stroke="white"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
    </span>
  )
}

function WechatMark() {
  return (
    <svg width="28" height="20" viewBox="0 0 28 20" fill="none" aria-hidden="true">
      <path
        d="M10.2 1.6C5.4 1.6 1.8 4.6 1.8 8.3c0 2.1 1.2 4 3.2 5.2l-.7 2.4 2.7-1.4c1 .4 2.1.6 3.2.6 4.8 0 8.4-3 8.4-6.8s-3.6-6.7-8.4-6.7Z"
        fill="#171717"
      />
      <path
        d="M19.2 6.2c3.6.5 6.5 3 6.5 6.1 0 1.8-1 3.4-2.6 4.5l.5 2-2.3-1.2c-.7.2-1.4.3-2.1.3-1 0-2-.2-2.8-.6.5-2.2 0-4.6-1.6-6.2 1-2.6 2.6-4.4 4.4-4.9Z"
        fill="#171717"
      />
      <circle cx="7.3" cy="8" r="1" fill="white" />
      <circle cx="12.1" cy="8" r="1" fill="white" />
      <circle cx="17.6" cy="11.5" r=".8" fill="white" />
      <circle cx="21.1" cy="11.5" r=".8" fill="white" />
    </svg>
  )
}

function CheckMark() {
  return (
    <svg className="ml-auto size-[18px] shrink-0 text-[#171717]" viewBox="0 0 18 18" fill="none" aria-hidden="true">
      <circle cx="9" cy="9" r="7.1" stroke="currentColor" strokeWidth="1.3" />
      <path
        d="M5.4 9.15 7.7 11.4 12.5 6.5"
        stroke="currentColor"
        strokeWidth="1.3"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  )
}
