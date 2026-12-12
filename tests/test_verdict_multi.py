"""Task 31：多笔同窗归属与逐笔要素合并的行为断言。"""

from __future__ import annotations

from datetime import datetime

import pytest

from pharmcounsel.errors import DispenseAmbiguous
from pharmcounsel.models import (
    DispenseRecord,
    DrugExpectation,
    RecordingMeta,
    Turn,
)
from pharmcounsel.verdict import DispenseContext
from pharmcounsel.verdict.multi import (
    CrossEvidenceError,
    assert_no_cross_borrowing,
    attribute_multi,
    merge_verdicts,
    overlap_groups,
)


def _record(no: str, at: str, window: str = "W01", name: str = "头孢呋辛酯片") -> DispenseRecord:
    return DispenseRecord(
        dispense_no=no, drug_name=name, insurance_class="乙类",
        window_id=window, dispense_time=at,
    )


def _turn(turn_id: str, start_ms: int, text: str) -> Turn:
    return Turn(turn_id=turn_id, spk="SPK0", start_ms=start_ms, end_ms=start_ms + 1500, text=text)


def _recording(started_at: datetime | None = None) -> RecordingMeta:
    return RecordingMeta(
        window_id="W01",
        started_at=started_at or datetime(2026, 11, 20, 9, 0, 0),
    )


def test_单笔归属与逐笔判定():
    record = _record("FY-A", "2026-11-20 09:00:00")
    turns = [_turn("t0", 60000, "每次两片")]
    result = merge_verdicts(attribute_multi(turns, [record], _recording()))
    assert len(result.bundles) == 1
    assert [turn.turn_id for turn in result.bundles[0].turns] == ["t0"]
    assert result.unattributed_count == 0
    assert len(result.bundles[0].verdicts) == 7
    assert result.bundles[0].summary["total"] == 7


def test_多笔按时间窗切分且逐笔不串证据():
    first = _record("FY-A", "2026-11-20 09:00:00", name="药甲")
    second = _record("FY-B", "2026-11-20 09:05:00", name="药乙")
    turns = [_turn("t0", 60000, "每次两片"), _turn("t1", 360000, "每天一次")]

    def factory(record: DispenseRecord) -> DispenseContext:
        return DispenseContext(
            record=record,
            expectation=DrugExpectation(drug_code=record.drug_code, dose_value=2, dose_unit="片"),
            pharmacist_turns=[t for t in turns if t.start_ms == (60000 if record.dispense_no == "FY-A" else 360000)],
            role_note="OK",
        )

    result = merge_verdicts(attribute_multi(turns, [first, second], _recording()), ctx_factory=factory)
    bundle_a = result.bundle_for("FY-A")
    bundle_b = result.bundle_for("FY-B")
    assert bundle_a is not None and bundle_b is not None
    assert [turn.turn_id for turn in bundle_a.turns] == ["t0"]
    assert [turn.turn_id for turn in bundle_b.turns] == ["t1"]
    assert_no_cross_borrowing(result.bundles)

    # 人为把 B 的证据换成 A 的原话，必须被守卫挡住
    poisoned = bundle_b.verdicts[0].model_copy(update={"evidence_text": "每次两片"})
    bundle_b.verdicts[0] = poisoned
    with pytest.raises(CrossEvidenceError):
        assert_no_cross_borrowing(result.bundles)


def test_时间窗重叠超过两笔拒绝自动匹配():
    records = [
        _record("FY-A", "2026-11-20 09:00:00"),
        _record("FY-B", "2026-11-20 09:01:00"),
        _record("FY-C", "2026-11-20 09:02:00"),
    ]
    assert len(overlap_groups(records, _recording())) == 1
    with pytest.raises(DispenseAmbiguous) as excinfo:
        attribute_multi([_turn("t0", 120000, "每次两片")], records, _recording())
    assert "FY-A" in str(excinfo.value) and "FY-C" in str(excinfo.value)
    assert excinfo.value.code == "DISPENSE_AMBIGUOUS"


def test_边界话轮未归属时留痕不静默丢弃():
    record = _record("FY-A", "2026-11-20 09:00:00")
    started = datetime(2026, 11, 20, 8, 59, 0)
    turns = [
        _turn("early", 30000, "这是之前的咨询"),      # 08:59:30，早于发药
        _turn("boundary", 60000, "这是您的药"),       # 09:00:00，正好落在发药时刻
    ]
    result = attribute_multi(turns, [record], _recording(started))
    assert result.unattributed_count == 1
    assert [turn.turn_id for turn in result.unattributed] == ["early"]
    assert [turn.turn_id for turn in result.bundles[0].turns] == ["boundary"]


def test_另一窗口不发药笔不会串入():
    in_window = _record("FY-A", "2026-11-20 09:00:00", window="W01")
    other_window = _record("FY-B", "2026-11-20 09:00:00", window="W99")
    result = attribute_multi([_turn("t0", 30000, "每次两片")], [in_window, other_window], _recording())
    assert [bundle.record.dispense_no for bundle in result.bundles] == ["FY-A"]
