# AI 多平台商城运营管理系统（Mall ERP）产品需求文档

| 项目 | 内容 |
| --- | --- |
| 版本 | V1.1 |
| 日期 | 2026-12-08 |
| 状态 | 待评审 |
| 前端 | Next.js + TypeScript + shadcn-admin 风格 + shadcn/ui |
| 后端 | Python + Flask |
| 主数据库 | MySQL 8.4 LTS（InnoDB） |
| 适用对象 | 产品、UI、前后端、测试、运维人员 |
| 版本变更 | 主数据库统一改为 MySQL；图片向量检索独立于关系数据库 |

## 1. 项目概述

### 1.1 背景与定位

面向二手奢侈品、潮流商品及其他电商商品的内部多平台运营 ERP。解决重复录入、商品图片整理、平台字段不一致、上下架分散、订单库存不同步、单件商品超卖、运营数据分散等问题。系统不直接承担消费者商城前台建设。

### 1.2 产品目标

建立统一商品库、统一库存、统一订单中心和统一发布任务体系，实现图片识别、链接采集、人工审核、商品入库、多平台销售、订单同步、库存联动和自动下架的完整闭环。

### 1.3 范围和前提

| 平台 | 目标能力 | 前提 |
| --- | --- | --- |
| 微信小程序 | 商品发布、上下架、订单及库存 | 暂按自有商城设计，需确认现有商城接口 |
| 95分 | 商品发布、上下架、订单同步 | 商家授权及实际开放能力 |
| eBay | 商品发布、撤销、库存、订单 | 开发者账号、卖家授权、市场及业务政策 |
| 红布林 | 商品发布、上下架、订单同步 | 商家合作接口及授权待确认 |

未开通接口的平台只提供人工操作、任务记录和状态核对，不伪造自动化成功。第一版按单企业、多店铺、单件或多件 SKU 库存设计；多租户 SaaS、消费者小程序前台、支付网关建设、专业鉴定不在当前范围内。

## 2. 用户与权限

| 角色 | 权限 |
| --- | --- |
| 超级管理员 | 全部模块、员工、角色、授权及配置 |
| 商品运营 | 新增、编辑、图片识别、采集、审核申请、商品库 |
| 商品审核员 | 审核、驳回、确认关键字段 |
| 平台运营 | 授权店铺范围内发布、上下架、同步、重试 |
| 订单人员 | 订单查询、发货、售后、订单导出 |
| 仓库人员 | 入库、出库、盘点、库存调整 |
| 数据分析人员 | 授权报表查询及导出 |

RBAC 包含菜单、按钮、API、店铺和数据范围权限。服务端必须独立校验权限，隐藏按钮不等于权限控制。成本价、售价批改、全店下架、退款、库存调整、授权及导出单独授权和审计。默认最小权限，可配置创建者与审核者分离。

## 3. 系统架构

- 前端：Next.js App Router、TypeScript、Tailwind CSS、shadcn/ui，采用 shadcn-admin 的后台信息架构与交互风格（Next.js 实现，不直接依赖其他路由框架的模板）。
- 状态与表单：TanStack Query、Zustand、React Hook Form、Zod。
- 后端：Flask 应用工厂及 Blueprint、SQLAlchemy 2、Alembic、PyMySQL、REST API。
- 数据库：MySQL 8.4 LTS，InnoDB、utf8mb4、事务和行锁。
- Redis：缓存、限流、任务消息代理；不作为商品库存事实来源。
- Celery / Celery Beat：异步识别、采集、发布、订单同步、重试及定时任务。
- MinIO / S3：原图、缩略图、识别图片、导入导出附件。
- AI：可配置多模态视觉模型、PaddleOCR、OpenCLIP。
- 向量检索：第一版模型向量保存于 MySQL BLOB，使用独立 Python 检索服务进行余弦相似度匹配；数据规模增长后可接入 Qdrant 或 FAISS 索引。索引可由 MySQL 元数据和向量重建，不强依赖 MySQL 原生向量能力。
- 部署：Docker Compose、Nginx、独立 Web/API/Worker/Beat 容器，生产环境可采用托管 MySQL 及对象存储。

