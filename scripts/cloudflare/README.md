# Cloudflare Tunnel 公网映射

用于将本机 **ERP API（5001）**、可选 **前端（3000）** 暴露到 HTTPS 公网，供 eBay OAuth 回调等外部服务访问。

## 方式一：Quick Tunnel（最快，无需自有域名）

适合沙箱联调，地址为随机 `*.trycloudflare.com`，重启后会变。

```bash
# 安装 cloudflared（任选其一）
brew install cloudflared
# 或（Homebrew 编译失败时）
./scripts/cloudflare/install-cloudflared.sh

# 映射后端 API → 公网（需先启动后端 :5001）
./scripts/cloudflare/start-quick-api.sh
```

脚本会优先使用 PATH 中的 `cloudflared`，否则使用 `tools/bin/cloudflared`。

**注意：** 短时间内多次创建 Quick Tunnel 可能触发 Cloudflare `429` 限流；若脚本报错，等待一段时间再试，或改用下方「命名隧道」。若 `.cloudflare-api-url.txt` 中的地址仍能通过健康检查，脚本会直接复用、不会重建。

脚本会把公网地址写入仓库根目录 `.cloudflare-api-url.txt`，并提示你在 `backend/config.yml` 中配置：

```yaml
cloudflare_tunnel:
  public_api_url: https://xxxx.trycloudflare.com

ebay:
  oauth_success_redirect: http://localhost:3000/platforms   # 或再开一个前端 quick tunnel 的 https 地址
```

**eBay Developer → RuName → Auth accepted URL：**

```text
https://xxxx.trycloudflare.com/api/v1/platforms/ebay/oauth/callback
```

保持 `cloudflared` 进程运行；关闭终端隧道即失效。

## 方式二：命名隧道 + 自有域名（稳定）

需 Cloudflare 账号且域名已接入 Cloudflare。

```bash
cloudflared tunnel login
cloudflared tunnel create shop-platform-dev
cp scripts/cloudflare/config.example.yml ~/.cloudflared/shop-platform.yml
# 编辑 hostname、credentials-file 路径

cloudflared tunnel route dns shop-platform-dev erp-api.yourdomain.com
cloudflared tunnel --config ~/.cloudflared/shop-platform.yml run shop-platform-dev
```

`config.yml` 示例见 `scripts/cloudflare/config.example.yml`。

## 方式三：localhost.run SSH 隧道（Cloudflare Quick Tunnel 限流时的替代）

Cloudflare Quick Tunnel 触发 `429`（按出口 IP 限流，切换代理节点也可能无效）时，可用免账号的 SSH 反向隧道：

```bash
# 需先启动后端 :5001；ssh -n 防止后台进程被 SIGTTIN 挂起
nohup ssh -T -n -o StrictHostKeyChecking=accept-new -o ServerAliveInterval=30 \
  -o ExitOnForwardFailure=yes -R 80:localhost:5001 nokey@localhost.run \
  > .lhr-tunnel.log 2>&1 &
echo $! > .lhr-tunnel.pid
grep -oE 'https://[a-z0-9]+\.app\.lhr\.life' .lhr-tunnel.log | head -1
```

- 域名形如 `https://xxxx.app.lhr.life`，写入 `backend/config.yml` 的 `cloudflare_tunnel.public_api_url` 后**重启后端**生效
- 免费版域名不定期轮换、SSH 断开会失效；进程状态 `SN` 为正常，`TN` 表示被信号挂起需重启
- 停止：`kill $(cat .lhr-tunnel.pid)`

## 验证

```bash
curl -s "$(cat .cloudflare-api-url.txt)/api/v1/health"
cd backend && flask --app wsgi ebay-check
# 或 GET /api/v1/platforms/ebay/oauth/setup
```