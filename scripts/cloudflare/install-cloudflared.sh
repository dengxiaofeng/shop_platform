#!/usr/bin/env bash
# 将 cloudflared 安装到仓库 tools/bin（Homebrew 不可用时的备选）
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
DEST="$ROOT/tools/bin/cloudflared"
VER="${CLOUDFLARED_VERSION:-2025.11.1}"

ARCH=$(uname -m)
case "$ARCH" in
  arm64) ASSET="cloudflared-darwin-arm64.tgz" ;;
  x86_64) ASSET="cloudflared-darwin-amd64.tgz" ;;
  *)
    echo "不支持的架构: $ARCH"
    exit 1
    ;;
esac

URL="https://github.com/cloudflare/cloudflared/releases/download/${VER}/${ASSET}"
mkdir -p "$ROOT/tools/bin"

echo "下载 $URL"
TMP="$(mktemp -t cloudflared.XXXXXX.tgz)"
trap 'rm -f "$TMP"' EXIT

if ! curl -fL --connect-timeout 30 --retry 3 -o "$TMP" "$URL"; then
  echo "GitHub 下载失败，可尝试在浏览器下载后解压到: $DEST"
  exit 1
fi

tar -xzf "$TMP" -C "$ROOT/tools/bin" cloudflared
chmod +x "$DEST"
"$DEST" --version