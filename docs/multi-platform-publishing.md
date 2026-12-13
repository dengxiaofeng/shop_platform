# 多平台挂售设计

## 目标与边界

在一个工作台中选择自有商品，再选择一个或多个目标店铺。每个“商品 × 店铺”是独立刊登单元，拥有自己的售价、平台分类、状态、外部刊登 ID 和错误记录。只二、红布林、中古优品、会麦、ECO 导入的记录是商品数据来源，不自动代表自有库存或上架授权。

当前目标渠道取自系统 `platforms` 表：微信小程序、95分、eBay、红布林。四者当前都是人工模式，且没有任何已连接店铺。页面只提供选品、店铺与售价配置及条件核对；远端发布按钮在接口和授权接入前保持禁用。

## 操作流程

1. **选商品**：只列自有、未归档且可售商品。支持搜索和多选，显示图片、品牌、编号及图片缺失提示。
2. **选店铺**：按目标平台分组展示实际店铺及连接状态；未启用店铺不可选择。
3. **配置内容**：每个商品与店铺组合单独填写售价。标题默认使用商品名称。后续接入分类、品牌、成色、运费及市场规则映射。
4. **发布前校验**：检查商品状态、主图、售价、店铺授权、平台字段映射和重复刊登。按组合展示错误，不把部分成功显示为全部成功。
5. **提交与追踪**：平台接口接入后，为每个组合生成幂等发布任务。发布记录分别显示期望状态和最后确认的远端状态；远端状态未知时保持“待核对”。

## 关键规则

- 唯一刊登键为 `(account_id, sku_id)`；重复提交复用或更新草稿，不能无声创建重复刊登。
- 一个店铺失败不影响其他店铺；每个组合记录失败原因和重试次数。
- 下架、售出与库存变化由商品状态和远端状态分别驱动。不能仅因请求成功就把远端标记为已上架。
- 商品主图和售价必须存在；采集来的商品需先确认所有权和可售库存，才可进入上架范围。
- 账号密钥不出现在列表或前端响应中。平台授权、自动发布与分类映射在真实接口接入后开放。

## 当前实现状态

- 多平台挂售工作台、店铺状态页和发布记录页已读取真实数据库。
- 当前自有可售商品 2 件，其中有主图 0 件；已连接店铺 1 个（微信小程序「甄选商城小程序」）；发布记录 0 条。
- `POST /publishing/tasks` 与平台发布接口仍是占位实现。本阶段不创建远端刊登。

## 微信小程序开放接口（wechat_mp）

小程序商城（甄选商城后端）以 PAT 提供 `/api/v1/open/*` 接口，本系统作为调用方接入。

