"""药房交代记录台账写回层。

真实出站协议在 :mod:`pharmcounsel.writeback.client`，失败恢复在
:mod:`pharmcounsel.writeback.retry`，写回前置门控与审计链在
:mod:`pharmcounsel.writeback.gating`。所有 HTTP 替身只在 tests/ 数据层出现。
"""

from __future__ import annotations

from .client import (
    WritebackAuthFailed,
    WritebackBadResponse,
    WritebackClient,
    WritebackItem,
    WritebackRequest,
    build_items,
)
from .gating import (
    blocking_items,
    check_writeback_gate,
    export_rows,
    void_and_refill,
)
from .retry import (
    MAX_ATTEMPTS,
    ManualReviewEntry,
    RetryOutcome,
    WritebackRetryer,
)

__all__ = [
    "WritebackAuthFailed",
    "WritebackBadResponse",
    "WritebackClient",
    "WritebackItem",
    "WritebackRequest",
    "build_items",
    "blocking_items",
    "check_writeback_gate",
    "export_rows",
    "void_and_refill",
    "MAX_ATTEMPTS",
    "ManualReviewEntry",
    "RetryOutcome",
    "WritebackRetryer",
]
