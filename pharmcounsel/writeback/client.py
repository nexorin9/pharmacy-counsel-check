"""写回药房交代记录台账：真实出站 HTTP 客户端。

协议：``POST {pharmacy_base_url}/api/v1/counsel-records``，
请求头 ``Authorization: Bearer $PHARMACY_TOKEN`` +
``Idempotency-Key: sha256(dispense_no|audio_sha256)``。
凭据与地址只从环境变量（:class:`pharmcounsel.config.Settings`）读，代码内无硬编码。

幂等双保险：
1. 写回前先查 :meth:`StateStore.receipt_for`，已有回执直接返回，不再发请求；
2. 回执表 ``receipt_no`` 唯一索引兜底，同键不会落第二条回执。

失败不得静默丢弃：5xx / 超时抛 :class:`WritebackRetryable`，由 retry 层退避重投；
本模块只负责「真实发出 + 逐条解析回执」，不吞错误、不改状态。
"""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple

import requests

from ..config import ENV_PHARMACY_BASE_URL, ENV_PHARMACY_TOKEN, Settings
from ..errors import ConfigMissing, PharmCounselError, WritebackRetryable
from ..models import AuditEvent, ElementVerdict, WritebackReceipt
from ..state import StateStore, idempotency_key
from .gating import check_writeback_gate


class WritebackBadResponse(PharmCounselError):
    """写回响应字段不符合约定，或服务端返回了不可解析的内容。"""

    code = "WRITEBACK_BAD_RESPONSE"


class WritebackAuthFailed(PharmCounselError):
    """写回鉴权失败（401 / 403），凭据需信息科核对。"""

    code = "WRITEBACK_AUTH_FAILED"


@dataclass(frozen=True)
class WritebackItem:
    """写回请求体中的一条要素记录。

    逐条带要素 id、判定值、原话秒数、依据条款、确认人、参数版本与目录版本快照。
    字段刻意做成允许白名单，避免姓名/证件号/住院号混进出站请求。
    """

    element_id: str
    verdict: str
    evidence_start_s: Optional[float] = None
    basis_ref: str = ""
    confirmed_by: str = ""
    param_version: str = ""
    catalog_version: str = ""
    element_name: str = ""
    applicable: bool = True
    note: str = ""

    def to_body(self) -> Dict[str, Any]:
        return {
            "element_id": self.element_id,
            "element_name": self.element_name,
            "verdict": self.verdict,
            "evidence_start_s": self.evidence_start_s,
            "basis_ref": self.basis_ref,
            "confirmed_by": self.confirmed_by,
            "param_version": self.param_version,
            "catalog_version": self.catalog_version,
            "applicable": self.applicable,
            "note": self.note,
        }


@dataclass(frozen=True)
class WritebackRequest:
    """一笔写回请求。幂等键只由 dispense_no 与 audio_sha256 决定。"""

    case_id: str
    dispense_no: str
    audio_sha256: str
    items: Tuple[WritebackItem, ...]

    @property
    def idempotency_key(self) -> str:
        return idempotency_key(self.dispense_no, self.audio_sha256)

    def body(self) -> Dict[str, Any]:
        return {
            "case_id": self.case_id,
            "dispense_no": self.dispense_no,
            "idempotency_key": self.idempotency_key,
            "items": [item.to_body() for item in self.items],
        }


def build_items(
    verdicts: Sequence[ElementVerdict],
    *,
    confirmed_by: str = "",
    param_version: str = "",
    catalog_version: str = "",
) -> Tuple[WritebackItem, ...]:
    """从要素判定构造出站条目（秒数由毫秒换算，不携带音频本体）。"""
    items: list[WritebackItem] = []
    for verdict in verdicts:
        start_s = None
        if verdict.evidence_start_ms is not None:
            start_s = round(verdict.evidence_start_ms / 1000.0, 3)
        items.append(
            WritebackItem(
                element_id=verdict.element_id,
                verdict=verdict.verdict,
                evidence_start_s=start_s,
                basis_ref=verdict.basis_ref,
                confirmed_by=confirmed_by,
                param_version=param_version,
                catalog_version=catalog_version,
                element_name=verdict.element_name,
                applicable=verdict.applicable,
                note=verdict.note,
            )
        )
    return tuple(items)


