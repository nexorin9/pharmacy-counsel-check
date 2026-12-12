"""三端点接口字段规范（机器可读真源）。

文件名含 ``field_spec``：这是出站契约的机器可读字段字典，三形态取数 adapter、
ASR 客户端与写回客户端都按本模块声明的字段拼装/解析；字段改名即在此登记，
并同步 docs/field-dictionary.md（人类可读版）。

凭据只从环境变量读，代码内无硬编码（见 config.py）。
"""

from __future__ import annotations

from typing import Dict, List, Tuple

# ── 1. ASR 出站：POST /v1/audio/transcriptions ──────────────────────────────
ASR_TRANSCRIPTIONS_PATH = "/v1/audio/transcriptions"
ASR_RESPONSE_FORMAT = "verbose_json"
#: multipart 请求字段（顺序即字段规范表顺序）
ASR_REQUEST_FIELDS: Tuple[str, ...] = ("file", "model", "response_format", "spk")
#: verbose_json 响应字段
ASR_RESPONSE_FIELDS: Tuple[str, ...] = ("segments", "text", "language", "duration")
ASR_SEGMENT_FIELDS: Tuple[str, ...] = ("start", "end", "text", "speaker")

# ── 2. HIS 读：GET /api/v1/pharmacy/dispenses ────────────────────────────────
HIS_DISPENSES_PATH = "/api/v1/pharmacy/dispenses"
#: DispenseRecord 的统一内部字段（三形态 adapter 逐字段相等）
DISPENSE_FIELDS: Tuple[str, ...] = (
    "dispense_no",
    "drug_code",
    "drug_name",
    "spec",
    "qty",
    "insurance_class",
    "pre_pay_ratio",
    "prescription_no",
    "window_id",
    "dispense_time",
)

# ── 3. 药房写回：POST /api/v1/counsel-records ────────────────────────────────
PHARMACY_RECORDS_PATH = "/api/v1/counsel-records"
WRITEBACK_FIELDS: Tuple[str, ...] = (
    "dispense_no",
    "element_id",
    "verdict",
    "evidence_start_s",
    "basis_ref",
    "confirmer",
    "param_version",
    "catalog_version",
)
WRITEBACK_IDEMPOTENCY_HEADER = "Idempotency-Key"

# ── 4. 药品目录 / 医保参数 ───────────────────────────────────────────────────
CATALOG_FIELDS: Tuple[str, ...] = (
    "drug_code",
    "generic_name",
    "brand_names",
    "alias",
    "spec",
    "hospital_code",
    "catalog_version",
)
COVERAGE_FIELDS: Tuple[str, ...] = (
    "drug_code",
    "pre_pay_ratio",
    "param_version",
    "effective_date",
)

#: 凭据环境变量名（与 config.py 的 ENV_* 常量一致）
CREDENTIAL_ENV: Dict[str, str] = {
    "asr": "ASR_API_KEY",
    "his": "HIS_API_TOKEN",
    "pharmacy": "PHARMACY_TOKEN",
    "model": "MODEL_API_KEY",
}

#: 出站端点环境变量名
ENDPOINT_ENV: Dict[str, str] = {
    "asr": "ASR_BASE_URL",
    "his": "HIS_BASE_URL",
    "pharmacy": "PHARMACY_BASE_URL",
    "model": "MODEL_BASE_URL",
}


def all_field_groups() -> Dict[str, List[str]]:
    """返回全部字段组（供文档生成与自检使用）。"""
    return {
        "asr_request": list(ASR_REQUEST_FIELDS),
        "asr_response": list(ASR_RESPONSE_FIELDS),
        "asr_segment": list(ASR_SEGMENT_FIELDS),
        "dispense": list(DISPENSE_FIELDS),
        "writeback": list(WRITEBACK_FIELDS),
        "catalog": list(CATALOG_FIELDS),
        "coverage": list(COVERAGE_FIELDS),
    }
