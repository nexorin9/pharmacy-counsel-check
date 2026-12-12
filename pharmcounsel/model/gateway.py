"""单一 ModelGateway：一种 OpenAI-compatible 协议，只做三件不可替代的事。

协议固定为 ``POST {model_base_url}/v1/chat/completions``，bearer 凭据与
model / timeout 全部来自 :class:`~pharmcounsel.config.Settings`。业务层不碰
厂商 SDK：本模块是模型能力的唯一入口。

三件事：
1. classify_roles    匿名 spk → 药师侧 / 患者侧 / 无法判定；
2. extract_elements 口语改述 → 要素 id + 证据句 + 置信度；
3. resolve_drug_candidates 药名别名 → 目录 drug_code 候选 + 置信度。

失败语义严格三分：超时 ModelTimeout、协议/连接错 ModelProtocolError、
响应不合 schema ModelUnparsable。三类各有独立错误码、有限重试（上限 2 次，
指数退避）与审计；失败路径零副作用——本模块不接触要素表、状态机与写回，
失败时只抛错并落审计，绝不把未判定改写成漏项。
"""

from __future__ import annotations

import json
import time
from typing import Any, Callable, List, Optional, Sequence

import requests
from pydantic import BaseModel, ValidationError

from ..config import DEFAULT_MODEL_NAME, DEFAULT_MODEL_TIMEOUT, Settings
from ..errors import ModelProtocolError, ModelTimeout, ModelUnparsable
from ..models import CatalogEntry, Turn
from .audit import AuditStore, CallAudit, hash_request, new_call_id
from .schemas import (
    SOURCE_AI,
    CatalogHint,
    DrugCandidateRequest,
    DrugCandidateResponse,
    ElementExtractRequest,
    ElementExtractResponse,
    RoleClassifyRequest,
    RoleClassifyResponse,
    SpeechTurn,
    StrictModel,
)

#: 有限重试上限（重试次数，不含首次调用）
DEFAULT_MAX_RETRIES = 2
#: 指数退避基数（秒），第 n 次重试等待 base * 2**n
DEFAULT_BACKOFF_BASE = 0.5

_SYSTEM_PROMPT = (
    "你是门诊药房用药交代核验的结构化标注助手。只输出严格 JSON，不要输出解释文字。"
    "不要输出剂量数值、百分比或任何业务数值，只输出要素 id、证据原话与置信度。"
    "判不准时输出空列表或无法判定，不要猜测。"
)

_ROLES_PROMPT = (
    "把匿名说话人标成药师侧(pharmacist)、患者侧(patient)或无法判定(unknown)。"
    "只判哪一侧是药师，不判执业资质或身份。置信度是 0..1 的数值。\n"
    "输出 JSON：{\"assignments\":[{\"spk\":\"SPK0\",\"role\":\"pharmacist\","
    "\"confidence\":0.8,\"evidence\":\"原话片段\"}],\"reason\":\"\"}\n"
    "输入话轮："
)

_ELEMENTS_PROMPT = (
    "把口语化交代映射到给定 element_id，每条给原话证据句与 0..1 置信度。"
    "只输出要素 id / 证据句 / 置信度，禁止输出任何剂量或比例数值。\n"
    "输出 JSON：{\"items\":[{\"element_id\":\"frequency\","
    "\"evidence_text\":\"一天三次\",\"confidence\":0.9,\"turn_id\":\"t1\"}]}\n"
    "输入（候选要素清单 + 话轮）："
)

_DRUGS_PROMPT = (
    "把口语药名映射到目录候选 drug_code，只从给定 catalog 里选，"
    "多候选可全列但每个给 0..1 置信度。不要发明目录里没有的编码。\n"
    "输出 JSON：{\"candidates\":[{\"drug_code\":\"...\",\"confidence\":0.7,"
    "\"matched_name\":\"原话药名\"}]}\n"
    "输入（口语药名 + 目录候选）："
)


def _check_roles(value: StrictModel, request_payload: dict) -> None:
    """语义校验：角色只能指向输入里真实出现的 spk，且不重复。"""
    assert isinstance(value, RoleClassifyResponse)
    allowed = {turn["spk"] for turn in request_payload.get("turns", [])}
    seen = set()
    for assignment in value.assignments:
        if assignment.spk not in allowed:
            raise ModelUnparsable("模型返回了输入里不存在的说话人", spk=assignment.spk)
        if assignment.spk in seen:
            raise ModelUnparsable("模型对同一说话人返回多条角色", spk=assignment.spk)
        seen.add(assignment.spk)


