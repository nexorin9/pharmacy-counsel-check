"""模型网关包：单一 ModelGateway + 确定性兜底 + 调用审计。

业务层只从本包拿模型能力，不接触任何厂商 SDK。
"""

from __future__ import annotations

from .audit import AuditStore, CallAudit, HumanOverride, hash_request, new_call_id
from .fallback import (
    apply_human_override,
    get_default_audit_store,
    fallback_classify_roles,
    fallback_extract_elements,
    fallback_resolve_drug_candidates,
    record_fallback_call,
)
from .gateway import ModelGateway
from .schemas import (
    DrugCandidateResponse,
    ElementExtractResponse,
    RoleClassifyResponse,
)

__all__ = [
    "ModelGateway",
    "AuditStore",
    "CallAudit",
    "HumanOverride",
    "hash_request",
    "new_call_id",
    "RoleClassifyResponse",
    "ElementExtractResponse",
    "DrugCandidateResponse",
    "fallback_classify_roles",
    "fallback_extract_elements",
    "fallback_resolve_drug_candidates",
    "get_default_audit_store",
    "record_fallback_call",
    "apply_human_override",
]
