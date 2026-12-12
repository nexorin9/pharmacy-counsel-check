"""确定性兜底：命中低置信待复核 / 未命中一律未判定 / 人工否决回写。

三条路径全部复用已有确定性逻辑（align_catalog、EXTRACTORS、attribute_roles），
不重新发明判定；失败一律 unknown，绝不判漏项。
"""

from __future__ import annotations

import pytest

from pharmcounsel.model import (
    AuditStore,
    apply_human_override,
    fallback_classify_roles,
    fallback_extract_elements,
    fallback_resolve_drug_candidates,
    record_fallback_call,
)
from pharmcounsel.model.fallback import FALLBACK_MODEL_NAME
from pharmcounsel.model.schemas import FALLBACK_CONFIDENCE, SOURCE_RULE, FallbackElementVerdict
from pharmcounsel.models import (
    ROLE_PATIENT,
    ROLE_PHARMACIST,
    ROLE_UNKNOWN,
    VERDICT_MISS,
    VERDICT_UNKNOWN,
    CatalogEntry,
    Turn,
)


def _turns(text: str, spk: str = "SPK0", turn_id: str = "t1") -> list[Turn]:
    return [Turn(turn_id=turn_id, spk=spk, start_ms=0, end_ms=1000, text=text)]


def _two_speakers() -> list[Turn]:
    return [
        Turn(
            turn_id="t1",
            spk="SPK0",
            start_ms=0,
            end_ms=2000,
            text="这是给您拿好，每次两片，饭后服用，一天三次，注意复诊",
        ),
        Turn(
            turn_id="t2",
            spk="SPK1",
            start_ms=2000,
            end_ms=4000,
            text="多少钱？怎么吃？有副作用吗？能报销吗？吃几天？",
        ),
    ]


# ---------------------------------------------------------------------------
# 兜底命中：低置信 · 待人工复核
# ---------------------------------------------------------------------------


def test_角色兜底_线索充分时映射双侧且置信封顶():
    result = fallback_classify_roles(_two_speakers())
    roles = {item.spk: item.role for item in result.assignments}
    assert roles == {"SPK0": ROLE_PHARMACIST, "SPK1": ROLE_PATIENT}
    assert all(item.source == SOURCE_RULE for item in result.assignments)
    assert all(item.confidence <= FALLBACK_CONFIDENCE for item in result.assignments)
    assert all("待人工复核" in item.note for item in result.assignments)


def test_要素兜底命中时只给候选证据不坐实命中():
    result = fallback_extract_elements(_turns("每次两片，一天三次"), ["dose", "frequency"])
    assert {item.element_id for item in result} == {"dose", "frequency"}
    for item in result:
        assert item.verdict == VERDICT_UNKNOWN
        assert item.candidate_hit is True
        assert item.confidence == FALLBACK_CONFIDENCE
        assert item.source == SOURCE_RULE
        assert "待人工复核" in item.note
        assert item.evidence_text, "命中要给可回听的原话片段"
        assert item.evidence_start_ms is not None


def test_药名兜底精确命中复用align_catalog():
    entry = CatalogEntry(drug_code="XJ01", generic_name="维生素B₂片", alias=["维生素B2"])
    result = fallback_resolve_drug_candidates(["维生素B2"], [entry])
    assert [item.drug_code for item in result.candidates] == ["XJ01"]
    assert result.candidates[0].source == SOURCE_RULE
    assert result.candidates[0].confidence == FALLBACK_CONFIDENCE
    assert "待人工复核" in result.candidates[0].note


# ---------------------------------------------------------------------------
# 兜底未命中：一律未判定，绝不当漏项
# ---------------------------------------------------------------------------


def test_角色兜底_单一说话人无法判定():
    result = fallback_classify_roles(_turns("每次两片"))
    assert result.reason == "SINGLE_SPEAKER"
    assert {item.role for item in result.assignments} == {ROLE_UNKNOWN}
    assert all(item.confidence == 0.0 for item in result.assignments)


def test_要素兜底未命中判未判定且绝不判漏项():
    result = fallback_extract_elements(
        _turns("今天天气不错，明天再说"),
        ["dose", "frequency", "course", "storage", "same_class", "insurance_class", "prepay_ratio"],
    )
    assert len(result) == 7
    assert all(item.verdict == VERDICT_UNKNOWN for item in result)
    assert all(item.verdict != VERDICT_MISS for item in result)
    assert all(item.candidate_hit is False for item in result)
    assert all("非漏项" in item.note for item in result)
    assert all(item.evidence_text == "" for item in result)


def test_药名兜底未命中不造候选不判漏项():
    entry = CatalogEntry(drug_code="XJ01", generic_name="维生素B₂片", alias=["维生素B2"])
    result = fallback_resolve_drug_candidates(["根本不在目录里的药"], [entry])
    assert result.candidates == []
    assert result.source == SOURCE_RULE


def test_药名兜底多候选拒歧义不猜规格():
    catalog = [
        CatalogEntry(drug_code="XJ01", generic_name="同药片", spec="5mg"),
        CatalogEntry(drug_code="XJ02", generic_name="同药片", spec="10mg"),
    ]
    result = fallback_resolve_drug_candidates(["同药片"], catalog)
    assert {item.drug_code for item in result.candidates} == {"XJ01", "XJ02"}
    assert all("拒歧义" in item.note for item in result.candidates)


def test_兜底丢弃模型与规则的数值槽_only_keeps_evidence():
    result = fallback_extract_elements(_turns("自己先付五成"), ["prepay_ratio"])
    item = result[0]
    assert item.candidate_hit is True
    assert item.evidence_text == "自己先付五成"
    assert "50" not in item.evidence_text, "规则换算出的 50% 不得写进证据"
    assert item.verdict == VERDICT_UNKNOWN
    assert "value" not in FallbackElementVerdict.model_fields


# ---------------------------------------------------------------------------
# 人工否决回写：模型说 → 人改
# ---------------------------------------------------------------------------


def test_人工否决回写三条路径中的第三条():
    store = AuditStore()
    call = record_fallback_call(
        store,
        "classify_roles",
        {"turns": [{"spk": "SPK0", "text": "每次两片"}]},
        "MODEL_TIMEOUT",
    )
    assert call.model_name == FALLBACK_MODEL_NAME
    assert call.error_code == "MODEL_TIMEOUT"

    updated = apply_human_override(
        call.call_id,
        "药师甲",
        store=store,
        original={"role": "pharmacist"},
        revised={"role": "patient"},
        note="现场核对后改判",
    )
    assert updated.human_overridden is True
    assert updated.override is not None
    assert updated.override.reviewer == "药师甲"
    assert updated.override.original == {"role": "pharmacist"}
    assert updated.override.revised == {"role": "patient"}
    assert updated.override.note == "现场核对后改判"

    fetched = store.get(call.call_id)
    assert fetched.human_overridden is True
    assert fetched.override is not None and fetched.override.reviewer == "药师甲"
    # 原始调用事实不被改判覆盖
    assert fetched.model_name == call.model_name
    assert fetched.input_hash == call.input_hash
    assert fetched.error_code == call.error_code
