"""兼容旧 import 路径 app.adapters.ebay_open（eBay 模块已迁至 app.adapters.ebay）。"""

from app.adapters.ebay.open import EbayOpenClient, EbayOpenError

__all__ = ["EbayOpenClient", "EbayOpenError"]