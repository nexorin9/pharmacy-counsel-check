"""竖切验证：真实形态输入 → 要素判定 → 可核对产物。

这些用例守的是「取数 → 对齐 → 归属 → 判定 → 产物」这条主路径，
以及三条不可退让的规矩：
1. 未判定不等于漏项；
2. 不适用不等于未判定（甲类药不该被「乙类先行自付比例」卡住写回）；
3. 医保口径只认参数表，发药明细里那一列不算数。
"""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from pharmcounsel.cli import main
from pharmcounsel.errors import IngestSchemaError
from pharmcounsel.ingest import load_catalog, load_sample_bundle
from pharmcounsel.ingest.turns_json import parse_turns
from pharmcounsel.ingest.xlsx_dispense import read_dispense_xlsx
from pharmcounsel.models import VERDICT_CONFLICT, VERDICT_HIT, VERDICT_MISS, VERDICT_UNKNOWN
from pharmcounsel.pipeline import run_check

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SAMPLES = PROJECT_ROOT / "tests" / "samples"
EXPECTATIONS = PROJECT_ROOT / "config" / "drug_expectations.csv"


@pytest.fixture(scope="module")
def result():
    return run_check(SAMPLES, EXPECTATIONS)


def _verdict(result, dispense_no, element_id):
    for verdict in result.verdicts:
        if verdict.dispense_no == dispense_no and verdict.element_id == element_id:
            return verdict
    raise AssertionError(f"没有 {dispense_no} 的 {element_id} 判定")


# ---------------------------------------------------------------------------
# 取数
# ---------------------------------------------------------------------------


def test_合并表头被正确识别_脏行被跳过并记原因():
    records, skipped = read_dispense_xlsx(SAMPLES / "pharmacy_dispense_sample.xlsx")
    assert len(records) == 5, "5 行有效发药明细"
    assert [row.reason for row in skipped] == ["MISSING_DISPENSE_NO", "BAD_DISPENSE_TIME"]
    assert "发药单号" in skipped[0].detail
    assert "待补录" in skipped[1].detail


def test_目录按GB18030回退读取_生僻字不丢():
    catalog = load_catalog(SAMPLES / "drug_catalog_sample.csv")
    names = [entry.generic_name for entry in catalog]
    assert "维生素B₂片" in names, "GB18030 下的下标 ₂ 必须原样读出"
    entry = next(e for e in catalog if e.generic_name == "维生素B₂片")
    assert entry.brand_names == ["核黄素片"]
    assert entry.alias == ["维生素B2", "维生素B₂"]


def test_目录缺列时明确报错而不是填空():
    broken = PROJECT_ROOT / "tests" / "samples" / "_broken_catalog.csv"
    broken.write_text("drug_code,generic_name\nX1,测试药\n", encoding="utf-8")
    try:
        with pytest.raises(IngestSchemaError) as excinfo:
            from pharmcounsel.ingest.csv_tables import load_coverage_params

            load_coverage_params(broken)
        assert "缺必需列" in str(excinfo.value)
    finally:
        broken.unlink()


def test_转写结果按秒解析_说话人可用():
    bundle = load_sample_bundle(SAMPLES, EXPECTATIONS)
    assert bundle.turns.time_unit == "s"
    assert bundle.turns.speaker_available is True
    assert len(bundle.turns.turns) == 19
    assert not bundle.turns.rejections


def test_句级时间戳乱序被拒而不是静默排序():
    payload = {
        "asr_response": {
            "duration": 10.0,
            "segments": [
                {"start": 0.0, "end": 2.0, "text": "第一句", "speaker": "SPK0"},
                {"start": 5.0, "end": 7.0, "text": "第二句", "speaker": "SPK0"},
                {"start": 3.0, "end": 4.0, "text": "乱序句", "speaker": "SPK0"},
            ],
        }
    }
    parsed = parse_turns(payload)
    assert [t.text for t in parsed.turns] == ["第一句", "第二句"]
    assert [r.reason for r in parsed.rejections] == ["TURN_OUT_OF_ORDER"]


def test_毫秒单位被识别_不会与秒串位():
    payload = {
        "asr_response": {
            "duration": 10.0,
            "segments": [{"start": 0, "end": 2000, "text": "一句", "speaker": "SPK0"}],
        }
    }
    parsed = parse_turns(payload)
    assert parsed.time_unit == "ms"
    assert parsed.turns[0].end_ms == 2000


def test_不带说话人时明确标记_不让整段当药师说话():
    payload = {
        "asr_response": {
            "duration": 10.0,
            "segments": [{"start": 0.0, "end": 2.0, "text": "一句"}],
        }
    }
    parsed = parse_turns(payload)
    assert parsed.speaker_available is False
    assert any("ASR_NO_SPEAKER" in w for w in parsed.warnings)


# ---------------------------------------------------------------------------
# 归属与判定
# ---------------------------------------------------------------------------


def test_话轮按时间窗归到各笔_另一窗口不串味(result):
    per_dispense = result.per_dispense
    assert "FY20261120006" in per_dispense, "W05 的那一笔也在册"
    assert per_dispense["FY20261120006"]["unknown"] == 7, "没有话轮覆盖 ⇒ 全部未判定"
    assert per_dispense["FY20261120001"]["hit"] == 3


