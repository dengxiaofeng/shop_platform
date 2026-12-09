from app.adapters.base import PlatformAdapter, get_adapter, register_adapter
from app.adapters.fen95 import Fen95Adapter, Fen95OpenClient, Fen95OpenError
from app.adapters.miniprogram import MiniProgramAdapter, MiniProgramOpenClient, MiniProgramOpenError

register_adapter(MiniProgramAdapter.code, MiniProgramAdapter)
register_adapter(Fen95Adapter.code, Fen95Adapter)

__all__ = [
    "PlatformAdapter",
    "get_adapter",
    "register_adapter",
    "MiniProgramAdapter",
    "MiniProgramOpenClient",
    "MiniProgramOpenError",
    "Fen95Adapter",
    "Fen95OpenClient",
    "Fen95OpenError",
]