```mermaid
flowchart TD
  UI[Next.js 后台] --> API[Flask API]
  API --> DB[(MySQL)]
  API --> MQ[(Redis)]
  API --> STORE[对象存储]
  MQ --> WORK[Celery Worker]
  WORK --> AI[视觉模型与 OCR]
  WORK --> VEC[图像检索服务]
  WORK --> AD[平台适配器]
  AD --> WX[小程序与95分]
  AD --> EB[eBay 与红布林]
  WORK --> DB
```

## 4. 功能需求

优先级：P0 必须交付；P1 增强能力；P2 后续扩展。第三方实际调用以授权为上线门槛。

### 4.1 工作台（P0）

- 指标：商品总数、可售商品、待审核商品、已售商品、在售平台商品、今日订单、实付金额、待发货、退款、失败任务。
- 图表：订单及销售趋势、平台上架分布、平台销售占比、任务成功率。
- 支持日期及店铺筛选，指标可下钻到对应列表。
- 多币种分别展示，汇总人民币销售额必须有汇率来源与时间；退款单列，禁止直接混加币种。
- 数据更新时间可见，异常告警可定位商品及任务。

### 4.2 商品中心（P0）

**商品列表：** 主图、商品编号、标题、品牌、分类、型号、成色、成本价（有权限）、参考售价、SKU、可售库存、审核状态、各平台状态、创建时间及操作。支持关键字、分类、品牌、状态、平台、店铺、时间筛选、排序、分页与跨页批选。

**新增方式：** 手工创建、AI 图片识别、商品链接采集、Excel 导入。

**商品字段：**

| 字段 | 要求 |
| --- | --- |
| 商品编号 | 系统生成唯一编码，不可重复 |
| 标题、分类 | 提交审核必填 |
| 品牌、系列、货号、型号 | 支持未知，按分类配置必填 |
| 颜色、材质、规格、成色、瑕疵 | 可配置属性，需人工确认 |
| 图片 | 主图、详情图、标签、瑕疵图；至少一张合格图才能发布 |
| 成本价、参考价 | 非负金额，销售价发布时须符合平台规则 |
| SKU、库存 | SKU 唯一；库存非负整数 |
| 描述、附件、来源 | 可记录采购及采集来源 |

商品详情包括基础资料、图片、SKU、价格、库存、关联店铺、订单、审核和操作日志。允许批量改价、分类修改、导入导出、发布、下架及归档；批量操作提供影响范围预览与结果下载。

Excel 使用模板，逐行校验、预览后导入，失败行注明原因，重复 SKU 不自动覆盖；更新模式须显式选择。商品归档前确认无在售刊登、未完成履约，禁止物理删除历史关联数据。

### 4.3 商品审核（P0）

草稿 → 待审核 → 已通过 / 驳回 → 重新提交。审核员可查看原图片、AI 建议、采集来源和修改差异；记录审核人、时间、意见、版本。审核通过才可发布；关键资料修改后重新审核，已在售刊登进入待同步状态，不自动覆盖远端。商品生命周期与审核状态、平台状态分别维护。

### 4.4 AI 图片识别商品录入（P0）

#### 输入与交互

支持 JPG/JPEG/PNG/WebP，单商品多图、拖拽、预览、排序、删除、压缩。初始限制每组 1–20 张、单张 10 MB，可由配置调整。批量识别按商品组提交，禁止默认把所有照片合为一件商品。上传后保留原图及缩略图，校验真实文件格式和访问权限。

#### 识别字段

- 基础：品牌、标题建议、分类、系列、型号。
- 外观：颜色、材质、款式、图案、可见尺寸及外观特征。
- 成色：可见磨损、划痕、污渍、配件、包装与成色建议。
- OCR：标签文本、货号、可见序列号、条形码。
- 辅助：图片质量、模糊或重复提醒、相似商品、字段来源与不确定性。

#### 流程

上传图片 → 创建任务 → 视觉模型分析、OCR、图像向量生成 → 相似商品检测 → 结构化字段合并 → 人工审核修正 → 创建商品草稿 → 商品审核入库。

识别页左侧为图片，中央展示字段建议及证据图片，右侧为可编辑商品表单。允许复制建议、逐字段接受、重新识别、人工录入、关联已有商品或确认新建。识别结果禁止直接发布。尺寸、材质、成色等无法判断时填空或待确认，不编造型号、序列号和真伪。

