from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import quote_plus

import yaml

BACKEND_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG_PATH = BACKEND_ROOT / "config.yml"


def resolve_config_path() -> Path:
    override = os.getenv("SHOP_PLATFORM_CONFIG")
    if override:
        return Path(override).expanduser().resolve()
    return DEFAULT_CONFIG_PATH


def load_settings(path: Path | None = None) -> dict:
    config_path = path or resolve_config_path()
    if not config_path.is_file():
        example = BACKEND_ROOT / "config.yml.example"
        hint = f"请复制 {example.name} 为 config.yml 并修改配置"
        raise FileNotFoundError(f"未找到配置文件: {config_path}。{hint}")
    with config_path.open(encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    return data if isinstance(data, dict) else {}


def database_uri(settings: dict) -> str:
    database = settings.get("database") or {}
    if url := database.get("url"):
        return str(url)
    user = quote_plus(str(database.get("user", "root")))
    password = quote_plus(str(database.get("password", "")))
    host = database.get("host", "127.0.0.1")
    port = int(database.get("port", 3306))
    name = database.get("name", "shop_platform")
    charset = database.get("charset", "utf8mb4")
    return f"mysql+pymysql://{user}:{password}@{host}:{port}/{name}?charset={charset}"