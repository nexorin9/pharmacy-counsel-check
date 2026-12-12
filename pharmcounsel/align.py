"""实体绑定与话轮归属。

两件事：
1. 把发药明细里的药名对齐到院内药品目录条目（拿不到唯一条目就不绑）；
2. 把一段录音里的话轮归到具体某一笔发药（按窗口号 + 时间窗弱匹配）。

录音本身没有权威 ID，只能靠 (window_id, 时间窗) 弱匹配；
命中多笔时拒绝自动匹配并转人工，不猜。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Sequence, Tuple

from .models import CatalogEntry, DispenseRecord, RecordingMeta, Turn, TurnRejection


@dataclass
class AlignmentResult:
    """药名 → 目录条目的对齐结果。"""

    entry: Optional[CatalogEntry] = None
    reason: str = "OK"
    candidates: List[CatalogEntry] = field(default_factory=list)


def align_catalog(
    drug_name: str,
    drug_code: str,
    catalog: Sequence[CatalogEntry],
) -> AlignmentResult:
    """把药名对齐到目录条目。

    优先按 drug_code 命中；否则按通用名 / 商品名 / 别名比对。
    多候选 ⇒ 拒绝自动绑定，交人工选规格。
    """
    if not catalog:
        return AlignmentResult(reason="CATALOG_UNAVAILABLE")

    if drug_code:
        by_code = [e for e in catalog if e.drug_code == drug_code]
        if len(by_code) == 1:
            return AlignmentResult(entry=by_code[0], reason="BY_DRUG_CODE")
        if len(by_code) > 1:
            return AlignmentResult(reason="CATALOG_AMBIGUOUS", candidates=by_code)

    name = (drug_name or "").strip()
    if not name:
        return AlignmentResult(reason="DRUG_NAME_EMPTY")

    hits: List[CatalogEntry] = []
    for entry in catalog:
        names = entry.all_names()
        if any(candidate == name for candidate in names):
            hits.append(entry)
    if len(hits) == 1:
        return AlignmentResult(entry=hits[0], reason="BY_NAME")
    if len(hits) > 1:
        return AlignmentResult(reason="CATALOG_AMBIGUOUS", candidates=hits)

    # 退一步：药名里包含目录中的通用名（导出时可能带了剂型后缀）
    partial: List[CatalogEntry] = []
    for entry in catalog:
        generic = entry.generic_name.strip()
        if generic and (generic in name or name in generic):
            partial.append(entry)
    if len(partial) == 1:
        return AlignmentResult(entry=partial[0], reason="BY_NAME_PARTIAL")
    if len(partial) > 1:
        return AlignmentResult(reason="CATALOG_AMBIGUOUS", candidates=partial)

    return AlignmentResult(reason="CATALOG_NO_MATCH")


def same_class_candidates(
    entry: Optional[CatalogEntry],
    catalog: Sequence[CatalogEntry],
) -> List[CatalogEntry]:
    """同类条目：医保编码的药品类别码（第 2 段，5 位）相同即为同类。"""
    if entry is None or not entry.category_code:
        return []
    return [
        other
        for other in catalog
        if other.drug_code != entry.drug_code and other.category_code == entry.category_code
    ]


@dataclass
class AttributionResult:
    """话轮 → 发药笔的归属结果。"""

    by_dispense: Dict[str, List[Turn]] = field(default_factory=dict)
    unattributed: List[Turn] = field(default_factory=list)
    rejections: List[TurnRejection] = field(default_factory=list)


def attribute_turns(
    turns: Sequence[Turn],
    records: Sequence[DispenseRecord],
    recording: Optional[RecordingMeta] = None,
    max_gap_seconds: int = 180,
) -> AttributionResult:
    """按 (窗口号, 时间窗) 把话轮归到各笔发药。

    * 窗口号不匹配的记录不参与；
    * 话轮落在两笔发药之间 ⇒ 归给时间上更近的那一笔；
    * 命中多笔 ⇒ 拒绝自动匹配，报 DISPENSE_AMBIGUOUS；
    * 归不上的话轮留痕计数，不静默丢弃。
    """
    result = AttributionResult()
    if not turns:
        return result

    window_id = recording.window_id if recording else ""
    started_at = recording.started_at if recording else None

    by_window: Dict[str, List[DispenseRecord]] = {}
    for record in records:
        by_window.setdefault(record.window_id, []).append(record)
    for bucket in by_window.values():
        bucket.sort(key=lambda r: r.dispense_time)

    for turn in turns:
        turn_time: Optional[datetime] = None
        if started_at is not None:
            turn_time = started_at + timedelta(milliseconds=turn.start_ms)

        candidates: List[DispenseRecord] = []
        for window, bucket in by_window.items():
            if window_id and window != window_id:
                continue
            if turn_time is None:
                candidates.extend(bucket)
                continue
            eligible = [r for r in bucket if r.dispense_time <= turn_time]
            if not eligible:
                continue
            latest = max(r.dispense_time for r in eligible)
            candidates.extend(r for r in eligible if r.dispense_time == latest)

        unique = {r.dispense_no: r for r in candidates}
        if len(unique) == 1:
            dispense_no = next(iter(unique))
            result.by_dispense.setdefault(dispense_no, []).append(turn)
            continue
        if len(unique) > 1:
            result.rejections.append(
                TurnRejection(
                    turn_id=turn.turn_id,
                    reason="DISPENSE_AMBIGUOUS",
                    detail="时间窗重叠命中多笔：" + "、".join(sorted(unique)),
                )
            )
            continue
        result.unattributed.append(turn)

    return result
