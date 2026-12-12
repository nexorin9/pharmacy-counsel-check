"""Task 22：正式接口读 adapter 的分页 / 超时 / 回执错误码。"""

from __future__ import annotations

from pathlib import Path

import pytest
import requests

from pharmcounsel.config import Settings
from pharmcounsel.errors import ConfigMissing
from pharmcounsel.ingest import http_api
from pharmcounsel.ingest.file_drop import read_dispense_file_drop
from pharmcounsel.ingest.http_api import (
    HisApiAuthFailed,
    HisApiBadResponse,
    HisApiReceiptError,
    HisApiTimeout,
    HisApiUnavailable,
    read_dispenses_http,
)

SAMPLES = Path(__file__).resolve().parent / "samples"
DATE = "2026-11-20"


def _settings() -> Settings:
    return Settings(his_base_url="https://his.test", his_api_token="t0ken")


def _item(record) -> dict:
    data = record.model_dump()
    data["dispense_time"] = record.dispense_time.strftime("%Y-%m-%d %H:%M:%S")
    return data


def _sample_items():
    return [_item(record) for record in read_dispense_file_drop(SAMPLES / "pharmacy_dispense_sample.xlsx").records]


class FakeResponse:
    def __init__(self, payload: dict, status: int = 200) -> None:
        self.status_code = status
        self._payload = payload

    def json(self) -> dict:
        return self._payload


class FakeSession:
    """测试替身只在 tests 数据层；生产路径用 requests 真发。"""

    def __init__(self, pages: list[dict], *, error: BaseException | None = None, status: int = 200) -> None:
        self.pages = pages
        self.error = error
        self.status = status
        self.calls: list[dict] = []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append(
            {"url": url, "params": dict(params or {}), "headers": dict(headers or {}), "timeout": timeout}
        )
        if self.error is not None:
            raise self.error
        if not self.pages:
            return FakeResponse({"code": 0, "data": {"items": [], "has_more": False}}, self.status)
        page = int(params["page"])
        return FakeResponse(self.pages[page - 1], self.status)


def test_正常读取逐字段等于文件投递():
    session = FakeSession([{"code": 0, "data": {"items": _sample_items(), "has_more": False}}])
    records = read_dispenses_http(DATE, settings=_settings(), session=session)
    expected = read_dispense_file_drop(SAMPLES / "pharmacy_dispense_sample.xlsx").records
    assert len(records) == 5
    for actual, want in zip(records, expected):
        assert actual.model_dump() == want.model_dump()


def test_分页拉取带date与window及bearer头():
    items = _sample_items()
    session = FakeSession(
        [
            {"code": 0, "data": {"items": items[:2], "has_more": True, "next_page": 2}},
            {"code": 0, "data": {"items": items[2:], "has_more": False}},
        ]
    )
    records = read_dispenses_http(DATE, window="W03", settings=_settings(), session=session)
    assert len(records) == 5
    assert [call["params"]["page"] for call in session.calls] == [1, 2]
    assert all(call["params"]["date"] == DATE for call in session.calls)
    assert all(call["params"]["window"] == "W03" for call in session.calls)
    assert all(call["headers"]["Authorization"] == "Bearer t0ken" for call in session.calls)
    assert session.calls[0]["url"] == "https://his.test/api/v1/pharmacy/dispenses"


def test_读超时映射HIS_API_TIMEOUT():
    session = FakeSession([], error=requests.Timeout("read timeout"))
    with pytest.raises(HisApiTimeout) as excinfo:
        read_dispenses_http(DATE, settings=_settings(), session=session)
    assert excinfo.value.code == "HIS_API_TIMEOUT"


def test_连接失败与5xx映射HIS_API_UNAVAILABLE():
    down = FakeSession([], error=requests.ConnectionError("refused"))
    with pytest.raises(HisApiUnavailable):
        read_dispenses_http(DATE, settings=_settings(), session=down)

    server_error = FakeSession([{"code": 0, "data": {"items": [], "has_more": False}}], status=503)
    with pytest.raises(HisApiUnavailable) as excinfo:
        read_dispenses_http(DATE, settings=_settings(), session=server_error)
    assert excinfo.value.code == "HIS_API_UNAVAILABLE"


def test_鉴权失败映射HIS_API_AUTH_FAILED():
    session = FakeSession([], status=401)
    with pytest.raises(HisApiAuthFailed) as excinfo:
        read_dispenses_http(DATE, settings=_settings(), session=session)
    assert excinfo.value.code == "HIS_API_AUTH_FAILED"


def test_回执业务错误映射HIS_API_RECEIPT_ERROR():
    session = FakeSession(
        [{"code": "E_DISPENSE_DATE_INVALID", "message": "日期格式错误", "data": {"items": []}}]
    )
    with pytest.raises(HisApiReceiptError) as excinfo:
        read_dispenses_http(DATE, settings=_settings(), session=session)
    error = excinfo.value
    assert error.code == "HIS_API_RECEIPT_ERROR"
    assert error.context["receipt_code"] == "E_DISPENSE_DATE_INVALID"
    assert "日期格式错误" in error.context["receipt_message"]


def test_响应结构不合映射HIS_API_BAD_RESPONSE():
    missing_items = FakeSession([{"code": 0, "data": {}}])
    with pytest.raises(HisApiBadResponse) as excinfo:
        read_dispenses_http(DATE, settings=_settings(), session=missing_items)
    assert excinfo.value.code == "HIS_API_BAD_RESPONSE"

    renamed = _sample_items()[0]
    renamed["yblx"] = renamed.pop("insurance_class")
    bad_field = FakeSession([{"code": 0, "data": {"items": [renamed], "has_more": False}}])
    with pytest.raises(HisApiBadResponse) as excinfo:
        read_dispenses_http(DATE, settings=_settings(), session=bad_field)
    assert "字段不符合约定" in excinfo.value.message


def test_分页不前进被拒而不是死循环():
    session = FakeSession(
        [{"code": 0, "data": {"items": [], "has_more": True, "next_page": 1}}]
    )
    with pytest.raises(HisApiBadResponse) as excinfo:
        read_dispenses_http(DATE, settings=_settings(), session=session)
    assert "next_page" in excinfo.value.message


def test_缺配置报CONFIG_MISSING并指出变量名():
    with pytest.raises(ConfigMissing) as excinfo:
        read_dispenses_http(DATE, settings=Settings(), session=FakeSession([]))
    assert "HIS_BASE_URL" in str(excinfo.value)
    assert "HIS_API_TOKEN" in str(excinfo.value)


def test_默认路径确实走requests真发(monkeypatch):
    """没有注入 session 时走模块级 requests.get（仅在此处打桩验证调用参数）。"""
    calls: list[dict] = []
    items = _sample_items()

    def fake_get(url, params=None, headers=None, timeout=None):
        calls.append({"url": url, "params": dict(params or {}), "headers": dict(headers or {})})
        return FakeResponse({"code": 0, "data": {"items": items, "has_more": False}})

    monkeypatch.setattr(http_api.requests, "get", fake_get)
    records = read_dispenses_http(DATE, settings=_settings(), timeout=1.0)
    assert len(records) == 5
    assert len(calls) == 1
    assert calls[0]["headers"]["Authorization"] == "Bearer t0ken"
    assert calls[0]["params"]["date"] == DATE
