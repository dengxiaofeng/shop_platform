import {
  LayoutDashboard,
  ListTodo,
  Package,
  ScrollText,
  Send,
  Settings,
  ShoppingCart,
  Sparkles,
  Store,
  type LucideIcon,
} from "lucide-react"

export type NavItem = {
  title: string
  href: string
  permission: string
  description: string
  hidden?: boolean
}

export type NavGroup = {
  title: string
  icon: LucideIcon
  items: NavItem[]
}

export const navigation: NavGroup[] = [
  {
    title: "工作台",
    icon: LayoutDashboard,
    items: [
      {
        title: "数据概览",
        href: "/dashboard",
        permission: "menu.dashboard",
        description: "商品、订单、任务和异常的经营概览。",
      },
    ],
  },
  {
    title: "商品管理",
    icon: Package,
    items: [
      {
        title: "全部商品",
        href: "/products",
        permission: "menu.products",
        description: "统一商品库。支持筛选、分页和跨页批选。",
      },
      {
        title: "采购管理",
        href: "/products/procurement",
        permission: "menu.procurement",
        description: "登记采购单、跟踪到货并一键入库，采购成本写回商品 SKU。",
      },
      {
        title: "供应商",
        href: "/products/suppliers",
        permission: "menu.procurement",
        description: "维护采购供应商档案，采购单选择后自动带出联系人。",
      },
      {
        title: "新增商品",
        href: "/products/new",
        permission: "menu.products.create",
        description: "商品资料在采购管理中登记采购单时创建。",
        hidden: true,
      },
      {
        title: "商品类目",
        href: "/products/categories",
        permission: "menu.categories",
        description: "维护类目树，以及类目上的必填字段规则。",
      },
      {
        title: "品牌",
        href: "/products/brands",
        permission: "menu.brands",
        description: "维护品牌字典。未知品牌需要显式记录。",
      },
      { title: "库存总览", href: "/inventory", permission: "menu.inventory", description: "可售库存 = 实物在库 - 已锁定。库存以 MySQL 为准。" },
      { title: "库存调整", href: "/inventory/adjust", permission: "menu.inventory", description: "入库、出库和调整需要单独权限，并写入流水。" },
      { title: "库存流水", href: "/inventory/logs", permission: "menu.inventory", description: "按事件键去重的库存变动记录。" },
      { title: "盘点", href: "/inventory/stocktake", permission: "menu.inventory", description: "盘点差异确认后生成调整流水。" },
      { title: "库存预警", href: "/inventory/alerts", permission: "menu.inventory", description: "低库存和冲突告警。" },
    ],
  },
  {
    title: "AI 与采集",
    icon: Sparkles,
    items: [
      {
        title: "图片识别",
        href: "/ai/recognition",
        permission: "menu.ai.recognition",
        description: "按商品组上传图片，人工确认字段后再生成草稿。",
      },
      {
        title: "识别记录",
        href: "/ai/records",
        permission: "menu.ai.records",
        description: "查看识别任务、模型版本、原始结果和人工修正。",
      },
      {
        title: "Job 爬虫",
        href: "/collection",
        permission: "menu.collection",
        description: "选择爬虫来源即可；抓取计划由后端适配器生成，Worker 异步执行。",
      },
      {
        title: "爬虫 Job 列表",
        href: "/collection/records",
        permission: "menu.collection.records",
        description: "查看 Job 进度、子任务 URL、失败原因与抓取快照。",
      },
      {
        title: "Excel 导入",
        href: "/import",
        permission: "menu.import",
        description: "按模板逐行校验。重复 SKU 不会自动覆盖。",
      },
    ],
  },
  {
    title: "发布中心",
    icon: Send,
    items: [
      {
        title: "多平台挂售",
        href: "/publishing",
        permission: "menu.publishing",
        description: "选择商品、店铺和差异化字段，校验后创建异步发布任务。",
      },
      {
        title: "批量上架",
        href: "/publishing/batch",
        permission: "menu.publishing.batch",
        description: "按商品和店铺拆分执行，部分失败不影响其他条目。",
      },
      {
        title: "批量下架",
        href: "/publishing/unpublish",
        permission: "menu.publishing.unpublish",
        description: "下架期间如果售出，订单仍正常接收。",
      },
      {
        title: "整店下架",
        href: "/publishing/store",
        permission: "menu.publishing.store_unpublish",
        description: "预览数量并二次确认。失败和未知状态不会显示为全部成功。",
      },
      {
        title: "挂售任务",
        href: "/publishing/records",
        permission: "menu.publishing.records",
        description: "查看外部刊登 ID、期望状态和最近确认的远端状态。",
      },
    ],
  },
  {
    title: "平台管理",
    icon: Store,
    items: [
      {
        title: "店铺账号",
        href: "/platforms",
        permission: "menu.platforms",
        description: "每个店铺独立配置授权、市场、币种和库存策略。",
      },
      {
        title: "小程序",
        href: "/platforms/wechat",
        permission: "menu.platforms.wechat",
        description: "微信小程序店铺。未确认接口前保持人工模式。",
      },
      {
        title: "95分",
        href: "/platforms/fen95",
        permission: "menu.platforms.fen95",
        description: "95分店铺。自动化以上线授权为准。",
      },
      {
        title: "eBay",
        href: "/platforms/ebay",
        permission: "menu.platforms.ebay",
        description: "eBay 店铺。需要开发者账号、卖家授权和市场政策。",
      },
      {
        title: "eBay 类目",
        href: "/platforms/ebay/categories",
        permission: "menu.platforms.ebay",
        description: "同步 eBay 官方类目树，维护本地类目映射与类目必填属性。",
      },
      {
        title: "红布林",
        href: "/platforms/hongbulin",
        permission: "menu.platforms.hongbulin",
        description: "红布林店铺。商家合作接口确认前保持人工模式。",
      },
      {
        title: "字段映射",
        href: "/platforms/mappings",
        permission: "menu.platforms.mappings",
        description: "维护类目、品牌、成色和字段映射。映射不进入商品核心表。",
      },
      {
        title: "授权配置",
        href: "/platforms/auth",
        permission: "menu.platforms.auth",
        description: "查看授权有效期、健康状态和过期告警。凭证只保存密文。",
      },
    ],
  },
  {
    title: "订单管理",
    icon: ShoppingCart,
    items: [
      { title: "全部订单", href: "/orders", permission: "menu.orders", description: "按平台订单号、店铺和状态查询订单。" },
      { title: "待付款", href: "/orders/unpaid", permission: "menu.orders", description: "尚未付款的订单。" },
      { title: "待发货", href: "/orders/pending-shipment", permission: "menu.orders", description: "已付款、等待发货的订单。" },
      { title: "已发货", href: "/orders/shipped", permission: "menu.orders", description: "已回传物流的订单。" },
      { title: "已完成", href: "/orders/completed", permission: "menu.orders", description: "履约完成的订单。" },
      { title: "已取消", href: "/orders/cancelled", permission: "menu.orders", description: "买家或平台取消的订单。" },
      { title: "售后", href: "/orders/aftersales", permission: "menu.orders", description: "部分退款和退货。取消会释放本地锁定，不会自动把库存推回各平台。" },
    ],
  },
  {
    title: "任务中心",
    icon: ListTodo,
    items: [
      { title: "定时任务", href: "/tasks", permission: "menu.tasks", description: "cron 调度、暂停恢复、立即执行与并发控制。" },
      { title: "调度日志", href: "/tasks/logs", permission: "menu.tasks", description: "定时与手动触发的执行结果、耗时和错误。" },
      { title: "识别任务", href: "/tasks/recognition", permission: "menu.tasks", description: "图片识别任务进度。" },
      { title: "爬虫 Job", href: "/tasks/collection", permission: "menu.tasks", description: "collection 类型 Job 与 Worker 进度。" },
      { title: "发布任务", href: "/tasks/publish", permission: "menu.tasks", description: "上架和刊登核对任务。" },
      { title: "下架任务", href: "/tasks/unpublish", permission: "menu.tasks", description: "下架和整店下架任务。" },
      { title: "同步任务", href: "/tasks/sync", permission: "menu.tasks", description: "订单、库存和价格同步。" },
      { title: "失败任务", href: "/tasks/failed", permission: "menu.tasks", description: "可重试失败项。参数错误不会盲目重试。" },
    ],
  },
  {
    title: "系统管理",
    icon: Settings,
    items: [
      { title: "账号管理", href: "/system/users", permission: "menu.system.users", description: "账号、角色分配、启停、删除和密码重置。" },
      { title: "角色与权限", href: "/system/roles", permission: "menu.system.roles", description: "角色维护与菜单权限树分配，服务端独立校验。" },
      { title: "菜单管理", href: "/system/menus", permission: "menu.system.menus", description: "维护目录、菜单、按钮与数据权限节点。" },
      { title: "系统设置", href: "/system/settings", permission: "menu.system.settings", description: "站点、上传、识别与任务参数的分组配置。" },
      { title: "通知", href: "/system/notifications", permission: "menu.system.notifications", description: "订单、上架与库存消息统一汇总，支持未读筛选和一键已读。" },
    ],
  },
  {
    title: "日志管理",
    icon: ScrollText,
    items: [
      { title: "操作日志", href: "/system/logs", permission: "menu.system.logs", description: "关键操作审计。普通管理员不能修改历史日志。" },
      { title: "接口追踪", href: "/system/traces", permission: "menu.system.traces", description: "API 请求耗时与上下架、订单操作的业务链路。" },
            { title: "Webhook 回调", href: "/system/webhooks", permission: "menu.system.webhooks", description: "95分等平台回调事件的接收、验签与处理结果。" },
    ],
  },
]

export const productListPages: Record<string, { title: string; description: string; listStatus: string }> = {
  "/products": { title: "全部商品", description: "查看已同步的商品资料与状态。", listStatus: "all" },
  "/products/selling": { title: "已挂售", description: "当前在售（平台挂售）的商品。", listStatus: "selling" },
  "/products/offline": { title: "已下架", description: "已执行下架、不再在售的商品。", listStatus: "offline" },
}

export function findPage(pathname: string): { group: string; item: NavItem } | null {
  const productList = productListPages[pathname]
  if (productList) {
    return {
      group: "商品管理",
      item: {
        title: productList.title,
        href: pathname,
        permission: "menu.products",
        description: productList.description,
      },
    }
  }
  for (const group of navigation) {
    const item = group.items.find((entry) => entry.href === pathname)
    if (item) {
      return { group: group.title, item }
    }
  }
  return null
}