def _check_elements(value: StrictModel, request_payload: dict) -> None:
    """语义校验：要素 id 必须属于候选清单，证据句不能为空。"""
    assert isinstance(value, ElementExtractResponse)
    allowed = set(request_payload.get("element_ids", []))
    seen = set()
    for item in value.items:
        if item.element_id not in allowed:
            raise ModelUnparsable("模型返回了未要求的要素 id", element_id=item.element_id)
        if item.element_id in seen:
            raise ModelUnparsable("模型对同一要素返回多条证据", element_id=item.element_id)
        seen.add(item.element_id)
        if not item.evidence_text.strip():
            raise ModelUnparsable("模型返回了空证据句", element_id=item.element_id)


def _check_drugs(value: StrictModel, request_payload: dict) -> None:
    """语义校验：候选 drug_code 必须来自请求携带的目录。"""
    assert isinstance(value, DrugCandidateResponse)
    allowed = {hint["drug_code"] for hint in request_payload.get("catalog", [])}
    for candidate in value.candidates:
        if candidate.drug_code not in allowed:
            raise ModelUnparsable("模型返回了目录里没有的 drug_code", drug_code=candidate.drug_code)


def _force_source(value: BaseModel, source: str = SOURCE_AI) -> None:
    """来源由本网关写入，模型自报的 source 一律归一，避免伪造来源。"""
    if hasattr(value, "source"):
        setattr(value, "source", source)
    for field_name in ("assignments", "items", "candidates"):
        group = getattr(value, field_name, None)
        if group is None:
            continue
        for item in group:
            if hasattr(item, "source"):
                setattr(item, "source", source)


