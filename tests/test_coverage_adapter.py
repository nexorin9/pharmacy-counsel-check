"""Task 25：医保参数缺失/未生效就是产品行为（恒未判定 + 阻断写回）。"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import pytest

from pharmcounsel.errors import CoverageParamMissing, CoverageParamNotEffective
from pharmcounsel.ingest.coverage import CoverageAdapter
from pharmcounsel.models import VERDICT_UNKNOWN, CoverageParam

SAMPLES = Path(__file__).resolve().parent / "samples"
KNOWN_CODE = "XJ0102KFXCPC025SH000456"
DISPENSE_TIME = datetime(2026, 11, 20, 9, 13, 40)


def test_正常取参_比例版本与生效日期进快照():
    adapter = CoverageAdapter.from_csv(SAMPLES / "insurance_params_sample.csv")
    param = adapter.get(KNOWN_CODE, DISPENSE_TIME)
    assert param.pre_pay_ratio == 0.10
    assert param.param_version == "2026-Q3"
    assert param.effective_date == date(2026, 7, 1)


def test_缺失该drug_code_恒未判定并阻断写回():
    adapter = CoverageAdapter.from_csv(SAMPLES / "insurance_params_sample.csv")
    with pytest.raises(CoverageParamMissing) as excinfo:
        adapter.get("NOT_IN_TABLE", DISPENSE_TIME)
    assert excinfo.value.code == "COVERAGE_PARAM_MISSING"

    resolution = adapter.resolve("NOT_IN_TABLE", DISPENSE_TIME)
    assert resolution.verdict == VERDICT_UNKNOWN
    assert resolution.writeback_blocked is True
    assert resolution.param is None
    assert resolution.reason == "COVERAGE_PARAM_MISSING"


def test_参数未生效_报COVERAGE_PARAM_NOT_EFFECTIVE():
    adapter = CoverageAdapter(
        {
            KNOWN_CODE: CoverageParam(
                drug_code=KNOWN_CODE,
                pre_pay_ratio=0.10,
                param_version="2027-Q1",
                effective_date=date(2027, 1, 1),
            )
        }
    )
    with pytest.raises(CoverageParamNotEffective) as excinfo:
        adapter.get(KNOWN_CODE, DISPENSE_TIME)
    error = excinfo.value
    assert error.code == "COVERAGE_PARAM_NOT_EFFECTIVE"
    assert error.context["effective_date"] == "2027-01-01"
    assert error.context["param_version"] == "2027-Q1"

    resolution = adapter.resolve(KNOWN_CODE, DISPENSE_TIME)
    assert resolution.verdict == VERDICT_UNKNOWN
    assert resolution.writeback_blocked is True
    assert resolution.reason == "COVERAGE_PARAM_NOT_EFFECTIVE"


def test_模型给的错误数值一律丢弃():
    adapter = CoverageAdapter.from_csv(SAMPLES / "insurance_params_sample.csv")
    param = adapter.get(KNOWN_CODE, DISPENSE_TIME, model_ratio=0.99)
    assert param.pre_pay_ratio == 0.10, "只认参数表 10%，模型给的 99% 必须丢弃"

    with pytest.raises(CoverageParamMissing) as excinfo:
        adapter.get("NOT_IN_TABLE", DISPENSE_TIME, model_ratio=0.99)
    assert excinfo.value.context["discarded_model_ratio"] == 0.99

    resolution = adapter.resolve("NOT_IN_TABLE", DISPENSE_TIME, model_ratio=0.99)
    assert resolution.discarded_model_ratio == 0.99
    assert resolution.param is None


def test_生效当日可用且字符串时间兼容():
    adapter = CoverageAdapter(
        {KNOWN_CODE: CoverageParam(drug_code=KNOWN_CODE, pre_pay_ratio=0.1, effective_date=date(2026, 11, 20))}
    )
    assert adapter.get(KNOWN_CODE, "2026-11-20 09:13:40").pre_pay_ratio == 0.1
    with pytest.raises(CoverageParamNotEffective):
        adapter.get(KNOWN_CODE, "2026-11-19")
