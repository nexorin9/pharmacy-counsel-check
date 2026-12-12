"""主路径：取数 → 对齐 → 归属 → 判定 → 产物。

一条最窄但完整的竖切：真实形态的发药明细 + 真实形态的转写结果
→ 每笔发药的 7 项要素结论（带条款依据与原话秒数）→ 可核对产物。

界面层（桌面常驻小工具）复用本模块，不另起一套判定逻辑。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from .align import align_catalog, attribute_turns, same_class_candidates
from .ingest import SampleBundle, load_sample_bundle
from .models import ElementVerdict, SkippedRow, TurnRejection
from .role import apply_roles, attribute_roles, split_by_role
from .verdict import DispenseContext, judge_dispense, summarize

#: 院内品种交代要点配置的默认位置（相对项目根）
DEFAULT_EXPECTATIONS = "config/drug_expectations.csv"


def project_root() -> Path:
    """项目根目录（pharmcounsel 包的上一级）。"""
    return Path(__file__).resolve().parent.parent


@dataclass
class RunResult:
    """一次核对跑完的产物。"""

    verdicts: List[ElementVerdict] = field(default_factory=list)
    skipped_rows: List[SkippedRow] = field(default_factory=list)
    rejections: List[TurnRejection] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    unattributed_turns: int = 0
    per_dispense: Dict[str, dict] = field(default_factory=dict)
    patient_questions: Dict[str, List[str]] = field(default_factory=dict)
    source_dir: str = ""

    def counts(self) -> Dict[str, int]:
        totals = {"hit": 0, "miss": 0, "unknown": 0, "conflict": 0}
        for verdict in self.verdicts:
            totals[verdict.verdict] = totals.get(verdict.verdict, 0) + 1
        totals["total"] = len(self.verdicts)
        return totals


def _build_contexts(bundle: SampleBundle) -> Dict[str, DispenseContext]:
    """按笔组装判定上下文。"""
    turns = bundle.turns
    roles, confidence, role_note = attribute_roles(turns.turns)
    apply_roles(turns.turns, roles)

    attribution = attribute_turns(turns.turns, bundle.records, turns.recording)

    contexts: Dict[str, DispenseContext] = {}
    for record in bundle.records:
        alignment = align_catalog(record.drug_name, record.drug_code, bundle.catalog)
        entry = alignment.entry
        pharmacist_turns, patient_turns = split_by_role(attribution.by_dispense.get(record.dispense_no, []))
        contexts[record.dispense_no] = DispenseContext(
            record=record,
            catalog_entry=entry,
            same_class=same_class_candidates(entry, bundle.catalog),
            expectation=bundle.expectations.get(record.drug_code),
            coverage_param=bundle.coverage_params.get(record.drug_code),
            pharmacist_turns=pharmacist_turns,
            patient_turns=patient_turns,
            role_note=role_note,
            role_confidence=confidence,
        )
    contexts["__attribution__"] = attribution  # type: ignore[assignment]
    return contexts


def run_check(
    sample_dir: str | Path,
    expectations_path: Optional[str | Path] = None,
) -> RunResult:
    """跑一次完整核对。"""
    if expectations_path is None:
        default_path = project_root() / DEFAULT_EXPECTATIONS
        expectations_path = default_path if default_path.exists() else None

    bundle = load_sample_bundle(sample_dir, expectations_path)
    contexts = _build_contexts(bundle)
    attribution = contexts.pop("__attribution__")  # type: ignore[assignment]

    result = RunResult(
        skipped_rows=list(bundle.skipped_rows),
        rejections=list(bundle.turns.rejections) + list(attribution.rejections),
        warnings=list(bundle.turns.warnings),
        unattributed_turns=len(attribution.unattributed),
        source_dir=str(bundle.source_dir),
    )

    for record in bundle.records:
        ctx = contexts[record.dispense_no]
        verdicts = judge_dispense(ctx)
        result.verdicts.extend(verdicts)
        result.per_dispense[record.dispense_no] = summarize(verdicts)
        result.patient_questions[record.dispense_no] = [turn.text for turn in ctx.patient_turns]

    return result
