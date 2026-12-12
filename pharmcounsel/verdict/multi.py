"""多笔同窗归属与逐笔要素合并判定。

一段窗口录音常覆盖不止一笔发药。先按 ``(window_id, 时间窗)`` 把话轮切分到
各 ``dispense_no``，再逐笔按该笔的品种与数据判定，避免把 A 药的用法交代
算到 B 药头上。重叠超过 2 笔时拒绝自动匹配（DispenseAmbiguous 转人工）；
归不上的话轮留痕计数，绝不静默丢弃。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from ..align import attribute_turns
from ..errors import DispenseAmbiguous, PharmCounselError
from ..models import DispenseRecord, ElementVerdict, RecordingMeta, Turn, TurnRejection
from . import DispenseContext, judge_dispense
from .engine import summarize_exclusive, validate_verdicts

DEFAULT_WINDOW_SECONDS = 180


class CrossEvidenceError(PharmCounselError):
    """证据跨笔串用，拒绝出表。"""

    code = "CROSS_DISPENSE_EVIDENCE"


@dataclass
class DispenseBundle:
    """一笔发药及其归属到的话轮与判定。"""

    record: DispenseRecord
    turns: List[Turn] = field(default_factory=list)
    verdicts: List[ElementVerdict] = field(default_factory=list)
    summary: Dict[str, int] = field(default_factory=dict)


@dataclass
class MultiAttribution:
    """归属结果：逐笔话轮 + 未归属话轮 + 拒绝记录。"""

    bundles: List[DispenseBundle] = field(default_factory=list)
    unattributed: List[Turn] = field(default_factory=list)
    rejections: List[TurnRejection] = field(default_factory=list)

    @property
    def unattributed_count(self) -> int:
        return len(self.unattributed)

    def bundle_for(self, dispense_no: str) -> Optional[DispenseBundle]:
        for bundle in self.bundles:
            if bundle.record.dispense_no == dispense_no:
                return bundle
        return None


def overlap_groups(
    records: Sequence[DispenseRecord],
    recording: Optional[RecordingMeta] = None,
    window_seconds: int = DEFAULT_WINDOW_SECONDS,
) -> List[List[DispenseRecord]]:
    """找出同一窗口内时间窗重叠（相邻间隔不超过阈值）的记录簇。"""
    window_id = recording.window_id if recording else ""
    by_window: Dict[str, List[DispenseRecord]] = {}
    for record in records:
        if window_id and record.window_id != window_id:
            continue
        by_window.setdefault(record.window_id, []).append(record)

    groups: List[List[DispenseRecord]] = []
    for bucket in by_window.values():
        ordered = sorted(bucket, key=lambda item: item.dispense_time)
        cluster: List[DispenseRecord] = []
        for record in ordered:
            if cluster and record.dispense_time - cluster[-1].dispense_time > timedelta(seconds=window_seconds):
                if len(cluster) > 2:
                    groups.append(cluster)
                cluster = []
            cluster.append(record)
        if len(cluster) > 2:
            groups.append(cluster)
    return groups


def attribute_multi(
    turns: Sequence[Turn],
    records: Sequence[DispenseRecord],
    recording: Optional[RecordingMeta] = None,
    max_gap_seconds: int = DEFAULT_WINDOW_SECONDS,
) -> MultiAttribution:
    """归属：重叠 >2 笔拒绝；其余按时间窗切分，未归属话轮留痕。"""
    ambiguous = overlap_groups(records, recording, max_gap_seconds)
    if ambiguous:
        numbers = "、".join(sorted(item.dispense_no for group in ambiguous for item in group))
        raise DispenseAmbiguous(
            f"时间窗重叠超过两笔，拒绝自动匹配：{numbers}",
            dispense_nos=numbers,
            groups=len(ambiguous),
        )

    result = attribute_turns(list(turns), list(records), recording, max_gap_seconds)
    window_id = recording.window_id if recording else ""
    scoped = [
        record for record in records
        if not window_id or record.window_id == window_id
    ]
    return MultiAttribution(
        bundles=[
            DispenseBundle(record=record, turns=list(result.by_dispense.get(record.dispense_no, [])))
            for record in scoped
        ],
        unattributed=list(result.unattributed),
        rejections=list(result.rejections),
    )


def _evidence_belongs_to(verdict: ElementVerdict, turns: Sequence[Turn]) -> bool:
    if not verdict.evidence_text:
        return True
    return any(verdict.evidence_text in turn.text for turn in turns)


def assert_no_cross_borrowing(bundles: Sequence[DispenseBundle]) -> None:
    """逐笔守卫：每条证据都必须出自该笔自己归属到的话轮。"""
    for bundle in bundles:
        for verdict in bundle.verdicts:
            if not _evidence_belongs_to(verdict, bundle.turns):
                raise CrossEvidenceError(
                    f"{bundle.record.dispense_no} 的 {verdict.element_id} 证据跨笔",
                    dispense_no=bundle.record.dispense_no,
                    element_id=verdict.element_id,
                    evidence_text=verdict.evidence_text,
                )


def merge_verdicts(
    attribution: MultiAttribution,
    ctx_factory: Optional[Callable[[DispenseRecord], DispenseContext]] = None,
) -> MultiAttribution:
    """逐笔合并判定：每笔只用自己的话轮与数据，判定后做跨笔证据守卫。"""
    for bundle in attribution.bundles:
        ctx = ctx_factory(bundle.record) if ctx_factory else DispenseContext(
            record=bundle.record, pharmacist_turns=list(bundle.turns), role_note="OK"
        )
        verdicts = judge_dispense(ctx)
        validate_verdicts(verdicts)
        bundle.verdicts = verdicts
        bundle.summary = summarize_exclusive(verdicts)
    assert_no_cross_borrowing(attribution.bundles)
    return attribution
