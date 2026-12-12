"""内部核心结构。

一条龙形状（Turn / DispenseRecord / ElementVerdict）在本模块定型，
取数适配层、判定内核、界面与写回层都只依赖这里的结构，不依赖各自的源格式。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator

VERDICT_HIT = "hit"
VERDICT_MISS = "miss"
VERDICT_UNKNOWN = "unknown"
VERDICT_CONFLICT = "conflict"

#: 四值互斥完备；未判定单独成列，不计作漏项
VERDICTS = (VERDICT_HIT, VERDICT_MISS, VERDICT_UNKNOWN, VERDICT_CONFLICT)

#: 判定来源：模型辅助 / 确定性规则 / 人工改判
SOURCE_AI = "ai"
SOURCE_RULE = "rule"
SOURCE_HUMAN = "human"

ROLE_PHARMACIST = "pharmacist"
ROLE_PATIENT = "patient"
ROLE_UNKNOWN = "unknown"


class Turn(BaseModel):
    """一句话轮。spk 保留 ASR 给出的匿名标签（形如 ``SPK0``）。"""

    turn_id: str
    spk: str
    start_ms: int
    end_ms: int
    text: str
    role: Optional[str] = None


class DispenseRecord(BaseModel):
    """一笔发药明细。三种取数形态必须落到这一个结构上。"""

    dispense_no: str
    drug_code: str = ""
    drug_name: str = ""
    spec: str = ""
    qty: str = ""
    insurance_class: Optional[str] = None
    # 说明：记录里的 pre_pay_ratio 只是 HIS 导出的一列，
    # 判定一律以医保支付参数表为准（见 pharmcounsel/verdict.py）。
    pre_pay_ratio: Optional[float] = None
    prescription_no: str = ""
    window_id: str = ""
    dispense_time: datetime

    @field_validator("dispense_time", mode="before")
    @classmethod
    def _parse_dispense_time(cls, value: object) -> datetime:
        if isinstance(value, datetime):
            return value
        if isinstance(value, str):
            raw = value.strip()
            for fmt in (
                "%Y-%m-%d %H:%M:%S",
                "%Y-%m-%dT%H:%M:%S",
                "%Y-%m-%d %H:%M",
                "%Y-%m-%d",
            ):
                try:
                    return datetime.strptime(raw, fmt)
                except ValueError:
                    continue
        raise ValueError(f"无法解析发药时间：{value!r}")


class CatalogEntry(BaseModel):
    """院内药品目录条目。"""

    drug_code: str
    generic_name: str = ""
    brand_names: List[str] = []
    alias: List[str] = []
    spec: str = ""
    hospital_code: str = ""
    catalog_version: str = ""

    @property
    def category_code(self) -> str:
        """药品类别码（医保 23 位编码的第 2 段，5 位）。

        同类判定以它为准：同类别码即院内目录里的同类条目。
        """
        if len(self.drug_code) >= 6:
            return self.drug_code[1:6]
        return ""

    def all_names(self) -> List[str]:
        names = [self.generic_name, *self.brand_names, *self.alias]
        return [n.strip() for n in names if n and n.strip()]


class CoverageParam(BaseModel):
    """医保支付参数（外生参数，院内医保办下发）。"""

    drug_code: str
    pre_pay_ratio: float
    param_version: str = ""
    effective_date: Optional[date] = None

    @field_validator("pre_pay_ratio", mode="before")
    @classmethod
    def _parse_ratio(cls, value: object) -> float:
        if isinstance(value, (int, float)):
            return float(value)
        if isinstance(value, str):
            raw = value.strip().rstrip("%")
            if raw:
                try:
                    return float(raw)
                except ValueError:
                    pass
        raise ValueError(f"无法解析先行自付比例：{value!r}")


class DrugExpectation(BaseModel):
    """院内品种交代要点配置（药事部门维护）。

    缺这一份配置时，对应要素一律判「未判定」——依据不足，不判漏项。
    """

    drug_code: str
    daily_times: Optional[int] = None
    dose_value: Optional[float] = None
    dose_unit: str = ""
    dose_tolerance: float = 0.0
    course_days: Optional[int] = None
    course_long_term: bool = False
    storage_points: List[str] = []
    note: str = ""


class ElementVerdict(BaseModel):
    """一条要素判定。四个值互斥完备：命中 / 漏项 / 未判定 / 冲突。"""

    dispense_no: str
    drug_name: str = ""
    drug_code: str = ""
    window_id: str = ""
    element_id: str
    element_name: str
    verdict: str
    evidence_text: str = ""
    evidence_start_ms: Optional[int] = None
    evidence_end_ms: Optional[int] = None
    basis_ref: str = ""
    basis_source: str = ""
    confidence: float = 0.0
    source: str = SOURCE_RULE
    note: str = ""
    #: 该要素对本笔是否适用（如甲类药没有「乙类先行自付比例」）。
    #: 不适用 ⇒ 判未判定但**不**阻断写回。
    applicable: bool = True
    writeback_ready: bool = False


class SkippedRow(BaseModel):
    """被跳过的输入行，必须带原因，不静默丢行。"""

    row: int
    reason: str
    detail: str = ""


class TurnRejection(BaseModel):
    """被拒绝的话轮（乱序、越界、缺说话人），必须留原因。"""

    turn_id: str
    reason: str
    detail: str = ""


class RecordingMeta(BaseModel):
    """一段录音的落库信息：窗口、起始时刻与音频指纹。

    录音本体不进要素台账，只留路径与 sha256。
    """

    window_id: str = ""
    started_at: Optional[datetime] = None
    audio_path: str = ""
    audio_sha256: str = ""
    duration_s: Optional[float] = None


# ---------------------------------------------------------------------------
# 状态机与审计（按笔分层，版本只增不改）
# ---------------------------------------------------------------------------

#: 一笔核对的生命周期状态
STATE_PENDING_TRANSCRIBE = "pending_transcribe"   # 待转写
STATE_TRANSCRIBING = "transcribing"               # 转写中
STATE_PENDING_REVIEW = "pending_review"           # 待核对
STATE_CONFIRMED = "confirmed"                     # 已确认
STATE_WRITTEN_BACK = "written_back"               # 已写回
STATE_PENDING_SUPPLEMENT = "pending_supplement"   # 待补（药师人工补齐）
STATE_TRANSCRIBE_FAILED = "transcribe_failed"     # 转写失败
STATE_INDETERMINATE = "indeterminate"             # 不可判定
STATE_WRITEBACK_RETRY = "writeback_retry"         # 写回失败待重投
STATE_VOID_REDO = "void_redo"                     # 作废待重填

CASE_STATES = (
    STATE_PENDING_TRANSCRIBE,
    STATE_TRANSCRIBING,
    STATE_PENDING_REVIEW,
    STATE_CONFIRMED,
    STATE_WRITTEN_BACK,
    STATE_PENDING_SUPPLEMENT,
    STATE_TRANSCRIBE_FAILED,
    STATE_INDETERMINATE,
    STATE_WRITEBACK_RETRY,
    STATE_VOID_REDO,
)

#: 合法迁移表：from_state -> 允许的 to_state 集合
ALLOWED_TRANSITIONS: dict = {
    STATE_PENDING_TRANSCRIBE: {STATE_TRANSCRIBING, STATE_TRANSCRIBE_FAILED},
    STATE_TRANSCRIBING: {STATE_PENDING_REVIEW, STATE_TRANSCRIBE_FAILED},
    STATE_TRANSCRIBE_FAILED: {STATE_PENDING_TRANSCRIBE},
    STATE_PENDING_REVIEW: {STATE_CONFIRMED, STATE_PENDING_SUPPLEMENT, STATE_INDETERMINATE},
    STATE_PENDING_SUPPLEMENT: {STATE_PENDING_REVIEW},
    STATE_INDETERMINATE: {STATE_PENDING_REVIEW, STATE_PENDING_SUPPLEMENT},
    STATE_CONFIRMED: {STATE_WRITTEN_BACK, STATE_WRITEBACK_RETRY},
    STATE_WRITEBACK_RETRY: {STATE_WRITTEN_BACK, STATE_WRITEBACK_RETRY},
    STATE_WRITTEN_BACK: {STATE_VOID_REDO},
    STATE_VOID_REDO: {STATE_PENDING_TRANSCRIBE},
}


class AuditEvent(BaseModel):
    """审计链单行：只增不改，含依据、秒数、确认人、参数版本与模型元数据。

    审计表没有 UPDATE / DELETE 通道；一旦落库不可修改（写入路径只 INSERT）。
    """

    event_id: str
    case_id: str
    event_type: str
    from_state: str = ""
    to_state: str = ""
    actor: str = "system"
    detail: str = ""
    basis_ref: str = ""
    evidence_start_ms: Optional[int] = None
    param_version: str = ""
    catalog_version: str = ""
    call_metadata: dict = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=datetime.now)


class WritebackReceipt(BaseModel):
    """写回回执：回执号 + 条目数 + 写回时刻 + 逐条成功失败。"""

    receipt_no: str
    case_id: str
    item_count: int = 0
    written_at: datetime = Field(default_factory=datetime.now)
    per_item: dict = Field(default_factory=dict)
    status: str = "ok"  # ok / partial / retry


class CaseRecord(BaseModel):
    """按笔分层的状态记录。

    幂等键 = sha256(dispense_no|audio_sha256)，与时间戳、重试次数无关。
    """

    case_id: str
    dispense_no: str = ""
    audio_sha256: str = ""
    audio_path: str = ""          # 录音只留路径与 sha256，本体不入库
    window_id: str = ""
    drug_code: str = ""
    drug_name: str = ""
    state: str = STATE_PENDING_TRANSCRIBE
    version: int = 1
    error_code: str = ""
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)
