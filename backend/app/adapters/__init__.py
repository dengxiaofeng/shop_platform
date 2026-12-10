from app.adapters.base import PlatformAdapter, get_adapter, register_adapter
from app.adapters.ebay import EbayAdapter, EbayOpenClient, EbayOpenError
from app.adapters.fen95 import Fen95Adapter, Fen95OpenClient, Fen95OpenError
from app.adapters.manual import HongbulinAdapter
from app.adapters.miniprogram import MiniProgramAdapter, MiniProgramOpenClient, MiniProgramOpenError

register_adapter(MiniProgramAdapter.code, MiniProgramAdapter)
register_adapter(Fen95Adapter.code, Fen95Adapter)
register_adapter(EbayAdapter.code, EbayAdapter)
register_adapter(HongbulinAdapter.code, HongbulinAdapter)

__all__ = [
    "PlatformAdapter",
    "get_adapter",
    "register_adapter",
    "EbayAdapter",
    "EbayOpenClient",
    "EbayOpenError",
    "MiniProgramAdapter",
    "MiniProgramOpenClient",
    "MiniProgramOpenError",
    "Fen95Adapter",
    "Fen95OpenClient",
    "Fen95OpenError",
    "HongbulinAdapter",
]
