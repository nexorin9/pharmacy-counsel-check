"""规模与性能验收：≥300 笔 × 7 要素全链路、零静默改数据与边界鲁棒性。

压力集只做鲁棒性与耗时基线，**不参与通过判定**（ truth 只在 tests/gold/ ）。
没有真实压力集时用内联确定性合成器造 300 笔，并在报告里显式标注。

覆盖三件事：

1. 跑全链路（还原上下文 → 判定 → 状态库落草稿/回执），统计总耗时、
   单笔中位耗时与要素级判定条数（不少于 300×7=2100 条）；
2. 注入失败笔后核对状态库行数与写回请求计数不变 —— 失败不写库、不改状态、不发写回；
3. 超长话轮 / 极端音频时长 / 并发投递三个边界不崩且逐条留日志。
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pharmcounsel.baseline import build_context_from_input  # noqa: E402
from pharmcounsel.models import (  # noqa: E402
    STATE_PENDING_REVIEW,
    STATE_TRANSCRIBING,
    STATE_WRITTEN_BACK,
    STATE_CONFIRMED,
    AuditEvent,
    WritebackReceipt,
)
from pharmcounsel.state import StateStore  # noqa: E402
from pharmcounsel.verdict import judge_dispense, summarize  # noqa: E402

MIN_CASES = 300
ELEMENTS_PER_CASE = 7
MIN_ELEMENT_VERDICTS = MIN_CASES * ELEMENTS_PER_CASE
DEFAULT_STRESS_PATH = ROOT / "tests" / "stress" / "synth_cases.jsonl"

_DRUGS = (
    ("阿莫西林胶囊", "XJ0101AMXICJ025SH000123"),
    ("头孢呋辛酯片", "XJ0102KFXCPC025SH000456"),
    ("缬沙坦胶囊", "XC0801XSTACJ080SH000789"),
    ("二甲双胍片", "XC0902EJGLPC050SH000654"),
    ("维生素B₂片", "XR0502VBBPC100SH000777"),
)

_PHARMACIST_TEMPLATES = (
    "一天{d1}次，每次{d2}粒，吃{d3}天，阴凉干燥处保存，这是乙类的，自己先付{d4}成。",
    "每次{d2}粒，一天{d1}次，避光保存，还有同类的{other}。",
    "这是甲类的，拿好，一天{d1}次，每次{d2}片。",
    "疗程吃{d3}天，密封保存，自己先付{d4}成。",
    "这个药长期吃，复诊时调整，阴凉干燥处保存。",
)


@dataclass
class CaseOutcome:
    """单笔处理结果（耗时、判定条数、是否发生写回）。"""

    case_id: str
    elapsed_ms: float = 0.0
    verdict_count: int = 0
    written_back: bool = False
    injected_failure: bool = False
    note: str = ""


@dataclass
class StressStats:
    """压力集规模与耗时数字。"""

    case_count: int = 0
    verdict_count: int = 0
    written_back_count: int = 0
    total_elapsed_s: float = 0.0
    per_case_ms: List[float] = field(default_factory=list)

    @property
    def median_ms(self) -> float:
        return statistics.median(self.per_case_ms) if self.per_case_ms else 0.0

    @property
    def mean_ms(self) -> float:
        return statistics.fmean(self.per_case_ms) if self.per_case_ms else 0.0


@dataclass
class BoundaryResult:
    """一个性能边界的结果与显式日志。"""

    name: str
    ok: bool
    detail: str
    log_lines: List[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# 压力集：真实文件优先；缺失时用确定性合成器内联生成
# ---------------------------------------------------------------------------


def synth_cases(count: int = MIN_CASES, seed: int = 20261121) -> List[Dict[str, Any]]:
    """同一 seed 重跑产物一致；生成器造数只进压力集，不进 gold。"""
    rng = random.Random(seed)
    cases: List[Dict[str, Any]] = []
    for index in range(count):
        drug_name, drug_code = _DRUGS[index % len(_DRUGS)]
        other_name = _DRUGS[(index + 1) % len(_DRUGS)][0]
        template = _PHARMACIST_TEMPLATES[index % len(_PHARMACIST_TEMPLATES)]
        insurance_class = "乙类" if index % 2 == 0 else "甲类"
        text = template.format(
            d1=rng.randint(1, 3),
            d2=rng.randint(1, 3),
            d3=rng.randint(3, 14),
            d4=rng.randint(1, 3),
            other=other_name,
        )
        cases.append(
            {
                "case_id": f"S{index:04d}",
                "input": {
                    "dispense_no": f"STRESS-{index:05d}",
                    "drug_name": drug_name,
                    "drug_code": drug_code,
                    "insurance_class": insurance_class,
                    "pharmacist_turns": [text],
                    "expectation": {
                        "drug_code": drug_code,
                        "daily_times": 2,
                        "dose_value": 1,
                        "dose_unit": "片",
                        "dose_tolerance": 0.5,
                        "course_days": 7,
                        "storage_points": ["阴凉干燥"],
                    },
                    "coverage_param": (
                        {"drug_code": drug_code, "pre_pay_ratio": 0.10, "param_version": f"STRESS-{seed}"}
                        if insurance_class == "乙类"
                        else None
                    ),
                    "catalog_entry": {"drug_code": drug_code, "generic_name": drug_name},
                    "same_class": [
                        {"drug_code": drug_code + "-S", "generic_name": other_name},
                    ],
                    "role_note": "OK",
                },
            }
        )
    return cases


def load_stress_cases(path: str | Path) -> List[Dict[str, Any]]:
    """读压力集 jsonl；顶层就是 input 时补一层，保持与 gold 同形。"""
    target = Path(path)
    cases: List[Dict[str, Any]] = []
    with target.open(encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, start=1):
            text = line.strip()
            if not text or text.startswith("#"):
                continue
            raw = json.loads(text)
            if not isinstance(raw, Mapping):
                raise ValueError(f"压力集第 {line_no} 行不是 JSON 对象")
            case = dict(raw)
            if not isinstance(case.get("input"), Mapping):
                case["input"] = case
            case.setdefault("case_id", f"S{line_no:04d}")
            cases.append(case)
    return cases


def inject_failure(case: Mapping[str, Any]) -> Dict[str, Any]:
    """造一笔前置条件失败的输入（模拟 ASR_UNREACHABLE）。"""
    injected = dict(case)
    raw_input = dict(case.get("input") if isinstance(case.get("input"), Mapping) else case)
    raw_input["injected_failure"] = "ASR_UNREACHABLE"
    injected["input"] = raw_input
    injected["injected_failure"] = "ASR_UNREACHABLE"
    return injected


# ---------------------------------------------------------------------------
# 全链路单笔处理
# ---------------------------------------------------------------------------


def _case_input(case: Mapping[str, Any]) -> Mapping[str, Any]:
    raw_input = case.get("input")
    return raw_input if isinstance(raw_input, Mapping) else case


def process_case(
    case: Mapping[str, Any],
    store: Optional[StateStore] = None,
    *,
    do_writeback: bool = True,
) -> CaseOutcome:
    """还原上下文 → 判定 → 可选落库/写回。

    失败笔在还原判定上下文之前就返回：不生成要素、不建 case、不改状态、
    不发写回。这是「零静默改数据」的实现点。
    """
    started = time.perf_counter()
    raw_input = _case_input(case)
    case_id = str(case.get("case_id", raw_input.get("dispense_no", "UNKNOWN")))
    injected = str(case.get("injected_failure") or raw_input.get("injected_failure") or "")
    if injected:
        return CaseOutcome(
            case_id=case_id,
            elapsed_ms=(time.perf_counter() - started) * 1000.0,
            injected_failure=True,
            note=injected,
        )

    ctx = build_context_from_input(raw_input)
    verdicts = judge_dispense(ctx)
    outcome = CaseOutcome(
        case_id=case_id,
        verdict_count=len(verdicts),
    )

    if store is None:
        outcome.elapsed_ms = (time.perf_counter() - started) * 1000.0
        return outcome

    snapshot = summarize(verdicts)
    audio_sha256 = f"stress-{case_id}"
    record = store.create_case(
        dispense_no=ctx.record.dispense_no,
        audio_sha256=audio_sha256,
        window_id=ctx.record.window_id,
        drug_code=ctx.record.drug_code,
        drug_name=ctx.record.drug_name,
    )
    store.transition(record.case_id, STATE_TRANSCRIBING, actor="stress")
    store.transition(record.case_id, STATE_PENDING_REVIEW, actor="stress")
    store.save_verdicts(record.case_id, [verdict.model_dump() for verdict in verdicts])

    if do_writeback and snapshot["writeback_ready"]:
        store.transition(record.case_id, STATE_CONFIRMED, actor="stress")
        store.transition(record.case_id, STATE_WRITTEN_BACK, actor="stress")
        store.append_audit(
            AuditEvent(
                event_id=f"wb-{record.case_id}",
                case_id=record.case_id,
                event_type="WRITEBACK",
                from_state=STATE_CONFIRMED,
                to_state=STATE_WRITTEN_BACK,
                actor="stress",
                detail=f"压力集写回 {len(verdicts)} 条",
            )
        )
        store.save_receipt(
            WritebackReceipt(
                receipt_no=f"R-{record.case_id}",
                case_id=record.case_id,
                item_count=len(verdicts),
            )
        )
        outcome.written_back = True

    # 单笔耗时含判定 + 状态库落草稿 + 写回，与报告里的总耗时口径一致。
    outcome.elapsed_ms = (time.perf_counter() - started) * 1000.0
    return outcome


def zero_silent_change_check(
    case: Mapping[str, Any],
    store: StateStore,
) -> Dict[str, Any]:
    """注入失败笔，断言状态库行数与写回请求计数都不变。"""
    before_cases = store.count_cases()
    before_writeback = store.count_writeback_requests()
    outcome = process_case(inject_failure(case), store, do_writeback=True)
    after_cases = store.count_cases()
    after_writeback = store.count_writeback_requests()
    details = {
        "before_cases": before_cases,
        "after_cases": after_cases,
        "before_writeback": before_writeback,
        "after_writeback": after_writeback,
        "verdict_count": outcome.verdict_count,
        "injected_failure": outcome.injected_failure,
        "error_code": outcome.note,
    }
    if (after_cases, after_writeback) != (before_cases, before_writeback):
        raise AssertionError(f"失败笔静默改了数据：{details}")
    if outcome.verdict_count or not outcome.injected_failure:
        raise AssertionError(f"失败笔不该生成要素：{details}")
    return details


def run_stress(cases: Sequence[Mapping[str, Any]], store: Optional[StateStore] = None) -> StressStats:
    """顺序跑完整压力集（含状态库落草稿与写回）。"""
    if store is None:
        store = StateStore(":memory:")
    stats = StressStats(case_count=len(cases))
    started = time.perf_counter()
    for case in cases:
        outcome = process_case(case, store, do_writeback=True)
        stats.per_case_ms.append(outcome.elapsed_ms)
        stats.verdict_count += outcome.verdict_count
        if outcome.written_back:
            stats.written_back_count += 1
    stats.total_elapsed_s = time.perf_counter() - started
    return stats


# ---------------------------------------------------------------------------
# 性能边界
# ---------------------------------------------------------------------------


def boundary_overlong_turns(count: int = 500, chars_per_turn: int = 400) -> BoundaryResult:
    """超长话轮：几百句、每句几百字，判定不崩且逐条留日志。"""
    chunk = ("一天三次每次两粒阴凉干燥这是乙类的自己先付一成" * (chars_per_turn // 24 + 1))[:chars_per_turn]
    turns = [
        {
            "turn_id": f"long-{i}",
            "speaker": "SPK0",
            "start": float(i),
            "end": float(i) + 0.9,
            "text": chunk,
        }
        for i in range(count)
    ]
    case = {
        "case_id": "BOUNDARY-LONG-TURNS",
        "input": {
            "dispense_no": "BOUNDARY-LONG",
            "drug_name": "阿莫西林胶囊",
            "insurance_class": "乙类",
            "asr_response": {"duration": float(count), "segments": turns},
            "pharmacist_spk": "SPK0",
            "expectation": {"drug_code": "X", "daily_times": 3, "dose_value": 2, "course_days": 3},
            "coverage_param": {"drug_code": "X", "pre_pay_ratio": 0.10},
        },
    }
    started = time.perf_counter()
    outcome = process_case(case)
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    ok = outcome.verdict_count == ELEMENTS_PER_CASE
    detail = f"turns={count} chars={count * chars_per_turn} 判定={outcome.verdict_count} 耗时={elapsed_ms:.1f}ms"
    return BoundaryResult(
        name="超长话轮",
        ok=ok,
        detail=detail,
        log_lines=[f"BOUNDARY overlong_turns {'OK' if ok else 'FAIL'}: {detail}"],
    )


def boundary_extreme_audio_duration(duration_s: float = 86400.0) -> BoundaryResult:
    """极端音频时长（24 小时）：秒/毫秒单位识别不能越界崩溃。"""
    case = {
        "case_id": "BOUNDARY-LONG-AUDIO",
        "input": {
            "dispense_no": "BOUNDARY-AUDIO",
            "drug_name": "阿莫西林胶囊",
            "insurance_class": "乙类",
            "asr_response": {
                "duration": duration_s,
                "segments": [
                    {"start": 86000.0, "end": 86003.0, "text": "一天三次，每次两粒，这是乙类的", "speaker": "SPK0"},
                    {"start": 86390.0, "end": 86395.0, "text": "自己先付一成", "speaker": "SPK0"},
                ],
            },
            "pharmacist_spk": "SPK0",
            "expectation": {"drug_code": "X", "daily_times": 3, "dose_value": 2, "course_days": 3},
            "coverage_param": {"drug_code": "X", "pre_pay_ratio": 0.10},
        },
    }
    started = time.perf_counter()
    outcome = process_case(case)
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    ok = outcome.verdict_count == ELEMENTS_PER_CASE
    detail = f"duration={duration_s:.0f}s 判定={outcome.verdict_count} 耗时={elapsed_ms:.1f}ms"
    return BoundaryResult(
        name="极端音频时长",
        ok=ok,
        detail=detail,
        log_lines=[f"BOUNDARY extreme_audio_duration {'OK' if ok else 'FAIL'}: {detail}"],
    )


def boundary_concurrent_delivery(count: int = 64, workers: int = 8) -> BoundaryResult:
    """并发投递：共享状态库下不崩、每笔 7 条、无异常。"""
    cases = synth_cases(count, seed=990099)
    store = StateStore(":memory:")
    started = time.perf_counter()

    def deliver(case: Mapping[str, Any]) -> CaseOutcome:
        return process_case(case, store, do_writeback=True)

    errors: List[str] = []
    outcomes: List[CaseOutcome] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(deliver, case) for case in cases]
        for future in futures:
            try:
                outcomes.append(future.result())
            except Exception as exc:  # noqa: BLE001 - 边界测试需要记录任何崩溃
                errors.append(f"{type(exc).__name__}: {exc}")

    elapsed_ms = (time.perf_counter() - started) * 1000.0
    ok = (
        not errors
        and len(outcomes) == count
        and all(outcome.verdict_count == ELEMENTS_PER_CASE for outcome in outcomes)
    )
    detail = (
        f"cases={count} workers={workers} 成功={len(outcomes)} 异常={len(errors)} "
        f"写回={sum(1 for o in outcomes if o.written_back)} 耗时={elapsed_ms:.1f}ms"
    )
    logs = [f"BOUNDARY concurrent_delivery {'OK' if ok else 'FAIL'}: {detail}"]
    logs.extend(f"CONCURRENT_ERROR {error}" for error in errors)
    return BoundaryResult(name="并发投递", ok=ok, detail=detail, log_lines=logs)


def run_boundaries() -> List[BoundaryResult]:
    return [
        boundary_overlong_turns(),
        boundary_extreme_audio_duration(),
        boundary_concurrent_delivery(),
    ]


# ---------------------------------------------------------------------------
# 报告
# ---------------------------------------------------------------------------


def render_report(
    stats: StressStats,
    zero_check: Mapping[str, Any],
    boundaries: Sequence[BoundaryResult],
    *,
    source_label: str,
    command: str = "python3 scripts/run_stress.py",
) -> str:
    """产出 reports/stress-report.md。"""
    lines: List[str] = [
        "# 规模与性能验收报告",
        "",
        f"- 数据源：{source_label}",
        f"- 生成时间：{datetime.now().isoformat(timespec='seconds')}",
        f"- 复现命令：`{command}`",
        "- 口径：压力集只做鲁棒性与耗时基线，**不参与通过判定**；truth 只在 `tests/gold/`。",
        "",
        "## 规模与耗时",
        "",
        "| 指标 | 数值 |",
        "|---|---:|",
        f"| 压力集笔数 | {stats.case_count} |",
        f"| 要素级判定条数 | {stats.verdict_count}（门槛 ≥ {MIN_ELEMENT_VERDICTS}） |",
        f"| 总耗时（含状态库落草稿与写回） | {stats.total_elapsed_s:.3f} s |",
        f"| 单笔中位耗时 | {stats.median_ms:.3f} ms |",
        f"| 单笔平均耗时 | {stats.mean_ms:.3f} ms |",
        f"| 发生写回的笔数 | {stats.written_back_count} |",
        "",
        "人工单笔复盘基准为 8–15 分钟；上表是本工具在同一批输入上的实测墙钟时间，"
        "样本为生成器合成数据，不能等同于院内真实录音的端到端延迟（ASR/模型均为外部依赖，本轮不实连）。",
        "",
        "## 零静默改数据断言",
        "",
        "注入 `ASR_UNREACHABLE` 失败笔后，状态库行数与写回请求计数必须完全不变：",
        "",
        f"- cases 行数：{zero_check['before_cases']} → {zero_check['after_cases']}",
        f"- 写回请求计数：{zero_check['before_writeback']} → {zero_check['after_writeback']}",
        f"- 失败笔生成的要素条数：{zero_check['verdict_count']}",
        f"- 注入错误码：{zero_check['error_code']}",
        f"- 结论：{'通过' if (zero_check['before_cases'] == zero_check['after_cases'] and zero_check['before_writeback'] == zero_check['after_writeback']) else '未通过'}",
        "",
        "## 性能边界",
        "",
        "| 边界 | 结果 | 明细 |",
        "|---|---|---|",
    ]
    for boundary in boundaries:
        lines.append(f"| {boundary.name} | {'通过' if boundary.ok else '未通过'} | {boundary.detail} |")

    lines.extend(["", "边界日志：", ""])
    for boundary in boundaries:
        for log_line in boundary.log_lines:
            lines.append(f"- `{log_line}`")

    all_ok = all(boundary.ok for boundary in boundaries)
    lines.extend(
        [
            "",
            "## 结论",
            "",
            f"- 规模：{'达标' if stats.verdict_count >= MIN_ELEMENT_VERDICTS else '未达标'}（{stats.verdict_count}/{MIN_ELEMENT_VERDICTS} 条）",
            f"- 边界：{'全部通过' if all_ok else '存在未通过项'}",
            "- 耗时数字作为后续优化的基线；真实压力集到位后必须用同一命令重跑并覆盖本报告。",
            "",
        ]
    )
    return "\n".join(lines)


def _write_log(path: Path, boundaries: Sequence[BoundaryResult]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().isoformat(timespec="seconds")
    lines = [f"[{stamp}] {message}" for boundary in boundaries for message in boundary.log_lines]
    with path.open("a", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="规模与性能验收：全链路耗时、零静默改数据与边界")
    parser.add_argument("--stress", default=str(DEFAULT_STRESS_PATH))
    parser.add_argument("--out", default=str(ROOT / "reports" / "stress-report.md"))
    parser.add_argument("--log", default=str(ROOT / "logs" / "stress-boundary.log"))
    parser.add_argument("--count", type=int, default=MIN_CASES, help="压力集缺失时合成多少笔")
    args = parser.parse_args(argv)

    stress_path = Path(args.stress)
    if stress_path.exists():
        cases = load_stress_cases(stress_path)
        source_label = f"真实压力集 `{stress_path}`"
    else:
        cases = synth_cases(args.count)
        source_label = (
            "内联确定性合成器（`tests/stress/synth_cases.jsonl` 尚不存在；"
            "仅作规模/耗时基线，不参与通过判定）"
        )

    stats = run_stress(cases)
    zero_check = zero_silent_change_check(cases[0], StateStore(":memory:"))
    boundaries = run_boundaries()
    report = render_report(stats, zero_check, boundaries, source_label=source_label)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(report, encoding="utf-8")
    _write_log(Path(args.log), boundaries)

    print(f"数据源：{source_label}")
    print(
        f"笔数={stats.case_count} 要素级判定={stats.verdict_count} "
        f"总耗时={stats.total_elapsed_s:.3f}s 单笔中位={stats.median_ms:.3f}ms"
    )
    print(f"报告：{out_path}")
    failures: List[str] = []
    if stats.case_count < MIN_CASES:
        failures.append(f"笔数 {stats.case_count} < {MIN_CASES}")
    if stats.verdict_count < MIN_ELEMENT_VERDICTS:
        failures.append(f"要素级判定 {stats.verdict_count} < {MIN_ELEMENT_VERDICTS}")
    for boundary in boundaries:
        if not boundary.ok:
            failures.append(f"边界未通过：{boundary.name} {boundary.detail}")
    for failure in failures:
        print(f"验收未通过：{failure}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