class ModelGateway:
    """模型能力的单一网关。失败时只抛错 + 落审计，绝不改业务数据。"""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        *,
        session: Optional[Any] = None,
        audit_store: Optional[AuditStore] = None,
        max_retries: int = DEFAULT_MAX_RETRIES,
        backoff_base: float = DEFAULT_BACKOFF_BASE,
        sleep: Optional[Callable[[float], None]] = None,
    ) -> None:
        self.settings = settings if settings is not None else Settings.from_env()
        # 缺配置明确报出环境变量名（MODEL_BASE_URL / MODEL_API_KEY），不静默连错地址
        self.settings.require("model_base_url", "model_api_key")
        self.endpoint = self.settings.model_base_url.rstrip("/") + "/v1/chat/completions"
        self.api_key = self.settings.model_api_key
        self.model_name = self.settings.model_name or DEFAULT_MODEL_NAME
        self.timeout = float(self.settings.model_timeout or DEFAULT_MODEL_TIMEOUT)
        self.session = session if session is not None else requests.Session()
        self.audit_store = audit_store if audit_store is not None else AuditStore()
        self.max_retries = max(0, int(max_retries))
        self.backoff_base = float(backoff_base)
        self._sleep = sleep if sleep is not None else time.sleep

    # ------------------------------------------------------------------
    # 对外三件事
    # ------------------------------------------------------------------

    def classify_roles(self, turns: Sequence[Turn]) -> RoleClassifyResponse:
        """匿名 spk → 药师侧 / 患者侧 / 无法判定。"""
        request = RoleClassifyRequest(
            turns=[SpeechTurn(turn_id=t.turn_id, spk=t.spk, text=t.text) for t in turns]
        )
        payload = request.model_dump(mode="json")
        response = self._call(
            operation="classify_roles",
            prompt=_ROLES_PROMPT + json.dumps(payload, ensure_ascii=False),
            response_cls=RoleClassifyResponse,
            request_payload=payload,
            semantic_check=_check_roles,
        )
        _force_source(response)
        return response

    def extract_elements(
        self,
        turns: Sequence[Turn],
        element_ids: Sequence[str],
        drug_name: str = "",
    ) -> ElementExtractResponse:
        """口语改述 → element_id + 证据句 + 置信度（无业务数值）。"""
        request = ElementExtractRequest(
            turns=[SpeechTurn(turn_id=t.turn_id, spk=t.spk, text=t.text) for t in turns],
            element_ids=list(element_ids),
            drug_name=drug_name,
        )
        payload = request.model_dump(mode="json")
        response = self._call(
            operation="extract_elements",
            prompt=_ELEMENTS_PROMPT + json.dumps(payload, ensure_ascii=False),
            response_cls=ElementExtractResponse,
            request_payload=payload,
            semantic_check=_check_elements,
        )
        _force_source(response)
        return response

    def resolve_drug_candidates(
        self,
        names: Sequence[str],
        catalog: Sequence[CatalogEntry],
    ) -> DrugCandidateResponse:
        """药名别名 → 目录候选 drug_code + 置信度。"""
        request = DrugCandidateRequest(
            names=list(names),
            catalog=[CatalogHint(drug_code=e.drug_code, names=e.all_names()) for e in catalog],
        )
        payload = request.model_dump(mode="json")
        response = self._call(
            operation="resolve_drug_candidates",
            prompt=_DRUGS_PROMPT + json.dumps(payload, ensure_ascii=False),
            response_cls=DrugCandidateResponse,
            request_payload=payload,
            semantic_check=_check_drugs,
        )
        _force_source(response)
        return response

    # ------------------------------------------------------------------
    # 协议与重试
    # ------------------------------------------------------------------

    def _headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    def _body(self, prompt: str) -> dict:
        return {
            "model": self.model_name,
            "messages": [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0,
            "response_format": {"type": "json_object"},
        }

    @staticmethod
    def _parse_content(response: Any) -> dict:
        """从 OpenAI-compatible chat 响应里取出 JSON 对象。"""
        data = response.json()
        if not isinstance(data, dict):
            raise ModelUnparsable("响应体不是 JSON 对象")
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise ModelUnparsable("响应缺少 choices")
        message = choices[0].get("message")
        if not isinstance(message, dict) or "content" not in message:
            raise ModelUnparsable("响应缺少 message.content")
        content = message["content"]
        if isinstance(content, dict):
            return content
        if isinstance(content, str):
            parsed = json.loads(content)
            if not isinstance(parsed, dict):
                raise ModelUnparsable("message.content 不是 JSON 对象")
            return parsed
        raise ModelUnparsable("message.content 类型不支持")

    def _call(
        self,
        *,
        operation: str,
        prompt: str,
        response_cls: type[BaseModel],
        request_payload: dict,
        semantic_check: Callable[[BaseModel, dict], None],
    ) -> BaseModel:
        """发一次逻辑调用：内部最多 1 + max_retries 次 HTTP 尝试。

        三类错误统一走这里：可重试错误按指数退避再试，重试用尽后落审计
        并抛出对应错误码；任何一步都不碰业务状态。
        """
        call_id = new_call_id()
        input_hash = hash_request(request_payload)
        started = time.perf_counter()
        http_status: Optional[int] = None
        last_error: Optional[Exception] = None
        body = self._body(prompt)

        for attempt in range(self.max_retries + 1):
            try:
                response = self.session.post(
                    self.endpoint,
                    json=body,
                    headers=self._headers(),
                    timeout=self.timeout,
                )
            except requests.exceptions.Timeout as exc:
                last_error = ModelTimeout("模型网关读超时", endpoint=self.endpoint, attempt=attempt + 1)
            except requests.exceptions.ConnectionError as exc:
                last_error = ModelProtocolError("模型网关连接失败", endpoint=self.endpoint, attempt=attempt + 1)
            except requests.exceptions.RequestException as exc:
                last_error = ModelProtocolError("模型网关请求失败", endpoint=self.endpoint, attempt=attempt + 1)
            else:
                http_status = getattr(response, "status_code", None)
                if http_status is None or not 200 <= http_status < 300:
                    last_error = ModelProtocolError(
                        "模型网关 HTTP 状态异常", http_status=http_status, attempt=attempt + 1
                    )
                else:
                    try:
                        parsed = self._parse_content(response)
                        value = response_cls.model_validate(parsed)
                        semantic_check(value, request_payload)
                    except ValidationError as exc:
                        last_error = ModelUnparsable("模型响应不满足 schema", detail=str(exc)[:500])
                    except (ValueError, TypeError, KeyError) as exc:
                        last_error = ModelUnparsable("模型响应不可解析", detail=str(exc)[:500])
                    except ModelUnparsable as exc:
                        last_error = exc
                    else:
                        self._record_audit(
                            call_id=call_id,
                            operation=operation,
                            input_hash=input_hash,
                            started=started,
                            http_status=http_status,
                            attempts=attempt + 1,
                        )
                        return value

            if attempt < self.max_retries:
                self._sleep(self.backoff_base * (2 ** attempt))
                continue
            break

        # 重试用尽：落审计（含重试计数与错误码）后抛出最后一种错误
        code = getattr(last_error, "code", "MODEL_ERROR") if last_error else "MODEL_ERROR"
        self._record_audit(
            call_id=call_id,
            operation=operation,
            input_hash=input_hash,
            started=started,
            http_status=http_status,
            attempts=self.max_retries + 1,
            error_code=str(code),
        )
        assert last_error is not None
        raise last_error

    def _record_audit(
        self,
        *,
        call_id: str,
        operation: str,
        input_hash: str,
        started: float,
        http_status: Optional[int],
        attempts: int,
        error_code: str = "",
    ) -> CallAudit:
        audit = CallAudit(
            call_id=call_id,
            operation=operation,
            model_name=self.model_name,
            input_hash=input_hash,
            elapsed_ms=int((time.perf_counter() - started) * 1000),
            http_status=http_status,
            endpoint=self.endpoint,
            attempts=attempts,
            retry_count=max(0, attempts - 1),
            error_code=error_code,
        )
        return self.audit_store.record(audit)


__all__ = ["ModelGateway", "DEFAULT_MAX_RETRIES", "DEFAULT_BACKOFF_BASE"]