def test_命中漏项冲突各出一例(result):
    assert _verdict(result, "FY20261120002", "frequency").verdict == VERDICT_HIT
    assert _verdict(result, "FY20261120002", "same_class").verdict == VERDICT_MISS
    conflict = _verdict(result, "FY20261120002", "course")
    assert conflict.verdict == VERDICT_CONFLICT
    assert "配置 7 天" in conflict.note


def test_每条判定都带条款依据与原话秒数(result):
    for verdict in result.verdicts:
        assert verdict.basis_ref, f"{verdict.element_id} 缺依据"
        assert "第" in verdict.basis_ref, f"依据要落到条款：{verdict.basis_ref}"
        if verdict.verdict == VERDICT_HIT:
            assert verdict.evidence_text, f"{verdict.dispense_no} {verdict.element_id} 命中却没有原话"
            assert verdict.evidence_start_ms is not None


def test_未判定不计作漏项(result):
    unknown = _verdict(result, "FY20261120004", "prepay_ratio")
    assert unknown.verdict == VERDICT_UNKNOWN
    assert unknown.note == "COVERAGE_PARAM_MISSING"
    assert unknown.applicable is True, "参数缺失属「判不了」，要阻断写回"


def test_不适用不阻断写回(result):
    not_applicable = _verdict(result, "FY20261120001", "prepay_ratio")
    assert not_applicable.verdict == VERDICT_UNKNOWN
    assert not_applicable.applicable is False, "甲类药没有先行自付比例这一说"
    assert result.per_dispense["FY20261120001"]["writeback_ready"] is True


def test_存在适用未判定项时写回被阻断(result):
    assert result.per_dispense["FY20261120004"]["writeback_ready"] is False
    assert result.per_dispense["FY20261120002"]["writeback_ready"] is True


def test_医保比例只认参数表_不认发药明细那一列():
    from pharmcounsel.models import CoverageParam, DispenseRecord, Turn
    from pharmcounsel.verdict import DispenseContext, judge_dispense

    record = DispenseRecord(
        dispense_no="FY-X",
        drug_code="XJ0102KFXCPC025SH000456",
        drug_name="头孢呋辛酯片",
        insurance_class="乙类",
        pre_pay_ratio=0.50,  # 导出文件里这一列是错的
        window_id="W01",
        dispense_time="2026-11-20 09:00:00",
    )
    ctx = DispenseContext(
        record=record,
        coverage_param=CoverageParam(
            drug_code=record.drug_code, pre_pay_ratio=0.10, param_version="2026-Q3"
        ),
        pharmacist_turns=[Turn(turn_id="t0", spk="SPK0", start_ms=0, end_ms=1000, text="自己先付一成")],
        role_note="OK",
    )
    verdict = next(v for v in judge_dispense(ctx) if v.element_id == "prepay_ratio")
    assert verdict.verdict == VERDICT_HIT, verdict.note
    assert "10%" in verdict.note, "应按参数表的 10% 判定，不是明细里的 50%"


def test_比例与参数表不符判冲突():
    from pharmcounsel.models import CoverageParam, DispenseRecord, Turn
    from pharmcounsel.verdict import DispenseContext, judge_dispense

    record = DispenseRecord(
        dispense_no="FY-Y",
        drug_code="XJ0102KFXCPC025SH000456",
        drug_name="头孢呋辛酯片",
        insurance_class="乙类",
        window_id="W01",
        dispense_time="2026-11-20 09:00:00",
    )
    ctx = DispenseContext(
        record=record,
        coverage_param=CoverageParam(
            drug_code=record.drug_code, pre_pay_ratio=0.10, param_version="2026-Q3"
        ),
        pharmacist_turns=[Turn(turn_id="t0", spk="SPK0", start_ms=0, end_ms=1000, text="自己先付三成")],
        role_note="OK",
    )
    verdict = next(v for v in judge_dispense(ctx) if v.element_id == "prepay_ratio")
    assert verdict.verdict == VERDICT_CONFLICT
    assert "30%" in verdict.note and "10%" in verdict.note


# ---------------------------------------------------------------------------
# 产物
# ---------------------------------------------------------------------------


def test_核对表落盘_每笔七条_列齐(tmp_path):
    out = tmp_path / "verdicts.csv"
    assert main(["check", "--sample", str(SAMPLES), "--out", str(out), "--expectations", str(EXPECTATIONS), "--quiet"]) == 0
    raw = out.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf"), "Excel 友好：BOM 头"
    with out.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 35, "5 笔 × 7 要素"
    for column in ("dispense_no", "element_id", "verdict", "basis_ref", "evidence_start_s", "writeback_ready"):
        assert column in rows[0]
    assert {row["element_id"] for row in rows} == {
        "dose", "frequency", "course", "storage", "same_class", "insurance_class", "prepay_ratio",
    }


def test_核对表不落患者可识别字段(tmp_path):
    out = tmp_path / "verdicts.csv"
    main(["check", "--sample", str(SAMPLES), "--out", str(out), "--expectations", str(EXPECTATIONS), "--quiet"])
    text = out.read_text(encoding="utf-8-sig")
    for banned in ("姓名", "证件号", "身份证", "住院号", "患者名"):
        assert banned not in text


def test_跑批结果可复现(tmp_path):
    first = tmp_path / "a.csv"
    second = tmp_path / "b.csv"
    main(["check", "--sample", str(SAMPLES), "--out", str(first), "--expectations", str(EXPECTATIONS), "--quiet"])
    main(["check", "--sample", str(SAMPLES), "--out", str(second), "--expectations", str(EXPECTATIONS), "--quiet"])
    assert first.read_bytes() == second.read_bytes()