class WritebackClient:
    """真实写回客户端。``session`` 可注入，生产默认用 ``requests.Session()``。"""

    def __init__(
        self,
        store: StateStore,
        *,
        settings: Optional[Settings] = None,
        base_url: str = "",
        token: str = "",
        session: Optional[Any] = None,
        timeout: float = 10.0,
    ) -> None:
        self.store = store
        if settings is not None:
            base_url = settings.pharmacy_base_url
            token = settings.pharmacy_token
        self.base_url = base_url
        self.token = token
        self.timeout = timeout
        self._session = session if session is not None else requests.Session()

    @property
    def endpoint(self) -> str:
        return self.base_url.rstrip("/") + "/api/v1/counsel-records"

    def _require_config(self) -> None:
        missing = []
        if not self.base_url or not self.base_url.strip():
            missing.append(ENV_PHARMACY_BASE_URL)
        if not self.token or not self.token.strip():
            missing.append(ENV_PHARMACY_TOKEN)
        if missing:
            raise ConfigMissing(
                "缺少必需的环境变量：" + "、".join(missing),
                missing=",".join(missing),
            )

    def headers(self, key: str) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Idempotency-Key": key,
            "Content-Type": "application/json",
        }

    def _post(self, body: Dict[str, Any], key: str) -> Tuple[Dict[str, Any], int, float]:
        """发出真实 HTTP 请求，返回（响应体, HTTP 状态, 耗时毫秒）。"""
        self._require_config()
        started = time.perf_counter()
        try:
            response = self._session.post(
                self.endpoint,
                json=body,
                headers=self.headers(key),
                timeout=self.timeout,
            )
        except (requests.Timeout, TimeoutError) as exc:
            raise WritebackRetryable(
                "写回服务读超时", endpoint=self.endpoint, cause=str(exc)
            ) from exc
        except requests.ConnectionError as exc:
            raise WritebackRetryable(
                "写回服务不可达", endpoint=self.endpoint, cause=str(exc)
            ) from exc
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
        status = int(getattr(response, "status_code", 0))
        if status >= 500:
            raise WritebackRetryable(
                f"写回服务返回 {status}", endpoint=self.endpoint, http_status=status
            )
        if status in (401, 403):
            raise WritebackAuthFailed(
                f"写回鉴权失败：HTTP {status}",
                endpoint=self.endpoint,
                http_status=status,
            )
        if status not in (200, 201):
            raise WritebackBadResponse(
                f"写回返回意外状态：HTTP {status}",
                endpoint=self.endpoint,
                http_status=status,
            )
        try:
            payload = response.json()
        except (ValueError, TypeError) as exc:
            raise WritebackBadResponse("写回响应不是合法 JSON", cause=str(exc)) from exc
        if not isinstance(payload, Mapping):
            raise WritebackBadResponse("写回响应必须是 JSON 对象")
        return dict(payload), status, elapsed_ms

    def _parse_receipt(
        self, payload: Dict[str, Any], request: WritebackRequest, status: int, elapsed_ms: float
    ) -> WritebackReceipt:
        receipt_no = str(payload.get("receipt_no") or "").strip()
        if not receipt_no:
            raise WritebackBadResponse("写回响应缺少 receipt_no")

        raw_items = payload.get("items", [])
        if raw_items is None:
            raw_items = []
        if not isinstance(raw_items, (list, tuple)):
            raise WritebackBadResponse("写回响应 items 必须是数组")

        per_item: Dict[str, Dict[str, Any]] = {}
        for raw in raw_items:
            if not isinstance(raw, Mapping):
                raise WritebackBadResponse("写回响应逐条回执必须是对象")
            element_id = str(raw.get("element_id") or "").strip()
            if not element_id:
                raise WritebackBadResponse("写回响应逐条回执缺少 element_id")
            # 兼容 success / ok 两种字段名，统一落到 ok。
            ok = raw.get("ok", raw.get("success", False))
            per_item[element_id] = {
                "ok": bool(ok),
                "message": str(raw.get("message") or raw.get("error") or ""),
            }

        raw_written_at = payload.get("written_at") or payload.get("writtenAt")
        written_at = datetime.now()
        if raw_written_at:
            try:
                written_at = datetime.fromisoformat(str(raw_written_at))
            except ValueError as exc:
                raise WritebackBadResponse(
                    "写回响应 written_at 不是 ISO 时间", value=str(raw_written_at)
                ) from exc

        total = int(payload.get("item_count", len(per_item)) or 0)
        succeeded = sum(1 for entry in per_item.values() if entry["ok"])
        if succeeded == len(per_item) and per_item:
            receipt_status = "ok"
        elif succeeded > 0:
            receipt_status = "partial"
        else:
            receipt_status = "retry"

        return WritebackReceipt(
            receipt_no=receipt_no,
            case_id=request.case_id,
            item_count=total,
            written_at=written_at,
            per_item=per_item,
            status=receipt_status,
        )

    def writeback(
        self,
        request: WritebackRequest,
        *,
        allow_cached: bool = True,
        actor: str = "system",
    ) -> WritebackReceipt:
        """写回一笔，返回逐条回执。

        ``allow_cached=False`` 仅供部分成功后重投未成功条目使用：跳过「已有回执」
        的短路，但仍沿用同一幂等键，不做第二次落库。
        """
        # 门控在发请求之前：存在适用的未判定项时不发写回、不落回执。
        check_writeback_gate(request.items)

        if allow_cached:
            existing = self.store.receipt_for(request.case_id)
            if existing is not None:
                return existing

        self._require_config()
        key = request.idempotency_key
        body = request.body()
        payload, http_status, elapsed_ms = self._post(body, key)
        receipt = self._parse_receipt(payload, request, http_status, elapsed_ms)
        try:
            self.store.save_receipt(receipt)
        except sqlite3.IntegrityError:
            # 同幂等键重投时服务端可能回同一个回执号：唯一索引拦下，视为已落库，
            # 不重复记审计、不重复落回执（幂等第三道保险）。
            pass
        else:
            self._audit_writeback(request, receipt, key, http_status, elapsed_ms, actor)
        return receipt

    def _audit_writeback(
        self,
        request: WritebackRequest,
        receipt: WritebackReceipt,
        key: str,
        http_status: int,
        elapsed_ms: float,
        actor: str,
    ) -> None:
        self.store.append_audit(
            AuditEvent(
                event_id=key[:24] + f"-{receipt.receipt_no}"[:24],
                case_id=request.case_id,
                event_type="WRITEBACK",
                actor=actor,
                detail=json.dumps(
                    {
                        "dispense_no": request.dispense_no,
                        "idempotency_key": key,
                        "item_count": receipt.item_count,
                        "status": receipt.status,
                        "http_status": http_status,
                        "elapsed_ms": elapsed_ms,
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                ),
                call_metadata={
                    "direction": "outbound",
                    "endpoint": self.endpoint,
                    "http_status": http_status,
                    "elapsed_ms": elapsed_ms,
                    "idempotency_key": key,
                },
            )
        )
