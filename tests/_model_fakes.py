"""模型网关测试替身：只在 tests 数据层出现，不是生产集成面。"""

from __future__ import annotations

import json
from typing import Any, Callable, List, Optional, Union

Outcome = Union["FakeResponse", BaseException, Callable[[], "FakeResponse"]]


class FakeResponse:
    """最小 HTTP 响应替身；raw_text 用于制造不可解析的响应体。"""

    def __init__(
        self,
        status_code: int = 200,
        payload: Optional[dict] = None,
        raw_text: Optional[str] = None,
    ) -> None:
        self.status_code = status_code
        self._payload = payload if payload is not None else {}
        self._raw_text = raw_text

    def json(self) -> Any:
        if self._raw_text is not None:
            return json.loads(self._raw_text)  # JSONDecodeError 会向上抛
        return self._payload


def chat_response(obj: Any, status_code: int = 200) -> FakeResponse:
    """把任意对象包成 OpenAI-compatible chat.completions 响应。

    obj 为 str 时原样作为 content（可制造非法 JSON）；否则序列化为 JSON 字符串。
    """
    content = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)
    return FakeResponse(
        status_code=status_code,
        payload={"choices": [{"message": {"content": content}}]},
    )


class FakeSession:
    """可注入的 requests.Session 替身：按序返回预设响应或抛出异常。"""

    def __init__(self, outcomes: Optional[List[Outcome]] = None) -> None:
        self.outcomes: List[Outcome] = list(outcomes or [])
        self.calls: List[dict] = []

    def post(self, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append({"url": url, **kwargs})
        if not self.outcomes:
            raise AssertionError("FakeSession 预设响应已耗尽：调用次数超过预期")
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        if callable(outcome):
            outcome = outcome()
        return outcome

    @property
    def call_count(self) -> int:
        return len(self.calls)
