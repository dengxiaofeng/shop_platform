"""平台适配器。未授权平台只返回明确失败，不伪装自动化成功。"""


class PlatformAdapter:
    code = "manual"

    def __init__(self, code: str | None = None):
        if code:
            self.code = code

    def _unsupported(self, action: str) -> dict:
        return {
            "success": False,
            "remote_status": "unknown",
            "platform_code": self.code,
            "message": f"{self.code} 未接入 {action}，当前为人工模式",
            "external_id": None,
            "request_id": None,
            "retryable": False,
        }

    def authorize(self, account):
        return self._unsupported("authorize")

    def refresh_token(self, account):
        return self._unsupported("refresh_token")

    def get_products(self, account, **kwargs):
        return self._unsupported("get_products")

    def publish_product(self, account, payload):
        return self._unsupported("publish_product")

    def unpublish_product(self, account, payload):
        return self._unsupported("unpublish_product")

    def update_product(self, account, payload):
        return self._unsupported("update_product")

    def update_stock(self, account, payload):
        return self._unsupported("update_stock")

    def update_price(self, account, payload):
        return self._unsupported("update_price")

    def get_orders(self, account, **kwargs):
        return self._unsupported("get_orders")

    def get_order_detail(self, account, external_order_id):
        return self._unsupported("get_order_detail")

    def get_product_status(self, account, external_listing_id):
        return self._unsupported("get_product_status")

    def ship_order(self, account, payload):
        return self._unsupported("ship_order")


_ADAPTERS: dict[str, type[PlatformAdapter]] = {}


def register_adapter(platform_code: str, adapter_cls: type[PlatformAdapter]) -> None:
    """登记平台适配器实现；未登记的平台回落到人工模式。"""
    _ADAPTERS[platform_code] = adapter_cls


def get_adapter(platform_code: str) -> PlatformAdapter:
    adapter_cls = _ADAPTERS.get(platform_code)
    return adapter_cls() if adapter_cls else PlatformAdapter(platform_code)
