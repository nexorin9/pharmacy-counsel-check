"""说话人能力探测与降级。

源产品只给匿名 ``SPK{n}`` 标签；「哪一侧是药师」是本产品新建的判定，
前提是 ASR 真的返回说话人。本模块先探测能力：优先读服务声明
``GET /v1/models``，读不到再用短样本试调用确认 ``speaker`` 字段。

探测不到一律 :class:`~pharmcounsel.errors.AsrNoSpeaker`：本笔全要素判
「未判定」、阻断写回，绝不退化成「整段文本当药师说话」。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional, Protocol, Sequence

from ..elements import ELEMENTS
from ..errors import AsrNoSpeaker
from ..models import (
    SOURCE_RULE,
    VERDICT_UNKNOWN,
    DispenseRecord,
    ElementVerdict,
)
from .client import AsrOutcome

#: 面向 UI / 一键复制诊断的文案，指向真正的责任方
NO_SPEAKER_HINT = (
    "请信息科确认院内 ASR 是否启用说话人分离（speaker/SPK 标签）；"
    "未启用时无法区分药师侧与患者侧，本笔全部要素未判定并阻断写回。"
)

#: 能力声明里表示支持说话人分离的键（任一命中即可）
_CAPABILITY_KEYS = ("speaker", "spk", "speaker_diarization", "diarization")


class _ClientLike(Protocol):
    def capabilities(self) -> Optional[Dict[str, Any]]: ...

    def transcribe(self, audio_path: str | Path) -> AsrOutcome: ...


@dataclass
class SpeakerProbe:
    """一次能力探测的结果。"""

    available: bool
    source: str = "none"       # declaration / sample / none
    detail: str = ""
    raw: Dict[str, Any] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.raw is None:
            self.raw = {}


def _declared_speaker(payload: Dict[str, Any]) -> Optional[bool]:
    """从能力声明 JSON 里找说话人能力；找不到返回 None。"""
    candidates: Sequence[Dict[str, Any]]
    if isinstance(payload.get("data"), list):
        candidates = [x for x in payload["data"] if isinstance(x, dict)]
    else:
        candidates = [payload]
    for item in candidates:
        caps = item.get("capabilities")
        scope = caps if isinstance(caps, dict) else item
        for key in _CAPABILITY_KEYS:
            if key in scope:
                return bool(scope[key])
    return None


def speaker_from_turns(outcome: AsrOutcome) -> bool:
    """响应里至少一条有效话轮带匿名 spk 才算说话人可用。"""
    turns = outcome.turns.turns
    return bool(outcome.turns.speaker_available and any(t.spk.strip() for t in turns))


def probe_speaker(
    client: _ClientLike,
    *,
    sample_path: Optional[str | Path] = None,
    declaration: Optional[Dict[str, Any]] = None,
) -> SpeakerProbe:
    """探测说话人能力。

    1. ``declaration`` 显式注入时优先（测试与离线场景）；
    2. 否则读服务声明 ``client.capabilities()``；
    3. 声明读不到时用 ``sample_path`` 做一次真实短样本试调用。
    """
    if declaration is not None:
        declared = _declared_speaker(declaration)
        available = bool(declared)
        return SpeakerProbe(
            available=available,
            source="declaration",
            detail=f"服务声明 speaker={declared}",
            raw=declaration,
        )

    declared_payload = client.capabilities()
    if declared_payload is not None:
        declared = _declared_speaker(declared_payload)
        if declared is not None:
            return SpeakerProbe(
                available=declared,
                source="declaration",
                detail=f"服务声明 speaker={declared}",
                raw=declared_payload,
            )

    if sample_path is None:
        return SpeakerProbe(
            available=False,
            source="none",
            detail="服务能力声明不可用，且未提供试调用样本",
        )
    outcome = client.transcribe(sample_path)
    available = speaker_from_turns(outcome)
    return SpeakerProbe(
        available=available,
        source="sample",
        detail=(
            "短样本试调用返回 speaker"
            if available
            else "短样本试调用未返回 speaker"
        ),
        raw=outcome.raw,
    )


def assert_speaker_available(probe: SpeakerProbe) -> None:
    """探测不到说话人即阻断，抛 ``ASR_NO_SPEAKER``。"""
    if not probe.available:
        raise AsrNoSpeaker(
            f"ASR 未提供说话人分离能力：{probe.detail}。{NO_SPEAKER_HINT}",
            source=probe.source,
            hint=NO_SPEAKER_HINT,
        )


def build_no_speaker_verdicts(
    record: Optional[DispenseRecord] = None,
) -> list[Dict[str, Any]]:
    """为全部要素生成「未判定」草稿。

    只生成 ``unknown``，不生成任何 ``hit/miss``，且 ``writeback_ready=False``。
    这是「全笔未判定 + 阻断写回」的落库形状，供写回前的门控检查。
    """
    dispense_no = record.dispense_no if record is not None else ""
    drug_name = record.drug_name if record is not None else ""
    drug_code = record.drug_code if record is not None else ""
    window_id = record.window_id if record is not None else ""
    verdicts: list[Dict[str, Any]] = []
    for spec in ELEMENTS:
        verdict = ElementVerdict(
            dispense_no=dispense_no,
            drug_name=drug_name,
            drug_code=drug_code,
            window_id=window_id,
            element_id=spec.element_id,
            element_name=spec.name,
            verdict=VERDICT_UNKNOWN,
            evidence_text="",
            basis_ref=spec.basis_ref,
            basis_source=spec.basis_source,
            source=SOURCE_RULE,
            note=f"ASR_NO_SPEAKER：{NO_SPEAKER_HINT}",
            applicable=True,
            writeback_ready=False,
        )
        verdicts.append(verdict.model_dump())
    return verdicts


__all__ = [
    "NO_SPEAKER_HINT",
    "SpeakerProbe",
    "speaker_from_turns",
    "probe_speaker",
    "assert_speaker_available",
    "build_no_speaker_verdicts",
]