```json
{
  "fields": {
    "brand": {"value": "示例品牌", "confidence": 0.86, "source": "vision", "review_required": true},
    "model_number": {"value": null, "confidence": null, "source": "ocr", "review_required": true}
  },
  "defects": [],
  "image_quality": "good",
  "similar_products": [],
  "review_required": true
}
```

置信度仅为模型估计，不是校准概率；无置信度时显示未知。人工修正不能覆盖原始识别记录，保存模型版本、提示词版本、输入、输出、耗时、费用、错误和审核记录。通过样本集校准相似度及字段准确率；相似商品只能提示，不自动合并。普通图片识别不承担奢侈品真伪鉴定。

失败时保留图片和表单，支持重新识别或人工录入；模型调用设置超时、限额、重试和成本告警。

### 4.5 商品采集（P0）

- 来源：单 URL、批量 URL、Excel 链接、官方 API、授权数据源。
- 字段：标题、品牌、分类、货号、规格、SKU、描述、价格、币种、图片、来源链接及采集时间。
- 流程：验证链接及授权 → 来源识别 → 创建任务 → 采集适配器 → 字段清洗 → 图片存储 → 去重提示 → 人工审核 → 创建商品。
- 采集任务列表：来源、URL、操作人、进度、状态、失败原因、时间、结果和重试。
- 使用来源平台与外部商品 ID、标准化 URL 辅助去重；保留历史快照。原始价格仅供参考，不自动作为本店售价。
- 限制授权域名、协议及重定向；阻止访问内网、环回和云元数据地址；设置下载大小、超时及频率上限。禁止默认绕过验证码、登录或平台访问限制。

### 4.6 平台及店铺管理（P0）

每个平台可绑定多个店铺，每个店铺独立配置授权、市场、币种、分类映射、品牌映射、成色映射、价格规则、标题模板、图片规则和库存策略。展示授权有效期、最后同步时间、能力开关及健康状态。

店铺状态：enabled、disabled、expired、error。停用店铺仅禁止新增发布和非必要写入，不等于远端商品已经下架；仍可执行必要的下架和订单同步。提供**整店商品批量下架**：按店铺筛选当前在售商品，预览数量、二次确认、创建任务、逐条执行及核对；完成后显示失败及未知状态，绝不虚报全店下架成功。关闭第三方店铺本身不在当前范围。

授权采用平台允许的 OAuth 或商家凭证；Token 加密、脱敏、自动刷新及过期告警。授权连接失败不影响其他店铺。

### 4.7 商品发布、上架与下架（P0）

发布向导：选择商品/SKU → 选择平台和店铺 → 填写差异化标题、价格、币种、库存、分类、图片、描述及必填字段 → 校验 → 预览 → 确认 → 异步任务 → 远端状态核对。

支持单品单店、单品多店、多品多店批量发布及下架；P1 支持定时、批量改价和模板批量配置。上架前检查审核、库存、图片、授权、字段映射、店铺能力、目标市场及价格；不合格条目单独提示。操作可按商品 × 店铺拆分，部分失败不影响其他项目。

平台状态独立于商品状态：draft、publishing、active、unpublishing、inactive、sold、failed、unknown。分别保存期望状态与最近确认远端状态。平台返回异步受理不等于实际在售；必须通过回调或轮询确认。超时或响应不明确时先核对再重试，避免重复刊登。

发布结果保存外部商品 ID、刊登 ID、SKU、请求编号、执行人、开始/结束时间、错误类别、重试次数。单一店铺同一 SKU 操作串行化，幂等键防重复提交；远端支持幂等时复用同一键。下架期间若售出仍正常接收订单。库存为零时自动阻止再次上架。

### 4.8 订单中心（P0）

列表字段：内部订单号、平台订单号、平台、店铺、买家脱敏信息、SKU、商品、数量、金额、币种、付款、履约、退款状态、创建时间。支持搜索、筛选、分页、详情、导出、手动同步、物流记录及平台授权范围内发货/退款。

