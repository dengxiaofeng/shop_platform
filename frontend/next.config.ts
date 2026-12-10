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
  },
  async rewrites() {
    return [
      {
        source: "/api/v1/:path*",
        destination: `${apiProxyTarget}/api/v1/:path*`,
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
