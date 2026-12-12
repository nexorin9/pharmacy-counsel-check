"""取数形态三：HIS 正式接口（HTTP JSON）读 adapter。

真实出站：``GET {his_base_url}/api/v1/pharmacy/dispenses?date=&window=``，
``authorization: bearer $HIS_API_TOKEN``。地址与凭据只从环境变量读
（``HIS_BASE_URL`` / ``HIS_API_TOKEN``），缺任一项报 :class:`ConfigMissing`。

用 ``requests`` 真发请求；``session`` 参数只为测试注入替身（数据层），
替身不是默认路径。分页拉取、超时、业务回执各自独立错误码：
    HIS_API_TIMEOUT       读超时
    HIS_API_UNAVAILABLE   连接失败 / 5xx
    HIS_API_AUTH_FAILED   401 / 403
    HIS_API_BAD_RESPONSE  非 JSON / 字段结构不合约定 / 分页异常
    HIS_API_RECEIPT_ERROR 业务回执 code 非 0

字段规范、凭据变量名与错误码表见 ``docs/his-contract.md``。
"""

from __future__ import annotations

import json
import os
from typing import Any, List, Mapping, Optional, Sequence

import requests

from ..config import Settings
from ..errors import IngestSchemaError, PharmCounselError
from ..models import DispenseRecord
from .dispense_fields import normalize_dispense_row

ENV_HIS_TIMEOUT = "HIS_TIMEOUT"
DEFAULT_HIS_TIMEOUT = 30.0
MAX_PAGES = 100
_SUCCESS_CODES = (0, "0", "OK", "SUCCESS", None)


class HisApiError(PharmCounselError):
    """HIS 正式接口取数的产品错误基类。"""


class HisApiUnavailable(HisApiError):
    code = "HIS_API_UNAVAILABLE"


class HisApiTimeout(HisApiError):
    code = "HIS_API_TIMEOUT"


class HisApiAuthFailed(HisApiError):
    code = "HIS_API_AUTH_FAILED"


class HisApiBadResponse(HisApiError):
    code = "HIS_API_BAD_RESPONSE"


class HisApiReceiptError(HisApiError):
    code = "HIS_API_RECEIPT_ERROR"


def _timeout_from_env() -> float:
    raw = os.environ.get(ENV_HIS_TIMEOUT, "").strip()
    if not raw:
        return DEFAULT_HIS_TIMEOUT
    try:
        return float(raw)
    except ValueError:
        return DEFAULT_HIS_TIMEOUT


def _get(
    client: Any,
    url: str,
    params: Mapping[str, Any],
    headers: Mapping[str, str],
    timeout: float,
) -> Any:
    """发出真实 GET，并把传输层异常映射为产品错误码。"""
    try:
        return client.get(url, params=dict(params), headers=dict(headers), timeout=timeout)
    except (requests.Timeout, TimeoutError) as exc:
        raise HisApiTimeout("HIS 接口读超时", url=url) from exc
    except (requests.RequestException, OSError) as exc:
        raise HisApiUnavailable("HIS 接口不可达", url=url) from exc


def _check_status(response: Any, url: str) -> None:
    status = getattr(response, "status_code", 200)
    if status in (401, 403):
        raise HisApiAuthFailed("HIS 接口鉴权失败", url=url, status=status)
    if isinstance(status, int) and status >= 500:
        raise HisApiUnavailable("HIS 服务端错误", url=url, status=status)
    if isinstance(status, int) and status >= 400:
        raise HisApiBadResponse("HIS 接口返回 4xx", url=url, status=status)


def _parse_receipt(response: Any, url: str) -> Mapping[str, Any]:
    try:
        payload = response.json()
    except (ValueError, json.JSONDecodeError) as exc:
        raise HisApiBadResponse("HIS 响应不是合法 JSON", url=url) from exc
    if not isinstance(payload, Mapping):
        raise HisApiBadResponse("HIS 响应顶层不是对象", url=url)

    code = payload.get("code", 0)
    if code not in _SUCCESS_CODES:
        raise HisApiReceiptError(
            "HIS 业务回执失败",
            url=url,
            receipt_code=code,
            receipt_message=str(payload.get("message", "")),
        )

    data = payload.get("data")
    if not isinstance(data, Mapping):
        raise HisApiBadResponse("HIS 响应缺 data 对象", url=url)
    items = data.get("items")
    if not isinstance(items, Sequence) or isinstance(items, (str, bytes)):
        raise HisApiBadResponse("HIS 响应缺 data.items 数组", url=url)
    return data


def _next_page(data: Mapping[str, Any], page: int, url: str) -> Optional[int]:
    has_more = bool(data.get("has_more", False))
    raw = data.get("next_page")
    if raw is None:
        return page + 1 if has_more else None
    if isinstance(raw, bool):
        raise HisApiBadResponse("HIS next_page 类型非法", url=url)
    try:
        candidate = int(raw)
    except (ValueError, TypeError) as exc:
        raise HisApiBadResponse("HIS next_page 不是整数", url=url) from exc
    if candidate <= page:
        raise HisApiBadResponse("HIS next_page 未前进，拒绝继续拉取以免死循环", url=url, page=page)
    return candidate


def read_dispenses_http(
    date: str,
    *,
    window: Optional[str] = None,
    settings: Optional[Settings] = None,
    session: Any = None,
    timeout: Optional[float] = None,
    max_pages: int = MAX_PAGES,
) -> List[DispenseRecord]:
    """按日期（可加窗口号）分页拉取发药明细，产出统一结构。

    ``date`` 形如 ``yyyy-mm-dd``；``window`` 对应院内窗口号。二者都作为 query
    参数发出，不打进 URL 字符串。
    """
    cfg = settings or Settings.from_env()
    cfg.require("his_base_url", "his_api_token")

    url = cfg.his_endpoint
    headers = {
        "Authorization": f"Bearer {cfg.his_api_token}",
        "Accept": "application/json",
    }
    client = session if session is not None else requests
    read_timeout = timeout if timeout is not None else _timeout_from_env()

    records: List[DispenseRecord] = []
    page = 1
    while True:
        if page > max_pages:
            raise HisApiBadResponse("HIS 分页超过上限，拒绝继续拉取", url=url, max_pages=max_pages)
        params: Dict[str, Any] = {"date": date, "page": page, "page_size": 100}
        if window:
            params["window"] = window

        response = _get(client, url, params, headers, read_timeout)
        _check_status(response, url)
        data = _parse_receipt(response, url)

        for item in data["items"]:
            if not isinstance(item, Mapping):
                raise HisApiBadResponse("HIS data.items 内不是对象", url=url)
            try:
                records.append(normalize_dispense_row(item, strict=True, source=url))
            except IngestSchemaError as exc:
                raise HisApiBadResponse(
                    "HIS 发药明细字段不符合约定：" + exc.message,
                    url=url,
                    actual_columns=exc.context.get("actual_columns", ""),
                ) from exc

        following = _next_page(data, page, url)
        if following is None:
            break
        page = following

    return records


__all__ = [
    "ENV_HIS_TIMEOUT",
    "DEFAULT_HIS_TIMEOUT",
    "MAX_PAGES",
    "HisApiError",
    "HisApiUnavailable",
    "HisApiTimeout",
    "HisApiAuthFailed",
    "HisApiBadResponse",
    "HisApiReceiptError",
    "read_dispenses_http",
]
