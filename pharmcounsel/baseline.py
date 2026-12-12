"""纯关键词表基线判定器（判定质量的对照组）。

这一层刻意只做一件事：把药师话轮喂给 :data:`pharmcounsel.elements.EXTRACTORS`
里的关键词抽取器，**命中关键词就判命中，没命中就判漏项**。

它不做、也坚决不能做以下事：

* 不读院内品种配置，不做数值/单位/疗程的比对；
* 不读医保支付参数，不校验先行自付比例的数值来源；
* 不做目录对齐，不判同类药品是否真的在院内目录里；
* 没有「未判定」与「冲突」两种状态 —— 这正是它与本产品判定内核的差距所在。

本模块同时提供 :func:`build_context_from_input`，把金标准/压力夹具里的
``input`` 字段还原成 :class:`~pharmcounsel.verdict.DispenseContext`。
还原只负责把数据摆成内核认识的形状，不替任何一侧做判定。
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .elements import ELEMENTS, EXTRACTORS
from .ingest.turns_json import parse_turns
from .models import (
    SOURCE_RULE,
    VERDICT_HIT,
    VERDICT_MISS,
    CatalogEntry,
    CoverageParam,
    DispenseRecord,
    DrugExpectation,
    ElementVerdict,
    Turn,
)
from .verdict import DispenseContext

#: 基线判定来源标记（报告里用它区分「旧做法」与本产品）。
BASELINE_SOURCE = "baseline_keyword"

#: 演示与压力夹具缺省的发药时间；夹具没写时不猜具体时刻，只给可解析的占位值。
DEFAULT_DISPENSE_TIME = "2026-11-20 09:00:00"

ELEMENT_IDS = tuple(spec.element_id for spec in ELEMENTS)

#: 关键词表的可读说明（只用于报告，不参与判定；判定一律走 EXTRACTORS）。
KEYWORD_TABLE: Dict[str, str] = {
    "dose": "每次/一次 + 数值 + 片/粒/袋/支/毫升/mg 等剂量单位",
    "frequency": "一天/每日/每天/一日 + 数值 + 次",
    "course": "吃/服 + 数值 + 天；长期/一直吃/按医嘱/复诊时调整",
    "storage": "阴凉干燥/避光/密封/冷藏/干燥处等储存词",
    "same_class": "同类/同一类/类似/替代/其他牌子/相同成分",
    "insurance_class": "甲类/A类/乙类/B类/自费/医保不报/不报销",
    "prepay_ratio": "先行自付/自付/自己掏 + 数值 + 成/%/百分之",
}


def _as_turn(value: Any, index: int) -> Optional[Turn]:
    """把夹具里的一句话轮（dict / 字符串 / Turn）归一化成 Turn。"""
    if isinstance(value, Turn):
        return value
    if isinstance(value, str):
        return Turn(
            turn_id=f"t{index}",
            spk="SPK0",
            start_ms=index * 1000,
            end_ms=(index + 1) * 1000,
            text=value,
        )
    if not isinstance(value, Mapping):
        return None
    start = value.get("start_ms", value.get("start", index * 1000))
    end = value.get("end_ms", value.get("end", (index + 1) * 1000))
    # OpenAI 兼容转写里 start/end 是秒；毫秒夹具直接给整数毫秒。
    start_ms = int(float(start) * 1000) if float(start) < 1000 else int(float(start))
    end_ms = int(float(end) * 1000) if float(end) < 1000 else int(float(end))
    return Turn(
        turn_id=str(value.get("turn_id", value.get("id", f"t{index}"))),
        spk=str(value.get("spk", value.get("speaker", "SPK0"))),
        start_ms=start_ms,
        end_ms=end_ms,
        text=str(value.get("text", "")),
        role=value.get("role"),
    )


def _turn_list(raw: Any) -> List[Turn]:
    if raw is None:
        return []
    if isinstance(raw, (str, Turn, Mapping)):
        turn = _as_turn(raw, 0)
        return [turn] if turn else []
    if isinstance(raw, Sequence):
        return [turn for i, item in enumerate(raw) if (turn := _as_turn(item, i)) is not None]
    return []


def _split_turns(turns: Sequence[Turn], pharmacist_spk: str) -> Tuple[List[Turn], List[Turn]]:
    """按说话人标签 / 显式 role 切出药师侧与患者侧。

    没给药师标签、话轮也没有 role 时，整段视作药师侧 —— 夹具的输入本来就是
    「这一笔药师说了什么」，这里不引入额外的角色推断。
    """
    if pharmacist_spk:
        return (
            [t for t in turns if t.spk == pharmacist_spk],
            [t for t in turns if t.spk != pharmacist_spk],
        )
    pharmacist = [t for t in turns if t.role == "pharmacist"] if any(t.role for t in turns) else list(turns)
    patient = [t for t in turns if t.role == "patient"] if any(t.role for t in turns) else []
    return pharmacist, patient


def _turns_from_input(data: Mapping[str, Any]) -> Tuple[List[Turn], List[Turn]]:
    """兼容三种夹具写法：药师话轮直给、整段 turns + 药师标签、单句 text。"""
    pharmacist = _turn_list(data.get("pharmacist_turns"))
    patient = _turn_list(data.get("patient_turns"))
    if pharmacist or patient:
        return pharmacist, patient

    raw_turns = data.get("turns")
    asr = data.get("asr_response") if isinstance(data.get("asr_response"), Mapping) else None
    if raw_turns is None and asr is not None:
        raw_turns = asr.get("segments")
    if isinstance(raw_turns, Sequence) and not isinstance(raw_turns, (str, bytes)):
        # 走正式的转写解析器：秒/毫秒单位识别、乱序话轮拒绝，都与主链路一致。
        payload: Dict[str, Any] = {"asr_response": {"segments": list(raw_turns)}}
        if asr is not None and "duration" in asr:
            payload["asr_response"]["duration"] = asr["duration"]
        parsed = parse_turns(payload)
        if parsed.turns:
            return _split_turns(parsed.turns, str(data.get("pharmacist_spk", "")))
    turns = _turn_list(raw_turns)
    if turns:
        return _split_turns(turns, str(data.get("pharmacist_spk", "")))

    text = data.get("pharmacist_text") or data.get("text") or ""
    if isinstance(data.get("asr_response"), Mapping):
        text = text or data["asr_response"].get("text", "")
    if text:
        return ([Turn(turn_id="t0", spk="SPK0", start_ms=0, end_ms=1000, text=str(text))], [])
    return [], []


def build_context_from_input(raw: Any) -> DispenseContext:
    """把夹具的 ``input`` 还原成判定上下文。

    支持的写法（可按需要混用）：

    * ``{"record": {...}, "pharmacist_turns": [...], "expectation": {...}}``
    * ``{"dispense_no": ..., "drug_name": ..., "text": ..., "coverage_param": {...}}``
    * ``{"turns": [{"text":..., "speaker":...}], "pharmacist_spk": "SPK0"}``
    * ``{"asr_response": {"segments": [...]}}``

    还原过程没有判定逻辑：缺失的配置就是 ``None``，由判定内核按自己的纪律
    决定落未判定还是漏项。
    """
    data: Mapping[str, Any] = raw if isinstance(raw, Mapping) else {}
    record_data = data.get("record") if isinstance(data.get("record"), Mapping) else data
    record_raw: Mapping[str, Any] = record_data  # type: ignore[assignment]

    record = DispenseRecord(
        dispense_no=str(record_raw.get("dispense_no", data.get("dispense_no", "G-CASE"))),
        drug_code=str(record_raw.get("drug_code", data.get("drug_code", ""))),
        drug_name=str(record_raw.get("drug_name", data.get("drug_name", ""))),
        spec=str(record_raw.get("spec", data.get("spec", ""))),
        qty=str(record_raw.get("qty", data.get("qty", ""))),
        insurance_class=record_raw.get("insurance_class", data.get("insurance_class")),
        pre_pay_ratio=record_raw.get("pre_pay_ratio", data.get("pre_pay_ratio")),
        prescription_no=str(record_raw.get("prescription_no", data.get("prescription_no", ""))),
        window_id=str(record_raw.get("window_id", data.get("window_id", "W-G"))),
        dispense_time=record_raw.get("dispense_time", data.get("dispense_time", DEFAULT_DISPENSE_TIME)),
    )

    pharmacist_turns, patient_turns = _turns_from_input(data)

    expectation_raw = data.get("expectation")
    expectation = DrugExpectation(**dict(expectation_raw)) if isinstance(expectation_raw, Mapping) else None

    coverage_raw = data.get("coverage_param")
    if isinstance(coverage_raw, Mapping):
        coverage_data = dict(coverage_raw)
        coverage_data.setdefault("drug_code", record.drug_code)
        coverage_data.setdefault("pre_pay_ratio", 0.0)
        coverage_param: Optional[CoverageParam] = CoverageParam(**coverage_data)
    else:
        coverage_param = None

    catalog_raw = data.get("catalog_entry")
    catalog_entry = (
        CatalogEntry(**dict(catalog_raw))
        if isinstance(catalog_raw, Mapping)
        else catalog_raw
        if isinstance(catalog_raw, CatalogEntry)
        else None
    )

    same_class_raw = data.get("same_class") or []
    if not isinstance(same_class_raw, Sequence) or isinstance(same_class_raw, (str, bytes)):
        same_class_raw = []
    same_class: List[CatalogEntry] = []
    for item in same_class_raw:
        if isinstance(item, CatalogEntry):
            same_class.append(item)
        elif isinstance(item, Mapping):
            item_data = dict(item)
            item_data.setdefault("drug_code", record.drug_code + "-SAME")
            same_class.append(CatalogEntry(**item_data))

    role_note = str(data.get("role_note", "OK") or "OK")
    # 压力集注入的失败笔：用它模拟 ASR 不可达等前置条件失败。
    injected = str(data.get("injected_failure", "") or "")
    if injected and role_note == "OK":
        role_note = injected

    return DispenseContext(
        record=record,
        catalog_entry=catalog_entry,
        same_class=same_class,
        expectation=expectation,
        coverage_param=coverage_param,
        pharmacist_turns=pharmacist_turns,
        patient_turns=patient_turns,
        role_note=role_note,
        role_confidence=float(data.get("role_confidence", 0.0) or 0.0),
    )


def _pharmacist_window(turns: Sequence[Turn]) -> Tuple[str, Optional[int], Optional[int]]:
    if not turns:
        return "", None, None
    return "", turns[0].start_ms, turns[-1].end_ms


def baseline_judge(ctx: DispenseContext) -> List[ElementVerdict]:
    """跑纯关键词表基线：7 项各出一条 hit / miss，永不拒判、永不报冲突。

    这里刻意不读 ``ctx.expectation``、``ctx.coverage_param``、``ctx.catalog_entry``
    和 ``ctx.role_note``。读到任何一个都会让「旧做法 vs 新判定」的对照失去意义。
    """
    verdicts: List[ElementVerdict] = []
    for spec in ELEMENTS:
        extractor = EXTRACTORS.get(spec.element_id)
        slots = extractor(ctx.pharmacist_turns) if extractor else None
        if slots and slots.first is not None:
            slot = slots.first
            evidence = (slot.text, slot.start_ms, slot.end_ms)
            verdict = VERDICT_HIT
            note = "BASELINE_KEYWORD:" + slot.text
            confidence = 0.9
        else:
            evidence = _pharmacist_window(ctx.pharmacist_turns)
            verdict = VERDICT_MISS
            note = "BASELINE_KEYWORD_MISS"
            confidence = 0.6
        text, start_ms, end_ms = evidence
        verdicts.append(
            ElementVerdict(
                dispense_no=ctx.record.dispense_no,
                drug_name=ctx.record.drug_name,
                drug_code=ctx.record.drug_code,
                window_id=ctx.record.window_id,
                element_id=spec.element_id,
                element_name=spec.name,
                verdict=verdict,
                evidence_text=text,
                evidence_start_ms=start_ms,
                evidence_end_ms=end_ms,
                basis_ref=spec.basis_ref,
                basis_source=spec.basis_source,
                confidence=confidence,
                source=SOURCE_RULE,
                note=note,
                applicable=True,
            )
        )
    return verdicts


__all__ = [
    "BASELINE_SOURCE",
    "DEFAULT_DISPENSE_TIME",
    "ELEMENT_IDS",
    "KEYWORD_TABLE",
    "baseline_judge",
    "build_context_from_input",
]