支付状态：unpaid、paid、partially_refunded、refunded、cancelled。
履约状态：unfulfilled、pending_shipment、shipped、completed、cancelled、inventory_conflict。
售后状态独立维护，支持部分退款和退货。取消或退款不自动视为可售库存恢复。

同步支持 Webhook 验签及去重、定时增量拉取、手工区间补拉、分页游标及断点恢复。以店铺与外部订单 ID 唯一标识订单，订单行保留外部行 ID 和商品成交快照；乱序事件不回退状态。无法匹配商品的订单进入人工映射队列。记录履约请求、物流及退款历史。

### 4.9 库存中心（P0）

库存以 SKU 为最小单元，支持单件商品、多件商品、仓库、可售、锁定及已出库数量。提供入库、出库、盘点、调整、预警、流水和平台同步。

库存公式：可售库存 = 实物在库数量 - 已锁定数量；锁定不得超过实物库存。支付确认锁定库存；发货出库时扣除实物库存并释放相应锁定，不重复扣减可售量。未出库取消可释放锁定，已出库退货须验收后入库。

#### 跨平台售出自动下架

```mermaid
flowchart TD
  A[平台付款事件] --> B[验签与订单去重]
  B --> C[MySQL 事务锁定 SKU]
  C --> D{可售库存充足?}
  D -->|否| E[库存冲突与人工告警]
  D -->|是| F[锁定库存与写入发件箱]
  F --> G{可售库存为零?}
  G -->|是| H[其他店铺下架任务]
  G -->|否| I[同步剩余库存]
  H --> J[远端状态核对及失败重试]
  I --> J
```

同一订单行幂等锁定，MySQL InnoDB 行锁通过 SKU 索引定位，按固定顺序锁定多个 SKU 以减少死锁。订单、库存锁、库存流水、事务发件箱同事务提交，提交后分发 Celery。重复支付通知不二次扣减；并发售出由最先成功锁定者获得正常履约资格，其他订单进入冲突处理。远端订单及下架存在时差，不能承诺绝对零超卖，需通过安全库存、核对、失败告警及人工处置降低风险。

### 4.10 任务中心（P0）

任务类型：识别、采集、发布、下架、状态核对、订单同步、库存同步、价格同步、批量导入导出。

状态：queued、running、retrying、succeeded、partially_succeeded、failed、cancelled、needs_review。父任务聚合子任务进度，展示总量、已处理、成功、失败、未知、开始及完成时间。支持搜索、重试失败项、查看脱敏日志、下载结果、取消未开始项；取消运行中任务不保证撤回远端已发生操作。

网络错误按指数退避和抖动重试，遵守平台限流；参数错误不盲目重试；授权失效暂停并提醒。任务运行超时进入核查；使用稳定业务幂等键和数据库状态防重复执行。Worker 崩溃可恢复，定期扫描未投递的发件箱。

### 4.11 系统管理（P0）

员工新增、编辑、禁用、密码重置、角色分配、数据与店铺范围；角色和权限管理；操作审计；模型、OCR、图片、平台、任务、通知参数配置。关键日志不可由普通管理员修改。通知支持站内消息（P0），邮件/企业微信（P1）。提醒包括授权到期、识别失败、发布失败、库存冲突、下架未确认、低库存。

## 5. 页面及交互

| 一级菜单 | 二级页面 |
| --- | --- |
| 工作台 | 数据概览 |
| 商品中心 | 全部商品、新增商品、采购管理、供应商、商品分类、品牌、商品审核、归档商品 |
| AI 与采集 | 图片识别、识别记录、链接采集、采集记录、Excel 导入 |
| 发布中心 | 发布向导、批量上架、批量下架、整店下架、发布记录 |
| 平台管理 | 店铺账号、小程序、95分、eBay、红布林、字段映射、授权配置 |
| 订单中心 | 全部订单、待付款、待发货、已发货、已完成、售后、库存冲突 |
| 库存管理 | 库存总览、库存调整、流水、盘点、预警 |
| 任务中心 | 全部任务、识别、采集、发布、下架、同步、失败任务 |
| 系统管理 | 员工、角色、权限、日志、设置、通知 |

统一侧边栏、面包屑、搜索、分页、过滤器、表格列配置、图片预览，全局通知、加载/空态/错误态。不可逆操作展示目标数量和影响范围；长任务后台运行，页面刷新后仍可查询。默认简体中文、Asia/Shanghai 展示时间，支持国际币种和 UTF-8 多语言标题。

