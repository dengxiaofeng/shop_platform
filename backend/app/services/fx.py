"""汇率读取：跨境挂售（如 eBay 美元定价）的币种换算。"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from sqlalchemy import select

from app.extensions import db
from app.models.entities import ExchangeRate, SystemConfig

# 无任何汇率数据时的兜底汇率（1 USD = 7.2 CNY）
DEFAULT_USD_CNY_RATE = Decimal("7.2")


def _parse_rate(value: object) -> Decimal | None:
    try:
        rate = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return rate if rate > 0 else None


def usd_cny_rate() -> tuple[Decimal, str]:
    """返回 (1 USD 兑 CNY 汇率, 数据来源)。

    优先 exchange_rates 表中最新记录，其次系统配置 fx.usd_cny_rate，最后使用默认值。
    """
    row = db.session.scalar(
        select(ExchangeRate)
        .where(ExchangeRate.base_currency == "USD", ExchangeRate.quote_currency == "CNY")
        .order_by(ExchangeRate.effective_at.desc(), ExchangeRate.id.desc())
    )
    if row is not None:
        rate = _parse_rate(row.rate)
        if rate is not None:
            return rate, "exchange_rates"
    config_row = db.session.scalar(
        select(SystemConfig).where(SystemConfig.config_key == "fx.usd_cny_rate")
    )
    if config_row is not None:
        rate = _parse_rate(config_row.config_value)
        if rate is not None:
            return rate, "system_config"
    return DEFAULT_USD_CNY_RATE, "default"