- 适配器：`backend/app/adapters/miniprogram/`，平台编码 `wechat_mp`，由 `app.adapters.get_adapter` 按编码取用
- 凭据优先级：店铺账号（`platform_accounts`，令牌加密存储，列表只显示掩码 `credentials_hint`）优先；未绑定店铺时回落到 `config.yml` 的全局 `miniprogram.token`
- 令牌权限点：`product.read`、`product.status`、`order.read`，只存服务端，不下发前端
- 绑定店铺：`flask --app wsgi miniprogram-bind-shop --token <pat_...>`，可选 `--shop-name`、`--external-shop-id`（默认 `main`）、`--base-url`（缺省读配置）、`--no-verify`；令牌也可通过环境变量 `MINIPROGRAM_TOKEN` 传入，避免留在 shell 历史
- 凭据加密：`app/common/credentials.py` 使用由 `SECRET_KEY` 派生的 Fernet 密钥；更换 `SECRET_KEY` 后旧凭据无法解密，需重新绑定
- 命令：`flask --app wsgi miniprogram-check`（连通性与权限自检，优先用店铺凭据）、`flask --app wsgi miniprogram-orders --since <游标> --limit 20`（订单只读预览）
- 路由：`GET /api/v1/platforms/miniprogram/health`（需 `menu.platforms` 权限，同步刷新店铺健康状态）
- 方法映射：`publish_product` → `POST /open/products/sync`（externalId 幂等，新建默认上架）；`unpublish_product` → `POST /open/products/delisting`；`publish_listing` → `POST /open/products/listing`（重新上架）；`update_stock` / `update_price` 复用 sync（`price` 由元换算成分，服务端要求整数分）；`get_product_status` → `GET /open/products?externalId=…`（用于挂售记录核对，`reviewStatus` pending→publishing、rejected→failed）；`get_orders` → `GET /open/orders`，响应 `serverTime` 作为下一轮 `updatedSince` 游标
- 订单同步：[order_sync.py](file:///Users/dengxiaofeng/FullDevelopment/AI/shop_platform/backend/app/services/order_sync.py) 按 `updatedSince` 增量拉取，按 `(account_id, external_order_id)` 幂等写入 `orders` / `order_items`；每次执行记录 `jobs(type=order_sync)` 与 `order_sync_logs`，单条失败不阻塞整批
- 同步触发：`POST /api/v1/orders/sync`（需 `menu.orders`，优先投递 Celery，队列 不可用时降级同步执行）；`flask --app wsgi miniprogram-sync-orders [--since] [--max-pages] [--account-id]`；默认定时任务「小程序订单同步」按 cron `*/5 * * * *` 触发（`celery -A app.worker beat` 与 `celery -A app.worker worker` 同时运行），可在「任务中心 → 定时任务」暂停、恢复或立即执行
- 订单映射：`pay→unpaid/unfulfilled`、`ship→paid/pending_shipment`、`recv→paid/shipped`、`done→paid/completed`、`cancel→cancelled/cancelled`；金额由分转元，买家昵称与手机号脱敏；退款申请同步为 `aftersale_status`
- **95分（fen95）**：`backend/app/adapters/fen95/`（`adapter.py` + `sign.py`，`/api_tob/*`）；绑定 `flask --app wsgi fen95-bind-shop`；健康检查 `GET /api/v1/platforms/fen95/health`；上架 `POST /publishing/tasks`（商品 `attributes.fen95_publish` 或请求 `fen95` 字段）；订单按已上架 `goods_sn` 调 `getOrderList`；`POST /api/v1/orders/sync` 传 `platform_code: fen95`
- **eBay（沙箱/生产）**：`backend/app/adapters/ebay/`（`open.py` OAuth/REST + `adapter.py` Inventory：`inventory_item` → `offer` → `publish`）；`config.yml` 或店铺 `config` 需配置 `category_id`、三个 `*_policy_id`、可选 `inventory_location`；商品图须 **公网 https**（`ebay.image_urls` 或 `attributes` 里的图片链接）。卖家 OAuth 完成后挂售会写 `platform_products.external_listing_id` = **offerId**；**下架** `POST /platform-products/unpublish` → `withdraw offer`（已下架则幂等成功）；**库存同步**由 [inventory.py](file:///Applications/FE/AI/shop_platform/backend/app/services/inventory.py) `push_sku_stock` 调 `bulk_update_price_quantity`，本地 `remote_stock` 未变则跳过。**订单同步**走 Fulfillment API `GET /sell/fulfillment/v1/order`（卖家 OAuth 须包含 `sell.fulfillment` 权限，旧授权需重新登录）；`POST /api/v1/orders/sync` 传 `platform_code: ebay`，或 `flask --app wsgi ebay-sync-orders`。
- **95分事件回调**：在 95 分开放平台配置回调 URL 为 `POST {公网}/api/v1/webhooks/fen95`（与开放 API 相同：URL 带 `token`/`timestamp`，Header `fen95-external-third-erp-name`、`fen95-external-third`，Body 为事件 JSON）。处理逻辑见 `backend/app/services/fen95_webhook.py`：验签；支持 `{event,data,timestamp}` 信封与平铺 JSON；**事件 17 `list[]` 按行拆分**，每行独立 `webhook_events`（`e17:order+goods_sn+状态+时间` 稳定哈希，或行内 `_requestId`）；19–21 使用 `e19`/`e20`/`e21` 前缀键；已成功/已忽略的重复推送跳过，**失败可重试**；售后推送写入 `orders.aftersale_status` 与 `order_refunds`（按 `order_number` upsert）。回调响应为 `{"status":0,"msg":"","data":{units,results}}`。
- **小程序事件回调**：在小程序后台「系统管理 → 开放接口」为 PAT 配置回调地址 `POST {公网}/api/v1/webhooks/wechat_mp`，订阅 `order.created` / `order.paid` / `order.cancelled` / `order.refunded` / `order.shipped` / `product.reviewed`；签名密钥（`whsec_…`）通过 `flask --app wsgi miniprogram-bind-webhook --secret <whsec_...>` 加密保存到店铺凭据（`--account-id` 指定店铺，`MINIPROGRAM_TOKEN` 重新绑定时会保留已存密钥）。请求头 `X-Webhook-Id` / `X-Webhook-Event` / `X-Webhook-Timestamp` / `X-Webhook-Signature`，签名 `sha256=HMAC_SHA256(secret, f"{timestamp}.{raw_body}")`；时间戳偏移默认 600 秒（`miniprogram.webhook_timestamp_skew`），`miniprogram.webhook_verify: false` 仅用于本地联调。处理逻辑见 [miniprogram_webhook.py](file:///Users/dengxiaofeng/FullDevelopment/AI/shop_platform/backend/app/services/miniprogram_webhook.py)：验签失败 `401`、时间戳超限 `401`、无启用店铺 `409`、处理失败 `500`（由小程序按 60s/5m/30m/2h/6h 退避重试）；按 `X-Webhook-Id` 幂等写入 `webhook_events`，已 `processed`/`ignored` 的重复投递直接跳过；订单事件按 `(account_id, external_order_id)` 幂等 upsert 且**乱序事件不回退状态**，`order.shipped` 补写 `order_shipments`，`order.refunded` upsert `order_refunds` 并推进 `aftersale_status`；`product.reviewed` 更新 `platform_products.remote_status`（approved→active，rejected→failed）。
- **小程序挂售载荷**：`build_wechat_mp_listing_payload`（`app/services/publishing.py`）把商品快照映射为开放接口字段：`externalId`/`skuCode`＝SKU 编码（幂等键）、`brandName`（**必填**，小程序按品牌名称匹配本店品牌，故商品必须先维护品牌）、`categoryLabel` 自由文本 + 适配器按 `/open/catalog/meta` 名称解析出的 `categoryId`（名称对不上时只下发 `categoryLabel`，不会阻断挂售；元数据缓存 5 分钟）、`price`（分）、`stock`（可售库存）、`status=listed`、`condition`（成色文本如「95新」「9.5成新」→ 0-10）、`cover`/`images`（COS 公网 https 地址，小程序侧下载转存，单件最多 20 张）、`material`/`size`/`defects`/`accessories`/`careNote`、`authenticated`
- **小程序下架 / 重新上架**：下架按 `externalId` 调 delisting（幂等，已下架返回 `changed=false`）；重新上架调 listing（审核未通过时远端返回失败原因）；状态变化写 `platform_product_logs` 并发站内消息
- **小程序挂售记录核对**：`POST /platform-products/reconcile` → `GET /open/products?externalId=`，把远端 `status`（listed/delisted/unlisted）与 `reviewStatus` 归一为 `remote_status`；`product.reviewed` 回调（approved→active、rejected→failed）会同步刷新

## 定时任务调度（参考 mars-admin）

- 表结构：`scheduled_jobs`（任务定义）与 `scheduled_job_logs`（执行日志），对应 mars-admin 的 `sys_job` / `sys_job_log`
- 调度机制：Celery beat 每 30 秒执行 `app.tasks.dispatch_scheduled_jobs`，扫描 `status=running` 且 `next_run_at <= now` 的任务，原子推进 `next_run_at` 后投递 `app.tasks.run_scheduled_job`
- 任务能力：cron 表达式（5 段，或 6 段秒在前，按 Asia/Shanghai 计算）、暂停/恢复、立即执行（不改变 cron 计划）、错过后补执行或跳过、禁止并发（上次未结束时记一条 `skipped` 日志）
- 调用目标注册在 [scheduler.py](file:///Users/dengxiaofeng/FullDevelopment/AI/shop_platform/backend/app/services/scheduler.py) 的 `TASK_REGISTRY`，订单同步含 `orders.sync_miniprogram`、`orders.sync_fen95`、`orders.sync_ebay`，另有 `system.ping`（系统心跳）；默认定时任务含「小程序订单同步」与「eBay 订单同步」
- 页面与接口：`/tasks` 定时任务、`/tasks/logs` 调度日志；`GET /api/v1/tasks/meta`、`/tasks/scheduled`、`POST /tasks/scheduled`、`PUT|DELETE /tasks/scheduled/<id>`、`POST /tasks/scheduled/<id>/status|run`、`GET /tasks/logs`
- 权限：查看需 `menu.tasks`；新增、编辑、删除、暂停恢复与立即执行需 `task.manage`（默认仅管理员角色拥有）
- 删除任务不删除历史日志，`scheduled_job_logs.scheduled_job_id` 置空并保留任务名快照