## 6. MySQL 数据库设计

### 6.1 设计规范

- MySQL 8.4 LTS / InnoDB；字符集 utf8mb4，普通文本采用 utf8mb4_0900_ai_ci；SKU、外部 ID、幂等键使用区分大小写的二进制排序规则。
- 主键 BIGINT UNSIGNED AUTO_INCREMENT；外键类型一致；金额 DECIMAL(18,4)，币种 CHAR(3)，不使用浮点表示货币。
- DATETIME(6) 保存 UTC 时间，前端转换时区；业务状态使用 VARCHAR + 应用枚举和数据库 CHECK 约束。
- JSON 保存平台差异字段、识别结果和快照；常用筛选字段独立建列，必要时使用生成列索引。
- 软删除通过 archived_at / deleted_at 表达，历史订单和库存流水禁止级联删除。
- 使用迁移版本管理结构变更；备份及恢复演练；生产环境连接池、慢查询监控、最小权限账号。
- 图片主体保存在对象存储；MySQL 保存对象键、哈希、尺寸、顺序及关联。图像 embedding 使用 BLOB 加模型版本、维度与格式，索引由独立检索服务维护。

### 6.2 业务表及关键约束

| 表 | 核心字段与约束 |
| --- | --- |
| users | username UNIQUE、password_hash、status |
| roles / permissions | code UNIQUE、name |
| user_roles / role_permissions | 联合主键、外键 |
| user_shop_scopes | user_id、platform_account_id 联合唯一 |
| product_categories | parent_id、name、sort、status |
| product_brands | name、normalized_name UNIQUE |
| products | product_no UNIQUE、title、brand_id、category_id、review_status、lifecycle_status、description、version、archived_at |
| product_skus | sku_code UNIQUE、product_id、attributes JSON、cost_price、sale_price、currency |
| product_images | product_id、object_key、sha256、sort_order、is_primary |
| product_reviews | product_id、product_version、reviewer_id、decision、reason |
| ai_recognition_tasks | status、provider、model_version、input_hash、created_by、error |
| ai_recognition_images | task_id、object_key、sha256 |
| ai_recognition_results | task_id、raw_result JSON、normalized_result JSON、cost、latency_ms |
| ai_recognition_fields | result_id、field_code、suggested_value JSON、confidence、source、confirmed_value JSON、reviewer_id |
| product_image_embeddings | image_id、model_version、dimension、embedding BLOB；image_id + model_version 唯一 |
| collection_sources | code UNIQUE、allowed_domains JSON、enabled |
| collection_tasks | source_id、url、status、created_by、error |
| collection_results | task_id、external_product_id、raw_data JSON、normalized_data JSON、confirmed_product_id |
| collection_images | result_id、object_key、source_url |
| platforms | code UNIQUE、name、capabilities JSON |
| platform_accounts | platform_id、external_shop_id、shop_name、status、currency、market、授权加密数据；平台与外部店铺联合唯一 |
| platform_category_mappings / platform_field_mappings | account_id、local_key、remote_key、mapping_rule JSON |
| platform_products | sku_id、account_id、external_listing_id、desired_status、remote_status、price、currency、remote_stock、last_synced_at；账号和 SKU 联合唯一 |
| platform_product_logs | platform_product_id、action、request_id、result、error |
| orders | account_id、external_order_id、order_no UNIQUE、支付/履约/售后状态、金额、币种；账号与外部订单联合唯一 |
| order_items | order_id、external_line_id、sku_id、quantity、unit_price、snapshot JSON；订单与外部行联合唯一 |
| order_shipments / order_refunds | order_id、external_reference、状态及历史 |
| order_sync_logs | account_id、cursor、status、error |
| warehouses | code UNIQUE、name、status |
| inventories | sku_id、warehouse_id、on_hand、reserved、version；SKU 与仓库联合唯一 |
| inventory_locks | order_item_id、inventory_id、qty、status；订单行与库存联合唯一 |
| inventory_logs | inventory_id、event_key UNIQUE、type、qty、before/after、operator_id |
| jobs | type、status、idempotency_key UNIQUE、created_by、scheduled_at、progress |
| job_items | job_id、target_id、account_id、status、attempts、error、next_retry_at |
| task_execution_logs | job_item_id、request_id、attempt、result、error |
| webhook_events | account_id、external_event_id、payload JSON、status；账号与事件联合唯一 |
| outbox_events | event_key UNIQUE、event_type、payload JSON、status、next_attempt_at |
| operation_logs | actor_id、action、object_type、object_id、changes JSON、ip、result |
| system_configs | config_key UNIQUE、value JSON、updated_by |
| notification_records | recipient_id、level、type、read_at、payload JSON |

