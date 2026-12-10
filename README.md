# 商城运营管理系统

内部多平台商品、库存和订单运营 ERP。产品说明见 [docs/PRD.md](docs/PRD.md)。

当前是可运行的工程基线：数据库结构、Flask API、登录和权限校验、后台信息架构。商品、订单、发布等业务接口已注册，但尚未实现，调用时返回 `501`。

## 目录

| 路径 | 内容 |
| --- | --- |
| `frontend` | Next.js 后台 |
| `backend` | Flask API、Celery Worker |
| `sql/init.sql` | MySQL 8.4 结构基线 |
| `docs/PRD.md` | 产品需求 |

## 本地启动

依赖：Node.js 20、Python 3.12、Docker。

```bash
docker compose up -d
```

这会启动 MySQL、Redis 和 MinIO。MySQL 首次启动时导入 `sql/init.sql`。对象存储桶名为 `shop-platform`。

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt   # 含 PyYAML，读 config.yml 必需
cp config.yml.example config.yml   # 修改 database 等连接信息
flask --app wsgi seed-admin
flask --app wsgi run --port 5001
```

若报 `No module named 'yaml'`，说明当前 Python 未装依赖。请在 `backend` 目录执行 `source .venv/bin/activate` 后重新 `pip install -r requirements-dev.txt`，或用 `.venv/bin/flask --app wsgi run --port 5001` 启动。

日常开发可在仓库根目录执行 `./scripts/dev-backend.sh`（固定 `--host 127.0.0.1 --port 5001`）。**前端若所有接口都 500**，多半是后端进程已退出；看 Next 终端是否有 `ECONNREFUSED 127.0.0.1:5001`，重新启动后端即可。

另开一个终端：

```bash
cd frontend
npm install
npm run dev
```

打开 <http://localhost:3001> 或 <http://127.0.0.1:3001>（`npm run dev` 默认端口 3001；Next 16 已在 `next.config.ts` 配置 `allowedDevOrigins` 以支持 127.0.0.1）。`localhost` 与 `127.0.0.1` 的登录态（localStorage）不共享，请固定用一种地址。本地初始账号是 `admin` / `Admin@123456`，登录后需要修改密码。这只用于本机，不要带到生产环境。

异步任务：

```bash
cd backend
source .venv/bin/activate
celery -A app.worker:celery worker --loglevel=info
```

## 接口约定

前缀 `/api/v1`。响应体包含 `code`、`message`、`data`、`request_id`。

- `GET /api/v1/health` 不需要登录。
- 登录、刷新、退出和修改密码已经可用。
- 其他业务接口需要登录，并按角色权限返回 `403`。
- 平台回调：95分 `POST /api/v1/webhooks/fen95`、微信小程序 `POST /api/v1/webhooks/wechat_mp`，按平台签名校验，未接入或验签失败返回 `401`，不会假装处理成功。
- 超级管理员的店铺范围是全部店铺。其他角色只看 `user_shop_scopes` 里的店铺，没有记录就没有任何店铺。

## 配置

后端使用 `backend/config.yml`（模板见 `config.yml.example`）。可通过环境变量 `SHOP_PLATFORM_CONFIG` 指定其他配置文件路径。

## 数据库

`sql/init.sql` 是结构基线。已有库不要重复导入。后续表结构变更用 Alembic 增量迁移：

```bash
cd backend
flask --app wsgi db migrate -m "describe the change"
flask --app wsgi db upgrade
```

空库不要只跑 `flask db upgrade`。先导入 `sql/init.sql`，再执行 `flask db stamp head`。
