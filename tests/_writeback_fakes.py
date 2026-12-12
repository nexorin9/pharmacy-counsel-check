"""写回测试的 HTTP 替身与状态助手（只在 tests 数据层出现，不是集成面）。"""

from __future__ import annotations

import copy
from typing import Any, Dict, List, Optional, Sequence

import requests

from pharmcounsel.models import (
    STATE_CONFIRMED,
    STATE_PENDING_REVIEW,
    STATE_TRANSCRIBING,
    STATE_WRITTEN_BACK,
)
from pharmcounsel.state import StateStore


class FakeResponse:
    """最小 requests.Response 替身：只提供 status_code 与 json()。"""

    def __init__(self, status_code: int, payload: Optional[Dict[str, Any]] = None) -> None:
        self.status_code = status_code
        self._payload = payload if payload is not None else {}

    def json(self) -> Dict[str, Any]:
        return copy.deepcopy(self._payload)


class FakeSession:
    """记录每次 POST 的 URL / 请求体 / 请求头；响应列表用完则复用最后一项。"""

    def __init__(self, responses: Sequence[Any]) -> None:
        self.responses: List[Any] = list(responses)
        self.calls: List[Dict[str, Any]] = []

    def post(self, url: str, *, json: Any = None, headers: Any = None, timeout: Any = None) -> FakeResponse:
        self.calls.append(
            {
                "url": url,
                "json": copy.deepcopy(json),
                "headers": dict(headers or {}),
                "timeout": timeout,
            }
        )
        index = min(len(self.calls) - 1, len(self.responses) - 1)
        item = self.responses[index]
        if isinstance(item, Exception):
            raise item
        return item

    def reset_calls(self) -> None:
        self.calls.clear()


def response_ok(receipt_no: str = "R-1", element_ids: Sequence[str] = ("e1", "e2")) -> FakeResponse:
    return FakeResponse(
        200,
        {
            "receipt_no": receipt_no,
            "item_count": len(element_ids),
            "written_at": "2026-11-20T09:12:00",
            "items": [{"element_id": eid, "ok": True, "message": ""} for eid in element_ids],
        },
    )


def response_partial(
    receipt_no: str = "R-2",
    ok_ids: Sequence[str] = ("e1",),
    failed_ids: Sequence[str] = ("e2",),
) -> FakeResponse:
    items = [{"element_id": eid, "ok": True, "message": ""} for eid in ok_ids]
    items += [{"element_id": eid, "ok": False, "message": "台账条目校验失败"} for eid in failed_ids]
    return FakeResponse(
        200,
        {
            "receipt_no": receipt_no,
            "item_count": len(items),
            "written_at": "2026-11-20T09:13:00",
            "items": items,
        },
    )


def response_all_failed(receipt_no: str = "R-3", element_ids: Sequence[str] = ("e1", "e2")) -> FakeResponse:
    return FakeResponse(
        200,
        {
            "receipt_no": receipt_no,
            "item_count": len(element_ids),
            "written_at": "2026-11-20T09:14:00",
            "items": [
                {"element_id": eid, "ok": False, "message": "台账拒绝"} for eid in element_ids
            ],
        },
    )


def confirmed_case(
    store: StateStore,
    dispense_no: str = "D-1",
    audio_sha256: str = "a" * 64,
) -> Any:
    """建一笔并合法迁移到 confirmed，供写回 / 重投测试使用。"""
    case = store.create_case(dispense_no, audio_sha256)
    store.transition(case.case_id, STATE_TRANSCRIBING)
    store.transition(case.case_id, STATE_PENDING_REVIEW)
    store.transition(case.case_id, STATE_CONFIRMED)
    return store.get_case(case.case_id)


def written_back_case(
    store: StateStore,
    dispense_no: str = "D-1",
    audio_sha256: str = "a" * 64,
) -> Any:
    case = confirmed_case(store, dispense_no, audio_sha256)
    store.transition(case.case_id, STATE_WRITTEN_BACK)
    return store.get_case(case.case_id)


def timeout_error() -> requests.Timeout:
    return requests.Timeout("读超时")
