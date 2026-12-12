"""判定质量对拍：纯关键词表基线 vs 本产品判定内核。

加载 tests/gold/cases.jsonl，用每例的 input 还原判定上下文，让两个判定器
跑同一批输入，再按「要素命中为正类」计算 precision / recall / 拒判率。

统计口径（写死在这里，报告里也会复述）：

* ``hit`` 为正类；``miss`` / ``conflict`` 为可判定的负类；
* 实际判定为 ``unknown`` 或没有结论 ⇒ **拒判**，单独成列，**不计作 FP/FN**；
* 期望本身就是 ``unknown``（应拒判的样本）时不进 precision/recall 分母；
  此时若给出确定结论，记为「应拒判却判定」，单列进误判清单；
* precision = TP/(TP+FP)，recall = TP/(TP+FN)，拒判率 = 拒判数/总比较行数。

门槛：precision ≥ 0.90、recall ≥ 0.85。真实金标准下未达标 ⇒ 退出码非 0，
并在报告里按要素列出差在哪些规则上。
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pharmcounsel.baseline import (  # noqa: E402
    BASELINE_SOURCE,
    ELEMENT_IDS,
    KEYWORD_TABLE,
    baseline_judge,
    build_context_from_input,
)
from pharmcounsel.models import (  # noqa: E402
    VERDICT_CONFLICT,
    VERDICT_HIT,
    VERDICT_MISS,
    VERDICT_UNKNOWN,
    ElementVerdict,
)
from pharmcounsel.verdict import DispenseContext, judge_dispense  # noqa: E402

PRECISION_FLOOR = 0.90
RECALL_FLOOR = 0.85

SOURCE_PRODUCT = "product"
SOURCE_BASELINE = "baseline"

_VERDICT_ALIASES = {
    "命中": VERDICT_HIT,
    "漏项": VERDICT_MISS,
    "未判定": VERDICT_UNKNOWN,
    "拒判": VERDICT_UNKNOWN,
    "冲突": VERDICT_CONFLICT,
    "no verdict": VERDICT_UNKNOWN,
    "无结论": VERDICT_UNKNOWN,
}


@dataclass
class GoldCase:
    """一条金标准夹具（行号保留，误判清单可直接点回源文件）。"""

    case_id: str
    line_no: int
    raw_input: Mapping[str, Any]
    expected: Dict[str, str]
    is_negative: bool = False
    source: str = ""
    annotator_id: str = ""
    warnings: List[str] = field(default_factory=list)


@dataclass
class CompareRow:
    """一条「期望 vs 某个判定器的实际」比较行。"""

    case_id: str
    line_no: int
    element_id: str
    expected: str
    actual: str
    source: str
    note: str = ""
    outcome: str = ""

    @property
    def key(self) -> Tuple[str, int, str]:
        return self.case_id, self.line_no, self.element_id


@dataclass
class MatrixMetrics:
    """混淆矩阵三数及其原始计数。"""

    total: int = 0
    tp: int = 0
    fp: int = 0
    fn: int = 0
    tn: int = 0
    rejections: int = 0
    expected_unknown_misjudged: int = 0

    @property
    def precision(self) -> float:
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else 0.0

    @property
    def recall(self) -> float:
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else 0.0

    @property
    def rejection_rate(self) -> float:
        return self.rejections / self.total if self.total else 0.0


@dataclass
class MatrixResult:
    """两个判定器在同一批夹具上的全部比较行与指标。"""

    product_rows: List[CompareRow] = field(default_factory=list)
    baseline_rows: List[CompareRow] = field(default_factory=list)
    product_metrics: MatrixMetrics = field(default_factory=MatrixMetrics)
    baseline_metrics: MatrixMetrics = field(default_factory=MatrixMetrics)
    warnings: List[str] = field(default_factory=list)


def _norm_verdict(value: Any) -> Optional[str]:
    """把夹具里的判定值归一到四值；不认识的值返回 None，不猜。"""
    if value is None:
        return VERDICT_UNKNOWN
    text = str(value).strip().lower()
    if not text:
        return VERDICT_UNKNOWN
    if text in _VERDICT_ALIASES:
        return _VERDICT_ALIASES[text]
    if text in (VERDICT_HIT, VERDICT_MISS, VERDICT_UNKNOWN, VERDICT_CONFLICT):
        return text
    return None


def _element_id_of(raw_case: Mapping[str, Any]) -> str:
    """从夹具字段里找目标要素 id；找不到返回空串。"""
    for key in ("element_id", "target_element", "element"):
        value = raw_case.get(key)
        if value and str(value).strip() in ELEMENT_IDS:
            return str(value).strip()
    raw_input = raw_case.get("input")
    if isinstance(raw_input, Mapping):
        value = raw_input.get("element_id")
        if value and str(value).strip() in ELEMENT_IDS:
            return str(value).strip()
    case_id = str(raw_case.get("case_id", "")).lower()
    for token in case_id.replace("_", "-").replace(":", "-").replace("/", "-").split("-"):
        if token.strip() in ELEMENT_IDS:
            return token.strip()
    return ""


def _normalize_expected(raw_case: Mapping[str, Any]) -> Tuple[Dict[str, str], List[str]]:
    """兼容三种期望写法：整笔 dict、逐条 list、单要素字符串。"""
    warnings: List[str] = []
    expected_raw = raw_case.get("expected_verdict")
    out: Dict[str, str] = {}

    if isinstance(expected_raw, Mapping):
        for element_id, value in expected_raw.items():
            verdict = _norm_verdict(value)
            if verdict is None:
                warnings.append(f"case={raw_case.get('case_id')} 无法识别期望值 {value!r}")
                continue
            out[str(element_id)] = verdict
    elif isinstance(expected_raw, Sequence) and not isinstance(expected_raw, (str, bytes)):
        for item in expected_raw:
            if not isinstance(item, Mapping):
                warnings.append(f"case={raw_case.get('case_id')} 期望条目不是对象：{item!r}")
                continue
            element_id = str(item.get("element_id", ""))
            verdict = _norm_verdict(item.get("verdict", item.get("expected_verdict")))
            if element_id and verdict:
                out[element_id] = verdict
    elif isinstance(expected_raw, str):
        element_id = _element_id_of(raw_case)
        if not element_id and ":" in expected_raw:
            maybe_id, _, maybe_verdict = expected_raw.partition(":")
            if maybe_id.strip() in ELEMENT_IDS:
                element_id, expected_raw = maybe_id.strip(), maybe_verdict
        verdict = _norm_verdict(expected_raw)
        if verdict is None:
            warnings.append(f"case={raw_case.get('case_id')} 无法识别期望值 {expected_raw!r}")
        elif not element_id:
            warnings.append(
                f"case={raw_case.get('case_id')} 单值期望缺 element_id（可在 case_id 里用 -<element_id> 结尾）"
            )
        else:
            out[element_id] = verdict

    if not out:
        warnings.append(f"case={raw_case.get('case_id')} 没有可用的期望判定，整条跳过")
    return out, warnings


def load_gold_cases(path: str | Path) -> Tuple[List[GoldCase], List[str]]:
    """读 jsonl 夹具；坏行留警告，不静默丢。"""
    target = Path(path)
    cases: List[GoldCase] = []
    warnings: List[str] = []
    with target.open(encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, start=1):
            text = line.strip()
            if not text or text.startswith("#"):
                continue
            try:
                raw = json.loads(text)
            except json.JSONDecodeError as exc:
                warnings.append(f"第 {line_no} 行 JSON 解析失败：{exc}")
                continue
            if not isinstance(raw, Mapping):
                warnings.append(f"第 {line_no} 行不是 JSON 对象")
                continue
            expected, item_warnings = _normalize_expected(raw)
            warnings.extend(item_warnings)
            if not expected:
                continue
            cases.append(
                GoldCase(
                    case_id=str(raw.get("case_id", f"L{line_no}")),
                    line_no=line_no,
                    raw_input=raw.get("input") if isinstance(raw.get("input"), Mapping) else raw,
                    expected=expected,
                    is_negative=bool(raw.get("is_negative", False)),
                    source=str(raw.get("source", "")),
                    annotator_id=str(raw.get("annotator_id", "")),
                    warnings=item_warnings,
                )
            )
    return cases, warnings


def compute_metrics(rows: Sequence[CompareRow]) -> MatrixMetrics:
    """按文件头写死的口径计算混淆矩阵，并给每行打上 outcome 标签。"""
    metrics = MatrixMetrics(total=len(rows))
    for row in rows:
        expected = row.expected
        actual = row.actual
        if actual in (VERDICT_UNKNOWN, ""):
            metrics.rejections += 1
            row.outcome = "REJECT"
        elif expected == VERDICT_HIT:
            if actual == VERDICT_HIT:
                metrics.tp += 1
                row.outcome = "TP"
            else:
                metrics.fn += 1
                row.outcome = "FN"
        elif expected in (VERDICT_MISS, VERDICT_CONFLICT):
            if actual == VERDICT_HIT:
                metrics.fp += 1
                row.outcome = "FP"
            else:
                metrics.tn += 1
                row.outcome = "TN"
        elif expected in (VERDICT_UNKNOWN, ""):
            metrics.expected_unknown_misjudged += 1
            row.outcome = "EXPECTED_REJECT_BUT_VERDICT"
        else:
            row.outcome = "BAD_EXPECTED_VALUE"
    return metrics


Judge = Callable[[DispenseContext], List[ElementVerdict]]


def run_matrix(
    cases: Sequence[GoldCase],
    product_judge: Judge = judge_dispense,
    baseline: Judge = baseline_judge,
) -> MatrixResult:
    """同一批夹具分别送两个判定器。"""
    result = MatrixResult()
    for case in cases:
        ctx = build_context_from_input(case.raw_input)
        product = {v.element_id: v for v in product_judge(ctx)}
        base = {v.element_id: v for v in baseline(ctx)}
        for element_id, expected in case.expected.items():
            pv = product.get(element_id)
            bv = base.get(element_id)
            result.product_rows.append(
                CompareRow(
                    case_id=case.case_id,
                    line_no=case.line_no,
                    element_id=element_id,
                    expected=expected,
                    actual=pv.verdict if pv else "",
                    source=SOURCE_PRODUCT,
                    note=pv.note if pv else "NO_VERDICT",
                )
            )
            result.baseline_rows.append(
                CompareRow(
                    case_id=case.case_id,
                    line_no=case.line_no,
                    element_id=element_id,
                    expected=expected,
                    actual=bv.verdict if bv else "",
                    source=SOURCE_BASELINE,
                    note=bv.note if bv else "NO_VERDICT",
                )
            )
        result.warnings.extend(case.warnings)
    result.product_metrics = compute_metrics(result.product_rows)
    result.baseline_metrics = compute_metrics(result.baseline_rows)
    return result


def check_thresholds(metrics: MatrixMetrics, rows: Sequence[CompareRow]) -> List[str]:
    """门槛断言。未达标时写明差在哪些要素规则上，不伪造数字。"""
    failures: List[str] = []
    if metrics.precision < PRECISION_FLOOR:
        by_element = Counter(row.element_id for row in rows if row.outcome == "FP")
        detail = "、".join(f"{eid}({n} 条)" for eid, n in sorted(by_element.items())) or "无具体命中规则"
        failures.append(
            f"precision {metrics.precision:.3f} < {PRECISION_FLOOR:.2f}：误报命中 {metrics.fp} 条，集中在 {detail}"
        )
    if metrics.recall < RECALL_FLOOR:
        by_element = Counter(row.element_id for row in rows if row.outcome == "FN")
        detail = "、".join(f"{eid}({n} 条)" for eid, n in sorted(by_element.items())) or "无具体漏报规则"
        failures.append(
            f"recall {metrics.recall:.3f} < {RECALL_FLOOR:.2f}：漏报命中 {metrics.fn} 条，集中在 {detail}"
        )
    if metrics.expected_unknown_misjudged:
        by_element = Counter(
            row.element_id for row in rows if row.outcome == "EXPECTED_REJECT_BUT_VERDICT"
        )
        detail = "、".join(f"{eid}({n} 条)" for eid, n in sorted(by_element.items()))
        failures.append(f"应拒判却给出结论 {metrics.expected_unknown_misjudged} 条：{detail}")
    return failures


def baseline_comparison(result: MatrixResult) -> Dict[str, Counter]:
    """产品相对基线的增量，按要素统计；正负两向都如实统计。"""
    product = {row.key: row for row in result.product_rows}
    gained_hits: Counter = Counter()
    extra_rejections: Counter = Counter()
    caught_conflicts: Counter = Counter()
    lost_hits: Counter = Counter()

    for base_row in result.baseline_rows:
        prow = product.get(base_row.key)
        if prow is None:
            continue
        if base_row.expected == VERDICT_HIT and base_row.actual != VERDICT_HIT and prow.actual == VERDICT_HIT:
            gained_hits[base_row.element_id] += 1
        if prow.actual == VERDICT_UNKNOWN and base_row.actual in (VERDICT_HIT, VERDICT_MISS):
            extra_rejections[base_row.element_id] += 1
        if prow.actual == VERDICT_CONFLICT and base_row.actual == VERDICT_HIT:
            caught_conflicts[base_row.element_id] += 1
        if base_row.expected == VERDICT_HIT and base_row.actual == VERDICT_HIT and prow.actual == VERDICT_MISS:
            lost_hits[base_row.element_id] += 1

    return {
        "gained_hits": gained_hits,
        "extra_rejections": extra_rejections,
        "caught_conflicts": caught_conflicts,
        "lost_hits": lost_hits,
    }


def _counter_line(counter: Counter, empty: str = "无") -> str:
    if not counter:
        return empty
    return "、".join(f"{eid} {n} 条" for eid, n in sorted(counter.items()))


def render_report(
    result: MatrixResult,
    *,
    source_label: str,
    thresholds: Sequence[str],
    command: str = "python3 scripts/run_gold_matrix.py",
) -> str:
    """产出 reports/gold-matrix.md 的正文。"""
    pm, bm = result.product_metrics, result.baseline_metrics
    comparison = baseline_comparison(result)
    lines: List[str] = [
        "# 判定质量对拍报告（混淆矩阵）",
        "",
        f"- 数据源：{source_label}",
        f"- 生成时间：{datetime.now().isoformat(timespec='seconds')}",
        f"- 复现命令：`{command}`",
        f"- 比较行数：{pm.total}（每个 gold case 的期望要素逐条比较）",
        "- 统计口径：`hit` 为正类；`miss`/`conflict` 为可判定负类；"
        "`unknown`（或无结论）为拒判，单列且不计作 FP/FN；"
        "期望本身为 `unknown` 的样本不进 precision/recall 分母，给出确定结论记为误判。",
        "",
        "## 门槛结论",
        "",
        "| 判定器 | precision | recall | 拒判率 | TP | FP | FN | TN | 拒判 | 应拒判却判定 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        f"| 本产品判定内核 | {pm.precision:.3f} | {pm.recall:.3f} | {pm.rejection_rate:.3f} "
        f"| {pm.tp} | {pm.fp} | {pm.fn} | {pm.tn} | {pm.rejections} | {pm.expected_unknown_misjudged} |",
        f"| 纯关键词表基线 | {bm.precision:.3f} | {bm.recall:.3f} | {bm.rejection_rate:.3f} "
        f"| {bm.tp} | {bm.fp} | {bm.fn} | {bm.tn} | {bm.rejections} | {bm.expected_unknown_misjudged} |",
        "",
        f"门槛：precision ≥ {PRECISION_FLOOR:.2f}、recall ≥ {RECALL_FLOOR:.2f}（拒判率单列不计错误）。",
    ]
    if thresholds:
        lines.append("")
        lines.append("**未达标**：")
        lines.extend(f"- {item}" for item in thresholds)
        lines.append("")
        lines.append(
            "下一步：按上面的要素规则回 Phase 3 重设计或继续改规则；"
            "先用同一批 gold 复跑本脚本，确认 precision/recall 越过门槛后再进截图与收尾任务。"
        )
    else:
        lines.append("")
        lines.append("**门槛达标**：precision 与 recall 均越过下限，应拒判样本未被误判为确定结论。")

    lines.extend(
        [
            "",
            "## 逐条误判清单",
            "",
            "只列非 TP/TN 行；`判定来源` 标明是产品内核还是关键词基线，"
            "`夹具行号` 可直接回查 `tests/gold/cases.jsonl`。",
            "",
            "| 夹具行号 | case_id | element_id | 期望 | 实际 | 判定来源 | 结论 | 说明 |",
            "|---:|---|---|---|---|---|---|---|",
        ]
    )
    notable = [
        row
        for row in (*result.product_rows, *result.baseline_rows)
        if row.outcome not in ("TP", "TN")
    ]
    notable.sort(key=lambda row: (row.line_no, row.element_id, row.source))
    if notable:
        for row in notable:
            lines.append(
                f"| {row.line_no} | {row.case_id} | {row.element_id} | {row.expected} | "
                f"{row.actual or '无结论'} | {row.source} | {row.outcome} | {row.note or '-'} |"
            )
    else:
        lines.append("| - | - | - | - | - | - | 无误判行 | - |")

    lines.extend(
        [
            "",
            "## 基线对比段：本产品相对基线多做了什么",
            "",
            "基线的全部判定能力就是下面的关键词表，命中即 hit、未命中即 miss，"
            "不比对院内配置、不校验医保参数、不会拒判：",
            "",
            "| element_id | 基线关键词口径 |",
            "|---|---|",
        ]
    )
    for element_id in ELEMENT_IDS:
        lines.append(f"| {element_id} | {KEYWORD_TABLE.get(element_id, '-')} |")

    lines.extend(
        [
            "",
            f"- 多认出的命中/漏项纠正（基线 miss、期望 hit、产品 hit）：{_counter_line(comparison['gained_hits'])}",
            f"- 多拒判的误判（基线给了确定结论、产品拒判）：{_counter_line(comparison['extra_rejections'])}",
            f"- 多识别的口径冲突（基线 hit、产品 conflict）：{_counter_line(comparison['caught_conflicts'])}",
            f"- 回归项（基线 hit、产品 miss、期望 hit）：{_counter_line(comparison['lost_hits'])}",
            "",
            "说明：产品多做配置比对、医保参数口径校验、目录同类条目对齐与拒判；"
            "基线只认关键词。拒判不计作错误，但它意味着这一条要进人工确认清单，"
            "所以「多拒判」与「多认出」必须分开读。",
            "",
        ]
    )
    if result.warnings:
        lines.append("## 夹具告警")
        lines.append("")
        lines.extend(f"- {warning}" for warning in result.warnings)
        lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 内联最小夹具：tests/gold/cases.jsonl 尚未产出时保证脚本与测试能跑。
# 这是演示数据，**不是人工金标准**，报告里一定会显式标注。
# ---------------------------------------------------------------------------

_DEMO_CODE = "XJ0101AMXICJ025SH000123"
_DEMO_EXPECTATION = {
    "drug_code": _DEMO_CODE,
    "daily_times": 3,
    "dose_value": 2,
    "dose_unit": "粒",
    "dose_tolerance": 0,
    "course_days": 3,
    "course_long_term": False,
    "storage_points": ["阴凉干燥"],
}
_DEMO_COVERAGE = {"drug_code": _DEMO_CODE, "pre_pay_ratio": 0.10, "param_version": "DEMO-Q4"}
_DEMO_CATALOG = {"drug_code": _DEMO_CODE, "generic_name": "阿莫西林胶囊"}
_DEMO_SAME_CLASS = [{"drug_code": _DEMO_CODE + "-S", "generic_name": "头孢克肟"}]


def demo_cases() -> List[Dict[str, Any]]:
    """生成 16 条要素级演示夹具：7 命中、7 负例、2 应拒判。"""
    cases: List[Dict[str, Any]] = []

    def add(element_id: str, verdict: str, text: str, **overrides: Any) -> None:
        index = len(cases) + 1
        raw_input: Dict[str, Any] = {
            "dispense_no": f"DEMO-{index:03d}",
            "drug_name": "阿莫西林胶囊",
            "drug_code": _DEMO_CODE,
            "insurance_class": "乙类",
            "pharmacist_turns": [text] if text else [],
            "expectation": dict(_DEMO_EXPECTATION),
            "coverage_param": dict(_DEMO_COVERAGE),
            "catalog_entry": dict(_DEMO_CATALOG),
            "same_class": [dict(item) for item in _DEMO_SAME_CLASS],
        }
        raw_input.update(overrides)
        cases.append(
            {
                "case_id": f"D{index:03d}-{element_id}",
                "element_id": element_id,
                "input": raw_input,
                "expected_verdict": verdict,
                "is_negative": verdict in (VERDICT_MISS, VERDICT_CONFLICT, VERDICT_UNKNOWN),
                "source": "inline-demo-not-gold",
                "annotator_id": "general-purpose-8-demo",
            }
        )

    neutral = "拿好，这是阿莫西林胶囊。"
    add("dose", VERDICT_HIT, "每次两粒。")
    add("dose", VERDICT_MISS, neutral)
    add("frequency", VERDICT_HIT, "一天三次。")
    add("frequency", VERDICT_MISS, neutral)
    add("course", VERDICT_HIT, "吃三天。")
    add("course", VERDICT_MISS, neutral)
    add("storage", VERDICT_HIT, "阴凉干燥处保存。")
    add("storage", VERDICT_MISS, neutral)
    add("same_class", VERDICT_HIT, "还有同类的头孢克肟。")
    # 点到同类药名但没说「同类」二字：产品靠目录对齐认出，基线关键词表认不出。
    add("same_class", VERDICT_HIT, "头孢克肟这个也可以。")
    add("same_class", VERDICT_MISS, neutral)
    add("insurance_class", VERDICT_HIT, "这是乙类的。")
    add("insurance_class", VERDICT_CONFLICT, "这是甲类的。")
    add("prepay_ratio", VERDICT_HIT, "自己先付一成。")
    add("prepay_ratio", VERDICT_CONFLICT, "自己先付三成。")
    # 参数缺失 ⇒ 产品拒判；基线没本事拒判，只能按关键词给 miss。
    add("prepay_ratio", VERDICT_UNKNOWN, neutral, coverage_param=None)
    # 无药师话轮 ⇒ 产品全笔拒判；基线直接报 7 条漏项。
    add("dose", VERDICT_UNKNOWN, "", pharmacist_turns=[])
    return cases


def _write_demo_gold(path: Path) -> None:
    """把内联夹具写成一个临时 jsonl，复用与真实 gold 完全相同的加载路径。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for case in demo_cases():
            handle.write(json.dumps(case, ensure_ascii=False) + "\n")


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="判定质量对拍：混淆矩阵与逐条误判清单")
    parser.add_argument("--gold", default=str(ROOT / "tests" / "gold" / "cases.jsonl"))
    parser.add_argument("--out", default=str(ROOT / "reports" / "gold-matrix.md"))
    parser.add_argument(
        "--strict-demo",
        action="store_true",
        help="没有真实 gold 时，也按内联演示夹具的门槛结果决定退出码",
    )
    args = parser.parse_args(argv)

    gold_path = Path(args.gold)
    out_path = Path(args.out)
    if gold_path.exists():
        cases, warnings = load_gold_cases(gold_path)
        source_label = f"真实金标准 `{gold_path}`"
        is_real_gold = True
    else:
        # 数据基座 agent 尚未产出夹具：用内联最小夹具把全链路跑通，
        # 并在报告标题区显式标注它不是人工金标准。
        demo_dir = ROOT / "out" / "gold-demo"
        gold_path = demo_dir / "cases.jsonl"
        _write_demo_gold(gold_path)
        cases, warnings = load_gold_cases(gold_path)
        source_label = (
            "内联演示夹具（`tests/gold/cases.jsonl` 尚不存在，**非人工金标准**，"
            "门槛结果只演示计算口径，不作验收结论）"
        )
        is_real_gold = False

    if not cases:
        print("没有可用夹具，无法计算混淆矩阵", file=sys.stderr)
        return 2

    result = run_matrix(cases)
    result.warnings.extend(warnings)
    thresholds = check_thresholds(result.product_metrics, result.product_rows)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        render_report(result, source_label=source_label, thresholds=thresholds),
        encoding="utf-8",
    )

    pm, bm = result.product_metrics, result.baseline_metrics
    print(f"数据源：{source_label}")
    print(
        f"本产品：precision={pm.precision:.3f} recall={pm.recall:.3f} "
        f"拒判率={pm.rejection_rate:.3f} (TP={pm.tp} FP={pm.fp} FN={pm.fn} TN={pm.tn} 拒判={pm.rejections})"
    )
    print(
        f"关键词基线：precision={bm.precision:.3f} recall={bm.recall:.3f} "
        f"拒判率={bm.rejection_rate:.3f} (TP={bm.tp} FP={bm.fp} FN={bm.fn} TN={bm.tn} 拒判={bm.rejections})"
    )
    print(f"报告：{out_path}")
    if not is_real_gold:
        print("注意：当前为演示夹具，真实金标准到位后必须重跑本脚本再下验收结论。")
    if thresholds:
        for item in thresholds:
            print(f"门槛未达标：{item}", file=sys.stderr)
        return 1 if (is_real_gold or args.strict_demo) else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
