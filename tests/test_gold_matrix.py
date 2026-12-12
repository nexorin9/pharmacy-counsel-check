"""混淆矩阵计算、门槛断言与报告产物测试。

矩阵数字用一组显式的期望/实际对来验证，不读真实 gold 也不写死「通过」的假数字。
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Iterator

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def workdir() -> Iterator[Path]:
    """在工作区内造临时目录，避开系统临时目录的沙箱限制。"""
    base = ROOT / "out"
    base.mkdir(parents=True, exist_ok=True)
    path = Path(tempfile.mkdtemp(prefix=f"qa-{uuid.uuid4().hex[:8]}-", dir=str(base)))
    yield path
    shutil.rmtree(path, ignore_errors=True)


def _load_script(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


gm = _load_script("run_gold_matrix")


def _row(line_no, element_id, expected, actual, source=gm.SOURCE_PRODUCT):
    return gm.CompareRow(
        case_id=f"C{line_no}",
        line_no=line_no,
        element_id=element_id,
        expected=expected,
        actual=actual,
        source=source,
        note="test-row",
    )


def test_混淆矩阵三数按口径精确计算():
    rows = [
        _row(1, "dose", "hit", "hit"),
        _row(2, "frequency", "hit", "hit"),
        _row(3, "course", "hit", "miss"),
        _row(4, "storage", "miss", "hit"),
        _row(5, "course", "miss", "conflict"),
        _row(6, "dose", "hit", "unknown"),
        _row(7, "same_class", "unknown", "unknown"),
        _row(8, "dose", "unknown", "hit"),
    ]
    metrics = gm.compute_metrics(rows)
    assert (metrics.tp, metrics.fp, metrics.fn, metrics.tn) == (2, 1, 1, 1)
    assert metrics.rejections == 2
    assert metrics.expected_unknown_misjudged == 1
    assert metrics.precision == pytest.approx(2 / 3)
    assert metrics.recall == pytest.approx(2 / 3)
    assert metrics.rejection_rate == pytest.approx(0.25)
    assert [row.outcome for row in rows] == [
        "TP", "TP", "FN", "FP", "TN", "REJECT", "REJECT", "EXPECTED_REJECT_BUT_VERDICT",
    ]


def test_拒判不计作错误_改变的是分母不是错误数():
    judged = gm.compute_metrics(
        [
            _row(1, "dose", "hit", "hit"),
            _row(2, "dose", "hit", "unknown"),
        ]
    )
    assert judged.fn == 0
    assert judged.recall == pytest.approx(1.0)
    assert judged.rejections == 1
    assert judged.rejection_rate == pytest.approx(0.5)


def test_门槛未达标时写明差在哪些规则():
    rows = [
        _row(1, "insurance_class", "miss", "hit"),
        _row(2, "prepay_ratio", "miss", "hit"),
        _row(3, "dose", "hit", "miss"),
        _row(4, "dose", "hit", "hit"),
    ]
    metrics = gm.compute_metrics(rows)
    failures = gm.check_thresholds(metrics, rows)
    assert metrics.precision == pytest.approx(1 / 3)
    assert metrics.recall == pytest.approx(0.5)
    assert len(failures) == 2
    assert "insurance_class" in failures[0] and "prepay_ratio" in failures[0]
    assert "dose" in failures[1]


def test_门槛达标时无失败项():
    rows = [_row(i, "dose", "hit", "hit") for i in range(1, 20)]
    rows.append(_row(20, "course", "miss", "miss"))
    metrics = gm.compute_metrics(rows)
    assert metrics.precision == pytest.approx(1.0)
    assert metrics.recall == pytest.approx(1.0)
    assert gm.check_thresholds(metrics, rows) == []


def test_夹具加载保留行号并归一化三种期望写法(workdir):
    target = workdir / "cases.jsonl"
    rows = [
        {"case_id": "G1-dose", "expected_verdict": "hit", "input": {"dispense_no": "A"}},
        {"case_id": "G2", "element_id": "course", "expected_verdict": "未判定", "input": {"dispense_no": "B"}},
        {
            "case_id": "G3",
            "expected_verdict": {"frequency": "miss", "dose": "conflict"},
            "input": {"dispense_no": "C"},
        },
        "{bad json",
    ]
    target.write_text("\n".join(json.dumps(row, ensure_ascii=False) if isinstance(row, dict) else row for row in rows) + "\n", encoding="utf-8")
    cases, warnings = gm.load_gold_cases(target)
    assert [case.line_no for case in cases] == [1, 2, 3]
    assert cases[0].expected == {"dose": "hit"}
    assert cases[1].expected == {"course": "unknown"}
    assert cases[2].expected == {"frequency": "miss", "dose": "conflict"}
    assert any("JSON 解析失败" in warning for warning in warnings)


def test_报告含三数误判清单来源与基线对比段(workdir):
    demo_gold = workdir / "cases.jsonl"
    gm._write_demo_gold(demo_gold)
    cases, warnings = gm.load_gold_cases(demo_gold)
    assert not warnings
    result = gm.run_matrix(cases)
    text = gm.render_report(
        result,
        source_label="测试夹具",
        thresholds=gm.check_thresholds(result.product_metrics, result.product_rows),
    )
    assert "| 本产品判定内核 |" in text
    assert "| 夹具行号 | case_id | element_id | 期望 | 实际 | 判定来源 | 结论 | 说明 |" in text
    assert "| product | REJECT |" in text or "| baseline | FP |" in text
    assert "基线对比段" in text
    assert "多拒判的误判" in text
    assert f"{result.product_metrics.precision:.3f}" in text


def test_脚本入口_演示夹具写报告(workdir):
    missing_gold = workdir / "no-gold.jsonl"
    out = workdir / "matrix.md"
    code = gm.main(["--gold", str(missing_gold), "--out", str(out), "--strict-demo"])
    assert code == 0
    text = out.read_text(encoding="utf-8")
    assert "非人工金标准" in text
    assert "precision" in text and "recall" in text and "拒判率" in text


def test_脚本入口_真实金标准未达标退出码非零(workdir):
    gold = workdir / "gold.jsonl"
    cases = [
        {
            "case_id": "G1-dose",
            "element_id": "dose",
            "expected_verdict": "hit",
            "input": {"dispense_no": "A", "pharmacist_turns": ["拿好，这是阿莫西林胶囊。"]},
        },
        {
            "case_id": "G2-insurance_class",
            "element_id": "insurance_class",
            "expected_verdict": "miss",
            "input": {"dispense_no": "B", "insurance_class": "乙类", "pharmacist_turns": ["这是乙类的。"]},
        },
    ]
    gold.write_text("\n".join(json.dumps(c, ensure_ascii=False) for c in cases) + "\n", encoding="utf-8")
    out = workdir / "matrix.md"
    code = gm.main(["--gold", str(gold), "--out", str(out)])
    assert code == 1
    text = out.read_text(encoding="utf-8")
    assert "**未达标**" in text
    assert "dose" in text and "insurance_class" in text
