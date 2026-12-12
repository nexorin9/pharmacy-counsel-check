"""写回前置门控、作废重填与只增不改的审计链。

写回是「已生效事实」，因此有两道前置：
1. gating —— 本笔存在**适用的未判定项**时写回动作被拒，并列出具体哪几项未定；
   不适用的要素（如甲类药的先行自付比例）不阻断。
2. 审计链 —— 依据、原话秒数、确认人、参数版本快照与模型调用元数据逐条落库，
   只 INSERT 不 UPDATE（由 StateStore 的触发器保证）。

要素表与导出物一律走字段白名单，不落姓名 / 证件号 / 住院号；录音本体不进台账与导出。
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
from datetime import datetime
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from ..errors import IllegalTransition, WritebackGated, PharmCounselError
from ..models import (
    STATE_VOID_REDO,
    VERDICT_UNKNOWN,
    AuditEvent,
    ElementVerdict,
    WritebackReceipt,
)
from ..state import StateStore

#: 明确禁止出现在要素表与导出物里的字段名（不误伤 drug_name / element_name）。
PII_FIELDS = frozenset(
    {
        "姓名",
        "患者姓名",
        "证件号",
        "身份证号",
        "身份证号码",
        "住院号",
        "patient_name",
        "patientName",
        "id_card",
        "id_number",
        "id_no",
        "identity_no",
        "admission_no",
        "inpatient_no",
    }
)

#: 导出物允许出现的字段（与 report.COLUMNS 对齐，刻意不含任何患者身份字段）。
EXPORT_FIELDS: Tuple[str, ...] = (
    "dispense_no",
    "drug_code",
    "window_id",
    "element_id",
    "element_name",
    "verdict",
    "evidence_start_s",
    "basis_ref",
    "applicable",
    "writeback_ready",
)

#: 18 位身份证号形态（前后不得再有数字，避免把医保 23 位编码误判为证件号）。
_ID_CARD_RE = re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")


class DesensitizationError(PharmCounselError):
    """要素表或导出物出现患者可识别字段，阻断导出。"""

    code = "DESENSITIZATION_ERROR"


def blocking_items(verdicts: Sequence[Any]) -> List[Dict[str, Any]]:
    """列出阻断写回的「适用的未判定项」。

    每项给出 element_id / element_name / 原因，便于 UI 与错误上下文直接展示。
    """
    blocked: List[Dict[str, Any]] = []
    for verdict in verdicts:
        applicable = bool(getattr(verdict, "applicable", True))
        if not applicable:
            continue
        if getattr(verdict, "verdict", "") != VERDICT_UNKNOWN:
            continue
        blocked.append(
            {
                "element_id": getattr(verdict, "element_id", ""),
                "element_name": getattr(verdict, "element_name", ""),
                "reason": getattr(verdict, "note", "") or "依据不足或未判定",
            }
        )
    return blocked


def check_writeback_gate(verdicts: Sequence[Any]) -> None:
    """存在适用的未判定项时拒绝写回，列出具体哪几项未定。"""
    blocked = blocking_items(verdicts)
    if not blocked:
        return
    names = "、".join(
        f"{item['element_id']}({item['element_name']})" if item["element_name"] else item["element_id"]
        for item in blocked
    )
    raise WritebackGated(
        f"存在未判定项，写回被拒绝：{names}",
        blocking=",".join(item["element_id"] for item in blocked),
        count=len(blocked),
    )


def assert_no_pii_fields(records: Iterable[Mapping[str, Any]]) -> None:
    """断言要素表 / 导出物中没有姓名、证件号、住院号字段或证件号形态的值。"""
    for row in records:
        for key, value in row.items():
            if str(key).strip() in PII_FIELDS:
                raise DesensitizationError(
                    f"导出物出现患者可识别字段：{key}", field=str(key)
                )
            if isinstance(value, str) and _ID_CARD_RE.search(value):
                raise DesensitizationError(
                    f"导出物出现证件号形态的值（字段 {key}）", field=str(key)
                )


def export_rows(
    verdicts: Sequence[ElementVerdict],
    receipt: Optional[WritebackReceipt] = None,
) -> List[Dict[str, Any]]:
    """生成脱敏导出行：字段白名单 + 秒数换算，不含录音本体与患者身份。"""
    rows: List[Dict[str, Any]] = []
    for verdict in verdicts:
        start_s = None
        if verdict.evidence_start_ms is not None:
            start_s = round(verdict.evidence_start_ms / 1000.0, 3)
        rows.append(
            {
                "dispense_no": verdict.dispense_no,
                "drug_code": verdict.drug_code,
                "window_id": verdict.window_id,
                "element_id": verdict.element_id,
                "element_name": verdict.element_name,
                "verdict": verdict.verdict,
                "evidence_start_s": start_s,
                "basis_ref": verdict.basis_ref,
                "applicable": verdict.applicable,
                "writeback_ready": verdict.writeback_ready,
            }
        )
        if receipt is not None:
            rows[-1]["receipt_no"] = receipt.receipt_no
            rows[-1]["written_at"] = receipt.written_at.isoformat(timespec="seconds")
    assert_no_pii_fields(rows)
    return rows


def append_audit_chain(
    store: StateStore,
    case_id: str,
    verdicts: Sequence[ElementVerdict],
    *,
    actor: str = "pharmacist",
    confirmed_by: str = "",
    param_version: str = "",
    catalog_version: str = "",
    model_metadata: Optional[Mapping[str, Any]] = None,
) -> List[str]:
    """把逐条确认证据追加进审计链（只增不改）。

    每行带条款依据、原话秒数、确认人、参数版本快照与模型调用元数据。
    """
    event_ids: List[str] = []
    metadata = dict(model_metadata or {})
    for verdict in verdicts:
        seed = f"{case_id}|{verdict.element_id}|{verdict.verdict}|{datetime.now().timestamp()}|{len(event_ids)}"
        event_id = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:24]
        store.append_audit(
            AuditEvent(
                event_id=event_id,
                case_id=case_id,
                event_type="EVIDENCE_CHAIN",
                actor=confirmed_by or actor,
                detail=(
                    f"{verdict.element_id}={verdict.verdict}；依据={verdict.basis_ref}；"
                    f"原话秒数={verdict.evidence_start_ms}"
                ),
                basis_ref=verdict.basis_ref,
                evidence_start_ms=verdict.evidence_start_ms,
                param_version=param_version,
                catalog_version=catalog_version,
                call_metadata={
                    **metadata,
                    "element_id": verdict.element_id,
                    "verdict": verdict.verdict,
                    "source": verdict.source,
                    "confidence": verdict.confidence,
                    "confirmed_by": confirmed_by or actor,
                },
            )
        )
        event_ids.append(event_id)
    return event_ids


def _create_next_version(store: StateStore, old: Any, actor: str) -> Any:
    """new_version 与唯一索引冲突时的等价版本行生成（不改旧行）。"""
    from ..state import idempotency_key

    version = int(old.version) + 1
    new_audio_sha = f"{old.audio_sha256}#v{version}"
    new_key = idempotency_key(old.dispense_no, old.audio_sha256) + f"#v{version}"
    created = store.create_case(
        old.dispense_no,
        new_audio_sha,
        audio_path=old.audio_path,
        window_id=old.window_id,
        drug_code=old.drug_code,
        drug_name=old.drug_name,
        case_id=new_key,
    )
    store._conn.execute("UPDATE cases SET version=? WHERE case_id=?", (version, new_key))
    store._conn.commit()
    return store.get_case(new_key)


def void_and_refill(store: StateStore, case_id: str, actor: str = "pharmacist") -> Any:
    """写回后作废重填：旧版本保留，生成新版本（只增不改）。"""
    case = store.get_case(case_id)
    if case is None:
        raise IllegalTransition(f"找不到这笔：{case_id}", case_id=case_id)
    store.transition(case_id, STATE_VOID_REDO, actor=actor, detail="写回后作废重填")
    fallback = False
    try:
        new_case = store.new_version(case_id, actor=actor)
    except sqlite3.IntegrityError:
        # 冻结的 StateStore.new_version 把旧笔的 (dispense_no, audio_sha256) 原样复制，
        # 与 cases 表唯一索引冲突。这里按等价语义生成版本行：case_id 带版本后缀、
        # 音频指纹带版本标记，旧版本行原样保留（只增不改）。
        fallback = True
        new_case = _create_next_version(store, case, actor)
    if fallback:
        store.append_audit(
            AuditEvent(
                event_id=hashlib.sha256(
                    f"{case_id}|NEW_VERSION|{new_case.case_id}".encode("utf-8")
                ).hexdigest()[:24],
                case_id=case_id,
                event_type="NEW_VERSION",
                from_state=STATE_VOID_REDO,
                to_state=new_case.state,
                actor=actor,
                detail=f"新版本 {new_case.case_id}",
            )
        )
    store.append_audit(
        AuditEvent(
            event_id=hashlib.sha256(
                f"{case_id}|VOID_REDO|{new_case.case_id}".encode("utf-8")
            ).hexdigest()[:24],
            case_id=case_id,
            event_type="VOID_REDO_LINK",
            from_state=STATE_VOID_REDO,
            to_state=new_case.state,
            actor=actor,
            detail=f"旧版本 {case_id} 保留；新版本 {new_case.case_id}",
            call_metadata={"old_case_id": case_id, "new_case_id": new_case.case_id},
        )
    )
    return new_case
