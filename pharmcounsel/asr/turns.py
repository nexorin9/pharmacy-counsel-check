"""话轮中间层：薄封装 ``ingest.turns_json.parse_turns``。

不重写一套解析逻辑：毫秒↔秒换算、负值/结束早于开始、句级乱序拒绝
全部复用 :func:`pharmcounsel.ingest.turns_json.parse_turns`。本层只补一条
源模块未覆盖的纪律——**结束时刻超出录音时长也判未判定**，以及把
``IngestSchemaError`` 收敛成本产品的 ``AsrBadResponse``。

匿名 ``spk``（形如 SPK0）原样保留；「哪一侧是药师」由角色判定任务另做，
本层绝不替它猜。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional, Sequence

from ..errors import AsrBadResponse, IngestSchemaError
from ..ingest.turns_json import TurnsResult, _to_ms, parse_turns
from ..models import Turn, TurnRejection

#: 时长上界比较的容差（毫秒），容纳四舍五入误差
DURATION_TOLERANCE_MS = 200


@dataclass
class TurnsConversion:
    """一次转换的产物，字段直接透出底层 ``TurnsResult``。"""

    result: TurnsResult

    @property
    def turns(self) -> Sequence[Turn]:
        return self.result.turns

    @property
    def rejections(self) -> Sequence[TurnRejection]:
        return self.result.rejections

    @property
    def speaker_available(self) -> bool:
        return self.result.speaker_available

    @property
    def time_unit(self) -> str:
        return self.result.time_unit


def ms_from(value: float, unit: str) -> int:
    """毫秒↔秒换算：unit 为 ``ms`` 时原样取整，``s`` 时乘 1000。"""
    return _to_ms(float(value), unit)


def to_seconds(milliseconds: int) -> float:
    """毫秒转秒（供 UI / 依据展示用）。"""
    return milliseconds / 1000.0


def _apply_duration_bound(result: TurnsResult, duration_s: Optional[float]) -> None:
    """结束时刻超出录音时长的话轮拒收并留审计原因，不静默保留。"""
    if not duration_s or duration_s <= 0:
        return
    limit_ms = int(round(duration_s * 1000)) + DURATION_TOLERANCE_MS
    kept = []
    for turn in result.turns:
        if turn.end_ms > limit_ms:
            result.rejections.append(
                TurnRejection(
                    turn_id=turn.turn_id,
                    reason="TURN_BEYOND_DURATION",
                    detail=f"end={turn.end_ms}ms 超出录音时长 {duration_s}s",
                )
            )
        else:
            kept.append(turn)
    result.turns = kept


def convert_response(
    payload: Dict[str, Any],
    *,
    duration_s: Optional[float] = None,
) -> TurnsConversion:
    """把 verbose_json 响应转成话轮。

    ``duration_s`` 显式传入时（来自规范化产物探测）优先于响应自身声明的
    ``duration``；两者都不存在时跳过时长上界检查。
    """
    if not isinstance(payload, dict):
        raise AsrBadResponse("ASR 响应不是 JSON 对象")
    try:
        result = parse_turns(payload)
    except IngestSchemaError as exc:
        raise AsrBadResponse(f"ASR 响应字段不符合约定：{exc.message}") from exc

    effective_duration = duration_s
    if effective_duration is None:
        effective_duration = result.recording.duration_s
    _apply_duration_bound(result, effective_duration)
    return TurnsConversion(result=result)


__all__ = [
    "DURATION_TOLERANCE_MS",
    "TurnsConversion",
    "convert_response",
    "ms_from",
    "to_seconds",
]
