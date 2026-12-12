"""压力集规模、零静默改数据与性能边界测试。"""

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

from pharmcounsel.state import StateStore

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


sr = _load_script("run_stress")


def test_合成器确定性_同一seed产物一致():
    first = sr.synth_cases(12, seed=42)
    second = sr.synth_cases(12, seed=42)
    assert first == second
    assert len(first) == 12
    assert all("input" in case and "dispense_no" in case["input"] for case in first)


def test_全链路规模数字_三百笔乘七要素():
    cases = sr.synth_cases(sr.MIN_CASES)
    stats = sr.run_stress(cases, StateStore(":memory:"))
    assert stats.case_count == 300
    assert stats.verdict_count == 2100
    assert stats.verdict_count >= sr.MIN_ELEMENT_VERDICTS
    assert stats.total_elapsed_s > 0
    assert stats.median_ms > 0
    assert stats.written_back_count > 0


def test_单笔处理默认不写回时状态库只有草稿():
    store = StateStore(":memory:")
    outcome = sr.process_case(sr.synth_cases(1)[0], store, do_writeback=False)
    assert outcome.verdict_count == 7
    assert not outcome.written_back
    assert store.count_cases() == 1
    assert store.count_writeback_requests() == 0


def test_零静默改数据_失败笔不写库不改状态不发写回():
    cases = sr.synth_cases(3)
    store = StateStore(":memory:")
    for case in cases:
        sr.process_case(case, store)
    details = sr.zero_silent_change_check(cases[0], store)
    assert details["before_cases"] == details["after_cases"] == 3
    assert details["before_writeback"] == details["after_writeback"] == 3
    assert details["verdict_count"] == 0
    assert details["error_code"] == "ASR_UNREACHABLE"
    assert len(store.list_cases()) == 3


def test_零静默改数据_断言失败时抛错():
    class LeakyStore(StateStore):
        def __init__(self, db_path=":memory:") -> None:
            super().__init__(db_path)
            self._reads = 0

        def count_cases(self) -> int:
            self._reads += 1
            return super().count_cases() + self._reads

    store = LeakyStore(":memory:")
    with pytest.raises(AssertionError, match="静默改了数据"):
        sr.zero_silent_change_check(sr.synth_cases(1)[0], store)


def test_边界_超长话轮与极端音频时长不崩且有日志():
    long_result = sr.boundary_overlong_turns(count=60, chars_per_turn=120)
    assert long_result.ok
    assert "判定=7" in long_result.detail
    assert long_result.log_lines and "BOUNDARY overlong_turns OK" in long_result.log_lines[0]

    audio_result = sr.boundary_extreme_audio_duration(duration_s=90000.0)
    assert audio_result.ok
    assert "duration=90000s" in audio_result.detail
    assert audio_result.log_lines and "BOUNDARY extreme_audio_duration OK" in audio_result.log_lines[0]


def test_边界_并发投递不崩且有日志():
    result = sr.boundary_concurrent_delivery(count=32, workers=8)
    assert result.ok
    assert "workers=8" in result.detail
    assert "异常=0" in result.detail
    assert any("BOUNDARY concurrent_delivery OK" in line for line in result.log_lines)
    assert not any(line.startswith("CONCURRENT_ERROR") for line in result.log_lines)


def test_报告含规模数字命令与零静默改数据结论():
    cases = sr.synth_cases(sr.MIN_CASES)
    stats = sr.run_stress(cases, StateStore(":memory:"))
    zero = sr.zero_silent_change_check(cases[0], StateStore(":memory:"))
    report = sr.render_report(
        stats,
        zero,
        sr.run_boundaries(),
        source_label="测试夹具",
    )
    assert "python3 scripts/run_stress.py" in report
    assert "单笔中位耗时" in report
    assert "2100" in report
    assert "零静默改数据断言" in report
    assert "**达标**" in report or "达标（2100/2100 条）" in report


def test_脚本入口_生成报告(workdir):
    out = workdir / "stress.md"
    log = workdir / "stress.log"
    code = sr.main(
        [
            "--stress",
            str(workdir / "missing.jsonl"),
            "--out",
            str(out),
            "--log",
            str(log),
        ]
    )
    assert code == 0
    assert "要素级判定条数 | 2100" in out.read_text(encoding="utf-8")
    assert "BOUNDARY concurrent_delivery OK" in log.read_text(encoding="utf-8")


def test_压力集文件加载_顶层input自动补一层(workdir):
    target = workdir / "synth.jsonl"
    payload = [{"dispense_no": "X1", "case_id": "X1", "expected_verdict": "hit"}]
    target.write_text(json.dumps(payload[0], ensure_ascii=False) + "\n", encoding="utf-8")
    cases = sr.load_stress_cases(target)
    assert len(cases) == 1
    assert cases[0]["input"]["dispense_no"] == "X1"
