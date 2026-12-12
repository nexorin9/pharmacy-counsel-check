"""转写结果 → 内部话轮。

输入是 OpenAI 兼容 ``POST {asr_base_url}/v1/audio/transcriptions`` 的
verbose_json 响应：``segments[]{start,end,text,speaker}`` + ``text`` +
``language`` + ``duration``。

两条纪律从源头产品继承下来：
1. 句级时间戳单位可能不同（原生识别端点给毫秒，OpenAI 兼容端点给秒），
   单位错位要能被发现，而不是错位落库；
2. 时间戳乱序**拒绝该话轮**，不静默排序。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ..errors import IngestSchemaError
from ..models import RecordingMeta, Turn, TurnRejection
from .textio import read_text_auto


@dataclass
class TurnsResult:
    """一次转写结果的解析产物。"""

    turns: List[Turn] = field(default_factory=list)
    rejections: List[TurnRejection] = field(default_factory=list)
    speaker_available: bool = False
    time_unit: str = "s"
    warnings: List[str] = field(default_factory=list)
    recording: RecordingMeta = field(default_factory=RecordingMeta)


def detect_time_unit(values: List[float], duration: Optional[float]) -> str:
    """判断句级时间戳的单位。

    有录音时长时以时长为界：最大时间戳明显超过时长 ⇒ 毫秒；
    没有时长时按量级判断（超过两小时的秒数几乎不可能是秒）。
    """
    if not values:
        return "s"
    largest = max(values)
    if duration and duration > 0:
        if largest <= duration + 5:
            return "s"
        if largest <= (duration + 5) * 1000:
            return "ms"
        return "ms"
    return "s" if largest <= 7200 else "ms"


def _to_ms(value: float, unit: str) -> int:
    if unit == "ms":
        return int(round(value))
    return int(round(value * 1000))


def parse_turns(payload: Dict[str, Any]) -> TurnsResult:
    """把一段转写响应解析成话轮序列。"""
    if not isinstance(payload, dict):
        raise IngestSchemaError("转写结果不是 JSON 对象")

    response = payload.get("asr_response")
    if not isinstance(response, dict):
        response = payload  # 允许直接给裸响应

    segments = response.get("segments")
    if segments is None:
        segments = []
    if not isinstance(segments, list):
        raise IngestSchemaError("转写结果 segments 不是数组")

    duration = response.get("duration")
    try:
        duration_s = float(duration) if duration is not None else None
    except (TypeError, ValueError):
        duration_s = None

    raw_values: List[float] = []
    for segment in segments:
        if not isinstance(segment, dict):
            continue
        for key in ("start", "end"):
            value = segment.get(key)
            if isinstance(value, (int, float)):
                raw_values.append(float(value))
    unit = detect_time_unit(raw_values, duration_s)

    result = TurnsResult(time_unit=unit, speaker_available=True)
    previous_end_ms: Optional[int] = None

    for index, segment in enumerate(segments):
        turn_id = f"t{index:03d}"
        if not isinstance(segment, dict):
            result.rejections.append(TurnRejection(turn_id=turn_id, reason="TURN_NOT_OBJECT"))
            continue

        text = str(segment.get("text") or "").strip()
        speaker = segment.get("speaker")
        speaker_text = str(speaker).strip() if speaker is not None else ""

        start = segment.get("start")
        end = segment.get("end")
        if not isinstance(start, (int, float)) or not isinstance(end, (int, float)):
            result.rejections.append(
                TurnRejection(turn_id=turn_id, reason="TURN_MISSING_TIMESTAMP", detail="缺 start/end")
            )
            continue

        start_ms = _to_ms(float(start), unit)
        end_ms = _to_ms(float(end), unit)
        if start_ms < 0 or end_ms <= start_ms:
            result.rejections.append(
                TurnRejection(
                    turn_id=turn_id,
                    reason="TURN_INVALID_RANGE",
                    detail=f"start={start} end={end}（单位 {unit}）",
                )
            )
            continue
        if previous_end_ms is not None and start_ms < previous_end_ms:
            result.rejections.append(
                TurnRejection(
                    turn_id=turn_id,
                    reason="TURN_OUT_OF_ORDER",
                    detail=f"start={start_ms}ms 早于上一句 end={previous_end_ms}ms",
                )
            )
            continue

        if not speaker_text:
            result.speaker_available = False

        result.turns.append(
            Turn(
                turn_id=turn_id,
                spk=speaker_text,
                start_ms=start_ms,
                end_ms=end_ms,
                text=text,
            )
        )
        previous_end_ms = end_ms

    if not result.speaker_available:
        result.warnings.append("ASR_NO_SPEAKER：响应不带说话人，本笔要素全部未判定")
    if unit == "ms":
        result.warnings.append("时间戳按毫秒解析（原生识别端点形状）")

    recording_raw = payload.get("recording") or {}
    if isinstance(recording_raw, dict):
        started_at = recording_raw.get("started_at")
        parsed_started: Optional[datetime] = None
        if started_at:
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M"):
                try:
                    parsed_started = datetime.strptime(str(started_at).strip(), fmt)
                    break
                except ValueError:
                    continue
        result.recording = RecordingMeta(
            window_id=str(recording_raw.get("window_id") or ""),
            started_at=parsed_started,
            audio_path=str(recording_raw.get("audio_path") or ""),
            audio_sha256=str(recording_raw.get("audio_sha256") or ""),
            duration_s=duration_s,
        )

    return result


def load_turns_json(path: str | Path) -> TurnsResult:
    """读一份转写结果文件。"""
    target = Path(path)
    text, _encoding = read_text_auto(target)
    import json

    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise IngestSchemaError(f"转写结果不是合法 JSON：{target}", path=str(target)) from exc
    return parse_turns(payload)