统一 jobs/job_items 管理发布、下架、采集和同步执行；各业务任务表保存专业数据，避免为每种动作重复设计调度机制。

### 6.3 核心 DDL 示例（非全量迁移）

```sql
CREATE TABLE products (
  id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  product_no VARCHAR(64) COLLATE utf8mb4_bin NOT NULL UNIQUE,
  title VARCHAR(255) NOT NULL,
  review_status VARCHAR(32) NOT NULL DEFAULT 'draft',
  lifecycle_status VARCHAR(32) NOT NULL DEFAULT 'available',
  description TEXT,
  attributes JSON,
  version INT UNSIGNED NOT NULL DEFAULT 1,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
    ON UPDATE CURRENT_TIMESTAMP(6),
  archived_at DATETIME(6),
  INDEX idx_product_review (review_status, created_at, id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE product_skus (
  id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  product_id BIGINT UNSIGNED NOT NULL,
  sku_code VARCHAR(64) COLLATE utf8mb4_bin NOT NULL UNIQUE,
  cost_price DECIMAL(18,4) NOT NULL DEFAULT 0,
  sale_price DECIMAL(18,4) NOT NULL DEFAULT 0,
  currency CHAR(3) NOT NULL DEFAULT 'CNY',
  attributes JSON,
  CONSTRAINT fk_sku_product FOREIGN KEY (product_id) REFERENCES products(id),
  CHECK (cost_price >= 0 AND sale_price >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE inventories (
  id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  sku_id BIGINT UNSIGNED NOT NULL,
  warehouse_id BIGINT UNSIGNED NOT NULL,
  on_hand INT UNSIGNED NOT NULL DEFAULT 0,
  reserved INT UNSIGNED NOT NULL DEFAULT 0,
  version INT UNSIGNED NOT NULL DEFAULT 0,
  UNIQUE KEY uq_sku_warehouse (sku_id, warehouse_id),
  CONSTRAINT fk_inventory_sku FOREIGN KEY (sku_id) REFERENCES product_skus(id),
  CHECK (reserved <= on_hand)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
```

完整迁移需补充其余关联字段、仓库外键及业务约束。索引重点：商品状态及创建时间、账号/刊登 ID、订单状态及支付时间、任务状态及重试时间、库存唯一键。库存操作事务内使用 SELECT ... FOR UPDATE 或带库存条件的 UPDATE，检查影响行数。

## 7. API 需求

