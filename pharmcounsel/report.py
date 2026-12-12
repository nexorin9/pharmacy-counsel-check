"""产物落盘：逐条要素核对表。

CSV 用 UTF-8 BOM 写出，Excel 直接双击能开、中文不乱码。
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Iterable, List, Sequence

from .models import ElementVerdict

COLUMNS: List[str] = [
    "dispense_no",
    "drug_name",
    "drug_code",
    "window_id",
    "element_id",
    "element_name",
    "verdict",
    "evidence_text",
    "evidence_start_s",
    "evidence_end_s",
    "basis_ref",
    "confidence",
    "source",
    "note",
    "applicable",
    "writeback_ready",
]

_VERDICT_ZH = {
    "hit": "命中",
    "miss": "漏项",
    "unknown": "未判定",
    "conflict": "冲突",
}


def verdict_zh(verdict: str) -> str:
    return _VERDICT_ZH.get(verdict, verdict)


def write_verdicts_csv(verdicts: Sequence[ElementVerdict], out_path: str | Path) -> Path:
    """把逐条要素结论写成核对表。"""
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        for verdict in verdicts:
            writer.writerow(
                {
                    "dispense_no": verdict.dispense_no,
                    "drug_name": verdict.drug_name,
                    "drug_code": verdict.drug_code,
                    "window_id": verdict.window_id,
                    "element_id": verdict.element_id,
                    "element_name": verdict.element_name,
                    "verdict": verdict.verdict,
                    "evidence_text": verdict.evidence_text,
                    "evidence_start_s": _seconds(verdict.evidence_start_ms),
                    "evidence_end_s": _seconds(verdict.evidence_end_ms),
                    "basis_ref": verdict.basis_ref,
                    "confidence": verdict.confidence,
                    "source": verdict.source,
                    "note": verdict.note,
                    "applicable": "true" if verdict.applicable else "false",
                    "writeback_ready": "true" if verdict.writeback_ready else "false",
                }
            )
    return target


def _seconds(milliseconds) -> str:
    if milliseconds is None:
        return ""
    return f"{milliseconds / 1000.0:.1f}"


def render_console(result, out_path: str | Path) -> str:
    """终端摘要：一眼看清哪一笔缺了什么、缺在哪一秒。"""
    lines: List[str] = []
    lines.append("门诊药房用药交代要素核验 · 核对摘要")
    lines.append(f"样本目录：{result.source_dir}")
    if result.skipped_rows:
        lines.append(f"跳过行：{len(result.skipped_rows)} 行（见下）")
    if result.rejections:
        lines.append(f"拒绝的话轮：{len(result.rejections)} 条")
    if result.unattributed_turns:
        lines.append(f"未归属话轮：{result.unattributed_turns} 条")
    lines.append("")

    by_dispense: dict = {}
    for verdict in result.verdicts:
        by_dispense.setdefault(verdict.dispense_no, []).append(verdict)

    for dispense_no, verdicts in by_dispense.items():
        summary = result.per_dispense.get(dispense_no, {})
        head = verdicts[0]
        ready = "可写回" if summary.get("writeback_ready") else "阻断写回（有未判定项）"
        lines.append(
            f"■ {dispense_no} {head.drug_name}（{head.window_id}）"
            f"  命中 {summary.get('hit', 0)} · 漏项 {summary.get('miss', 0)}"
            f" · 未判定 {summary.get('unknown', 0)} · 冲突 {summary.get('conflict', 0)}  → {ready}"
        )
        for verdict in verdicts:
            stamp = ""
            if verdict.evidence_start_ms is not None:
                stamp = f" @{verdict.evidence_start_ms / 1000.0:.1f}s"
            evidence = f"  「{verdict.evidence_text}」" if verdict.evidence_text else ""
            note = f"（{verdict.note}）" if verdict.note else ""
            label = verdict_zh(verdict.verdict) if verdict.applicable else "不适用"
            lines.append(
                f"   [{label}] {verdict.element_name}{stamp}{evidence} {note}"
            )
            lines.append(f"            依据：{verdict.basis_ref}")
        questions = result.patient_questions.get(dispense_no) or []
        if questions:
            lines.append("   患者问：" + "；".join(questions))
        lines.append("")

    counts = result.counts()
    lines.append(
        f"合计：{counts['total']} 条要素判定 —— 命中 {counts['hit']} · 漏项 {counts['miss']}"
        f" · 未判定 {counts['unknown']} · 冲突 {counts['conflict']}"
    )
    for skipped in result.skipped_rows:
        lines.append(f"跳过第 {skipped.row} 行：{skipped.reason} — {skipped.detail}")
    for rejection in result.rejections:
        lines.append(f"拒绝话轮 {rejection.turn_id}：{rejection.reason} — {rejection.detail}")
    lines.append(f"核对表已写入：{out_path}")
    return "\n".join(lines)
