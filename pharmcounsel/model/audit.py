"""模型调用的审计元数据与人工否决回写。

一次模型调用落一条 CallAudit：call_id / 模型名 / 输入哈希 / 耗时 /
HTTP 状态 / 人工否决标记六项必备，另附端点、重试次数、错误码等排障字段。
人工改判不改写原始调用事实，只在对应 call_id 上追加 override 子记录，
形成可核对的「模型说 → 人改」链。
"""

from __future__ import annotations

import hashlib
import json
import threading
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from .schemas import SOURCE_AI


def new_call_id() -> str:
    """生成一次调用的关联 id（UUID4 十六进制）。"""
    return uuid.uuid4().hex


def hash_request(payload: Any) -> str:
    """对请求体做规范化的 sha256：键排序 + 不转义中文，同输入必同哈希。"""
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class HumanOverride(BaseModel):
    """人工否决：改判人 + 模型/兜底原判 + 人改判 + 理由，只追加不覆盖原事实。"""

    reviewer: str
    original: Dict[str, Any] = Field(default_factory=dict)
    revised: Dict[str, Any] = Field(default_factory=dict)
    note: str = ""
    overridden_at: datetime = Field(default_factory=datetime.now)


class CallAudit(BaseModel):
    """一次模型调用的审计行。六项必备字段在类注释里点名。"""

    # 1. 调用关联 id；2. 模型名；3. 输入哈希；4. 耗时；5. HTTP 状态；6. 人工否决标记
    call_id: str
    operation: str = ""
    model_name: str = ""
    input_hash: str = ""
    elapsed_ms: int = 0
    http_status: Optional[int] = None
    human_overridden: bool = False

    # 排障补充字段
    endpoint: str = ""
    source: str = SOURCE_AI
    attempts: int = 1
    retry_count: int = 0
    error_code: str = ""
    fallback_reason: str = ""
    created_at: datetime = Field(default_factory=datetime.now)
    override: Optional[HumanOverride] = None

    def six_fields(self) -> Dict[str, Any]:
        """返回审计必须齐全的六字段，供测试与审计表校验。"""
        return {
            "call_id": self.call_id,
            "model_name": self.model_name,
            "input_hash": self.input_hash,
            "elapsed_ms": self.elapsed_ms,
            "http_status": self.http_status,
            "human_overridden": self.human_overridden,
        }


class AuditStore:
    """内存审计仓：按 call_id 索引，人工否决回写幂等可查。

    本任务不接状态库（state.py 是共享核心文件，禁止改动）；
    这里只维护调用级审计，业务侧状态迁移仍由状态机单点守卫。
    """

    def __init__(self) -> None:
        self._records: Dict[str, CallAudit] = {}
        self._lock = threading.Lock()

    def record(self, audit: CallAudit) -> CallAudit:
        """登记一次调用。同 call_id 重复登记视为错误，避免覆盖既有审计。"""
        with self._lock:
            if audit.call_id in self._records:
                raise ValueError(f"call_id 已存在：{audit.call_id}")
            saved = audit.model_copy(deep=True)
            self._records[audit.call_id] = saved
            return saved.model_copy(deep=True)

    def get(self, call_id: str) -> CallAudit:
        """取审计记录；不存在则 KeyError，绝不静默返回空记录。"""
        with self._lock:
            if call_id not in self._records:
                raise KeyError(f"没有 call_id 对应的调用记录：{call_id}")
            return self._records[call_id].model_copy(deep=True)

    def list_all(self) -> List[CallAudit]:
        """按登记顺序列出全部调用记录（副本，外部改动不影响仓内）。"""
        with self._lock:
            return [record.model_copy(deep=True) for record in self._records.values()]

    def apply_human_override(
        self,
        call_id: str,
        reviewer: str,
        *,
        original: Optional[Dict[str, Any]] = None,
        revised: Optional[Dict[str, Any]] = None,
        note: str = "",
    ) -> CallAudit:
        """把否决标记与改判人回写到对应调用，返回可核对记录。

        * 未知 call_id ⇒ KeyError（不新建幽灵记录）；
        * 原始调用事实（模型名 / 哈希 / 耗时 / HTTP 状态）不动，
          只在 override 子记录里追加「模型说 → 人改」；
        * 重复改判以最后一次为准，但历史仍可在调用方留痕。
        """
        if not reviewer or not reviewer.strip():
            raise ValueError("改判人不能为空")
        override = HumanOverride(
            reviewer=reviewer.strip(),
            original=dict(original or {}),
            revised=dict(revised or {}),
            note=note,
        )
        with self._lock:
            if call_id not in self._records:
                raise KeyError(f"没有 call_id 对应的调用记录：{call_id}")
            record = self._records[call_id]
            record.human_overridden = True
            record.override = override
            return record.model_copy(deep=True)

    def clear(self) -> None:
        """清空审计仓（仅供测试隔离使用）。"""
        with self._lock:
            self._records.clear()