统一前缀 /api/v1。JSON 结构包含 code、message、data、request_id；列表 data 包含 items、page、page_size、total。异步任务返回 HTTP 202 与 job_id。未认证 401、无权限 403、校验 422、冲突 409、限流 429。写接口支持幂等请求头；编辑使用版本号防止并发覆盖。平台回调使用独立认证和签名校验。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | /auth/login, /auth/logout, /auth/refresh | 登录、退出、刷新 |
| GET | /auth/profile | 用户权限 |
| GET/POST | /products | 查询、新建 |
| GET/PUT/DELETE | /products/{id} | 详情、编辑、归档 |
| POST | /products/batch-import, /products/batch-update, /products/batch-delete | 批量处理 |
| GET | /products/export | 导出 |
| GET/POST | /categories, /brands | 分类品牌 |
| POST | /products/{id}/submit-review, /products/{id}/review | 审核 |
| POST | /files/uploads | 图片上传授权或上传 |
| POST | /ai/product-recognition | 创建识别任务 |
| GET | /ai/tasks, /ai/tasks/{id}, /ai/results/{id} | 查询识别 |
| PUT | /ai/results/{id} | 修改建议 |
| POST | /ai/results/{id}/confirm, /ai/results/{id}/retry | 确认入库、重试 |
| POST | /ai/product-match | 相似检索 |
| GET/POST | /collection/tasks | 查询及创建采集 |
| GET | /collection/tasks/{id} | 详情 |
| POST | /collection/tasks/{id}/retry, /collection/results/{id}/confirm | 重试及确认 |
| GET | /platforms | 平台能力 |
| GET/POST | /platforms/accounts | 店铺账号 |
| PUT/DELETE | /platforms/accounts/{id} | 编辑、停用 |
| POST | /platforms/accounts/{id}/authorize, /platforms/accounts/{id}/refresh | 授权 |
| POST | /platforms/accounts/{id}/batch-unpublish | 整店下架 |
| GET/PUT | /platforms/accounts/{id}/mappings | 字段映射 |
| POST | /publishing/validate, /publishing/tasks | 校验及发布 |
| GET | /publishing/tasks, /publishing/tasks/{id} | 发布记录 |
| GET | /platform-products, /platform-products/{id} | 刊登查询 |
| POST | /platform-products/publish, /platform-products/unpublish | 单品上下架 |
| POST | /platform-products/batch-publish, /platform-products/batch-unpublish | 批量上下架 |
| POST | /platform-products/reconcile | 状态核对 |
| GET | /orders, /orders/{id} | 订单 |
| POST | /orders/sync, /orders/{id}/ship, /orders/{id}/refund | 同步、履约、售后 |
| POST | /webhooks/{platform} | 平台回调 |
| GET | /inventory, /inventory/logs | 库存及流水 |
| POST | /inventory/adjust, /inventory/sync, /inventory/stocktake | 调整、同步、盘点 |
| GET | /tasks, /tasks/{id} | 任务查询 |
| POST | /tasks/{id}/retry, /tasks/{id}/cancel | 失败重试、取消 |
| GET | /dashboard/summary, /dashboard/trends | 报表 |
| GET/POST | /users, /roles | 用户角色 |
| GET | /permissions, /operation-logs | 权限及审计 |
| GET/PUT | /settings | 系统配置 |
| GET | /notifications | 通知 |

### 平台适配器

统一接口：authorize、refresh_token、get_products、publish_product、unpublish_product、update_product、update_stock、update_price、get_orders、get_order_detail、get_product_status、ship_order。按平台能力声明可用接口，不支持能力返回明确错误。请求结果包含 success、remote_status、platform_code、message、external_id、request_id、retryable；平台原始响应脱敏保留。按账号和接口实现限流，平台字段映射和状态转换不得侵入商品核心服务。

## 8. 非功能需求

- 性能初始目标：10 万 SKU、100 万订单及 20 个同时在线运营用户下，常规 API P95 ≤ 1 秒（不含第三方调用）；页面分页默认 20 条，最多 100 条；验收基于约定环境和压测。
- 大批量任务初期限额 1000 个 SKU/批，可配置；异步处理，不阻塞 HTTP 请求；平台调用依照限流策略。
- 安全：HTTPS、密码安全哈希、短期登录凭证、Cookie 场景 CSRF 防护、XSS/SQL 注入防护、文件验证、SSRF 防护、访问隔离、敏感数据脱敏、加密凭证、密钥不进入代码或前端。
- 稳定性：事务、幂等、任务恢复、超时、退避重试、外部调用熔断、状态核对、日志关联 request_id、数据库慢查询和连接池监控。
- 数据备份：每日全备与 binlog 增量恢复策略；初始目标 RPO 15 分钟、RTO 4 小时，需结合实际部署验证；对象存储版本或备份。
- 运维监控：队列积压、任务失败率、订单延迟、库存冲突、远端状态未知、API 错误率、AI 耗时与成本。
- 可扩展：新增平台通过适配器、能力配置和字段映射接入；新增图片模型不修改商品核心表结构。
- 隐私：限制订单个人信息访问和导出；配置数据留存时长；发送图片到第三方 AI 前确认处理授权。

## 9. 验收测试

