import type { NextConfig } from "next";

// 与 backend/config.yml 中小程序 base_url 默认端口一致；可用 API_PROXY_TARGET 覆盖
const apiProxyTarget = process.env.API_PROXY_TARGET ?? "http://127.0.0.1:5001";

const nextConfig: NextConfig = {
  cacheComponents: true,
  partialPrefetching: true,
  // Next 16 默认只允许 localhost 拉取 dev/HMR；用 127.0.0.1 或局域网 IP 打开时需声明
  allowedDevOrigins: ["127.0.0.1", "localhost"],
  // 商品识别会等模型返回，单次最长约 45 秒，失败时还会重试一次。
  experimental: {
    proxyTimeout: 120_000,
    // 采购/商品提交为 multipart（主图 + 最多 11 张细节图，单张可达 10MB，见 backend MAX_IMAGE_BYTES）。
    // 默认 10MB 会把请求体截断，后端等不到剩余数据导致接口永久 pending，这里放宽到 64MB。
    proxyClientMaxBodySize: "64mb",
  },
  async rewrites() {
    return [
      {
        source: "/api/v1/:path*",
        destination: `${apiProxyTarget}/api/v1/:path*`,
      },
      // 本地存储的商品图（生产由 nginx /media/ 直连后端，本地 dev 由 Next 代传保持同源）
      {
        source: "/media/:path*",
        destination: `${apiProxyTarget}/media/:path*`,
      },
    ];
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