| 编号 | 场景 | 验收结果 |
| --- | --- | --- |
| AC-01 | 新建/编辑/审核商品 | SKU 唯一，驳回可重提，未审核禁止发布 |
| AC-02 | 多图片 AI 识别 | 任务进度可查，字段及来源可修改，确认后仅建一次商品 |
| AC-03 | AI 模型故障/重复图片 | 保留图片、提示失败、可重试或人工录入 |
| AC-04 | 链接采集及非法 URL | 授权来源成功采集，禁止内网请求，失败可追踪 |
| AC-05 | Excel 导入 | 正确行可导入，错误行可下载，重复 SKU 不静默覆盖 |
| AC-06 | 多店铺批量发布 | 每个刊登独立记录，远端验证，部分失败可单独重试 |
| AC-07 | 单店、跨店和整店下架 | 影响范围正确，未知或失败状态不显示成功 |
| AC-08 | 店铺授权过期 | 暂停受影响任务、告警，其他店铺正常 |
| AC-09 | 重复及乱序订单事件 | 不重复创建订单或锁库存，不错误回退状态 |
| AC-10 | 两个平台同时购买单件商品 | 仅一单获取库存，另一单进入冲突处理 |
| AC-11 | 售出后跨平台下架 | 同事务保存库存和发件箱，任务可恢复并核对远端 |
| AC-12 | 取消/退款/退货 | 根据出库及验收状态释放锁或入库，不产生负库存 |
| AC-13 | Worker 崩溃、远端超时 | 任务恢复，不重复刊登，未知状态先核对 |
| AC-14 | RBAC 越权 | 无权限 API 返回 403，跨店数据隔离 |
| AC-15 | 金额及多币种报表 | 不丢失精度，不直接混加货币 |
| AC-16 | MySQL 迁移及恢复 | 空库可迁移，约束与索引生效，备份可恢复 |
| AC-17 | 性能和安全 | 满足约定压测及安全检查，无阻塞式第三方调用 |

真实平台验收须使用获授权的沙盒或测试商家环境；模拟适配器仅用于本地及 CI，不计为真实平台接入完成。

## 10. 开发计划与交付

| 阶段 | 内容 | 交付门槛 |
| --- | --- | --- |
| 1 | 基础工程、MySQL 迁移、认证、角色、商品/SKU/图片/审核 | 商品库可用 |
| 2 | AI 图片录入、OCR、相似检索、人工确认 | 图片到商品草稿闭环 |
| 3 | 链接采集、Excel 导入导出、任务中心 | 采集入库闭环 |
| 4 | 平台账号、适配器、字段映射、发布和整店下架 | 已授权平台真实联调 |
| 5 | 订单、库存、事务发件箱、自动下架及冲突处理 | 订单库存联动验收 |
| 6 | 驾驶舱、报表、监控、压测及部署 | 生产上线评审 |

交付物：PRD、页面交互原型、UI 规范、Next.js 前端、Flask 后端、MySQL ER 图与完整迁移、OpenAPI 文档、AI/OCR/采集服务、平台适配器、Celery 服务、Docker 配置、测试与压测报告、部署及操作手册。

## 11. 风险与待确认

1. 95分和红布林实际商家 API、授权范围、限流及回调能力，需要业务方提供资料；eBay 需要开发者与卖家授权；小程序是否自有待确认。
2. 商品品类、成色分级、品牌字典、仓库数量、店铺规模、数据规模与角色分工需要评审。
3. 图片识别实际准确率需使用真实业务样本测量；不承诺自动鉴定真伪。
4. 目标 AI 模型、服务商、图片授权、费用预算、向量检索规模待确认；初版默认独立 Python 相似检索，规模扩大再切换专用索引。
5. 第三方平台异步通知及接口限制导致超卖和状态不一致风险，需要人工异常处理流程。
6. 整店下架指下架店铺内商品，并非注销、关闭平台商铺；如需商铺本身停业，另行确认其权限和接口。
7. 性能、备份与恢复指标为设计目标，需评审资源预算后通过测试确认。

## 12. 上线标准

P0 模块全部通过测试；关键订单库存并发测试通过；生产环境使用真实授权且完成平台联调；无高危权限或数据安全问题；备份恢复演练、失败任务告警和人工应急预案就绪。仍未取得授权的平台明确标为未接入或人工模式，不阻塞其他已验证平台上线。
