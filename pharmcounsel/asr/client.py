"""真实 ASR 出站客户端（OpenAI 兼容转写协议）。

本模块是本轮外发门禁的**真实出站通路**：用 :mod:`requests` 向
``{asr_base_url}/v1/audio/transcriptions`` 发 multipart POST，
Authorization 头带 ``Bearer $ASR_API_KEY``，响应 ``verbose_json`` 交给
:func:`pharmcounsel.ingest.turns_json.parse_turns` 解析。

契约要点：

1. 凭据/端点/模型/超时只从 :class:`~pharmcounsel.config.Settings` 读，
   由 ``require("asr_base_url", "asr_api_key")`` 守门，代码内无硬编码；
2. ``session`` 可注入（默认新建 :class:`requests.Session`），便于测试，
   但默认路径是真实 HTTP 调用，不指向任何本地替身；
3. 错误语义映射固定：400/422 → ``ASR_BAD_RESPONSE``，401 →
   ``ASR_AUTH_FAILED``，5xx/连接失败 → ``ASR_UNREACHABLE``，读超时 →
   ``ASR_TIMEOUT``。所有错误都带 ``http_status`` / ``endpoint`` 上下文，
   供重试与审计取用；
4. OpenAI 兼容端点请求体**永远不含热词字段**，热词只用于原生 ``/asr``
   端点（见 :mod:`pharmcounsel.asr.hotwords`）。
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

import requests

from ..config import Settings
from ..errors import (
    AsrAuthFailed,
    AsrBadResponse,
    AsrTimeout,
    AsrUnreachable,
    ConfigMissing,
    IngestSchemaError,
)
from ..ingest.turns_json import TurnsResult, parse_turns
from .hotwords import assert_openai_request_has_no_hotwords

#: 请求路径与固定字段值（对外契约，与 docs/asr-contract.md 一致）
TRANSCRIPTIONS_PATH = "/v1/audio/transcriptions"
CAPABILITIES_PATH = "/v1/models"
RESPONSE_FORMAT = "verbose_json"
SPK_FLAG = "true"
MULTIPART_FILE_FIELD = "file"

#: 请求体中必须出现的字段（顺序即文档表格顺序）
REQUEST_DATA_FIELDS = ("model", "response_format", "spk")


def sha256_file(path: str | Path) -> str:
    """流式计算文件 sha256（原音频与规范化产物都只留这个值）。"""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_settings(settings: Optional[Settings]) -> Settings:
    return settings if settings is not None else Settings.from_env()


@dataclass
class RequestSpec:
    """一次转写请求的全部可核对字段。

    把字段拼装与真实发送拆开，测试可以逐项断言请求体而不发出网络流量；
    默认 ``transcribe`` 走的就是这里拼出来的字段，两者不会漂移。
    """

    endpoint: str
    files: Dict[str, Any]
    data: Dict[str, str]
    headers: Dict[str, str]
    timeout: float
    audio_sha256: str = ""

    def field_names(self) -> tuple[str, ...]:
        return tuple(sorted(self.data.keys()))


def build_request(
    settings: Settings,
    audio_path: str | Path,
    *,
    hotwords: Optional[Sequence[str]] = None,
) -> RequestSpec:
    """按契约拼装 multipart 请求。

    ``hotwords`` 参数仅为显式表达「OpenAI 兼容端点不接受热词」这一约束：
    一旦传入就报错，绝不把它塞进请求体。默认路径不传该参数，请求体恒为
    ``model`` + ``response_format=verbose_json`` + ``spk=true`` 三项。
    """
    settings.require("asr_base_url", "asr_api_key")
    source = Path(audio_path)
    if not source.is_file():
        raise AsrBadResponse(
            f"待转写音频不存在：{source}", audio_path=str(source)
        )

    data: Dict[str, str] = {
        "model": settings.asr_model,
        "response_format": RESPONSE_FORMAT,
        "spk": SPK_FLAG,
    }
    # 契约断言：热词不得进入 OpenAI 兼容端点请求体。
    assert_openai_request_has_no_hotwords(data)
    if hotwords:
        raise AsrBadResponse(
            "OpenAI 兼容端点 /v1/audio/transcriptions 不接受热词，"
            "热词仅用于原生 /asr 端点",
            endpoint=settings.asr_endpoint,
        )

    headers = {"Authorization": f"Bearer {settings.asr_api_key}"}
    # requests 的 multipart 字段：文件名 + 字节 + MIME。
    files: Dict[str, Any] = {
        MULTIPART_FILE_FIELD: (source.name, source.read_bytes(), "audio/wav"),
    }
    return RequestSpec(
        endpoint=settings.asr_endpoint,
        files=files,
        data=data,
        headers=headers,
        timeout=float(settings.asr_timeout),
        audio_sha256=sha256_file(source),
    )


@dataclass
class AsrOutcome:
    """一次成功转写的产物与调用元数据。"""

    raw: Dict[str, Any]
    turns: TurnsResult
    metadata: Dict[str, Any] = field(default_factory=dict)


def _metadata(
    spec: RequestSpec,
    *,
    status: Optional[int],
    elapsed_ms: int,
    retries: int = 0,
) -> Dict[str, Any]:
    """统一的调用审计元数据形状。"""
    return {
        "endpoint": spec.endpoint,
        "http_status": status,
        "elapsed_ms": elapsed_ms,
        "retries": retries,
        "model": spec.data.get("model", ""),
        "response_format": spec.data.get("response_format", ""),
        "spk": spec.data.get("spk", ""),
        "audio_sha256": spec.audio_sha256,
    }


def transcribe(
    audio_path: str | Path,
    *,
    settings: Optional[Settings] = None,
    session: Optional[requests.Session] = None,
) -> AsrOutcome:
    """真实发起一次转写调用。

    ``session`` 可注入以配合测试替身；未注入时使用真实
    :class:`requests.Session`，不指向任何本地 mock。
    """
    cfg = _load_settings(settings)
    spec = build_request(cfg, audio_path)
    owned_session = session is None
    active = session if session is not None else requests.Session()
    started = time.monotonic()
    try:
        response = active.post(
            spec.endpoint,
            files=spec.files,
            data=spec.data,
            headers=spec.headers,
            timeout=spec.timeout,
        )
    except requests.exceptions.ReadTimeout as exc:
        raise AsrTimeout(
            "ASR 转写读超时",
            endpoint=spec.endpoint,
            http_status=None,
            timeout_s=spec.timeout,
        ) from exc
    except requests.exceptions.ConnectionError as exc:
        raise AsrUnreachable(
            "ASR 服务不可达（连接失败）",
            endpoint=spec.endpoint,
            http_status=None,
        ) from exc
    except requests.exceptions.Timeout as exc:
        # 连接超时也归到不可达；读超时上面已单独归类。
        raise AsrTimeout(
            "ASR 转写超时",
            endpoint=spec.endpoint,
            http_status=None,
            timeout_s=spec.timeout,
        ) from exc
    except requests.exceptions.RequestException as exc:
        raise AsrUnreachable(
            f"ASR 出站请求失败：{type(exc).__name__}",
            endpoint=spec.endpoint,
            http_status=None,
        ) from exc
    finally:
        if owned_session:
            active.close()

    elapsed_ms = int((time.monotonic() - started) * 1000)
    status = getattr(response, "status_code", None)

    if status == 401:
        raise AsrAuthFailed(
            "ASR 鉴权失败（401），请检查 $ASR_API_KEY",
            endpoint=spec.endpoint,
            http_status=status,
            elapsed_ms=elapsed_ms,
        )
    if status in (400, 422):
        raise AsrBadResponse(
            f"ASR 响应协议错误（HTTP {status}）",
            endpoint=spec.endpoint,
            http_status=status,
            elapsed_ms=elapsed_ms,
        )
    if isinstance(status, int) and status >= 500:
        raise AsrUnreachable(
            f"ASR 服务返回 {status}",
            endpoint=spec.endpoint,
            http_status=status,
            elapsed_ms=elapsed_ms,
        )
    if not (isinstance(status, int) and 200 <= status < 300):
        raise AsrBadResponse(
            f"ASR 非成功状态码（HTTP {status}）",
            endpoint=spec.endpoint,
            http_status=status,
            elapsed_ms=elapsed_ms,
        )

    try:
        payload = response.json()
    except (ValueError, json.JSONDecodeError) as exc:
        raise AsrBadResponse(
            "ASR 响应不是合法 JSON",
            endpoint=spec.endpoint,
            http_status=status,
            elapsed_ms=elapsed_ms,
        ) from exc
    if not isinstance(payload, dict):
        raise AsrBadResponse(
            "ASR 响应不是 JSON 对象",
            endpoint=spec.endpoint,
            http_status=status,
            elapsed_ms=elapsed_ms,
        )

    try:
        turns = parse_turns(payload)
    except IngestSchemaError as exc:
        raise AsrBadResponse(
            f"ASR verbose_json 字段不符合约定：{exc.message}",
            endpoint=spec.endpoint,
            http_status=status,
            elapsed_ms=elapsed_ms,
        ) from exc

    return AsrOutcome(
        raw=payload,
        turns=turns,
        metadata=_metadata(spec, status=status, elapsed_ms=elapsed_ms),
    )


class AsrClient:
    """绑定一次运行配置与会话的客户端实例。

    ``session`` 可注入用于测试；不注入时内部每次调用新建真实 Session，
    默认启动路径不发往任何本地替身。
    """

    def __init__(
        self,
        settings: Optional[Settings] = None,
        session: Optional[requests.Session] = None,
    ) -> None:
        self.settings = settings
        self.session = session

    def transcribe(self, audio_path: str | Path) -> AsrOutcome:
        return transcribe(audio_path, settings=self.settings, session=self.session)

    def capabilities(self) -> Optional[Dict[str, Any]]:
        return read_capabilities(settings=self.settings, session=self.session)


def read_capabilities(
    *,
    settings: Optional[Settings] = None,
    session: Optional[requests.Session] = None,
) -> Optional[Dict[str, Any]]:
    """读服务能力声明 ``GET {asr_base_url}/v1/models``。

    声明里带 ``speaker`` / ``spk`` / ``speaker_diarization`` 即为支持。
    读不到（网络失败、非 JSON、无声明）返回 ``None``，由探测层改用短样本
    试调用；这是真实 GET 调用，不做任何本地替身假设。
    """
    cfg = _load_settings(settings)
    try:
        cfg.require("asr_base_url")
    except ConfigMissing:
        return None
    endpoint = cfg.asr_base_url.rstrip("/") + CAPABILITIES_PATH
    owned_session = session is None
    active = session if session is not None else requests.Session()
    try:
        response = active.get(endpoint, timeout=cfg.asr_timeout)
        if response.status_code != 200:
            return None
        payload = response.json()
    except (requests.exceptions.RequestException, ValueError):
        return None
    finally:
        if owned_session:
            active.close()
    return payload if isinstance(payload, dict) else None


__all__ = [
    "TRANSCRIPTIONS_PATH",
    "CAPABILITIES_PATH",
    "RESPONSE_FORMAT",
    "SPK_FLAG",
    "MULTIPART_FILE_FIELD",
    "REQUEST_DATA_FIELDS",
    "sha256_file",
    "RequestSpec",
    "AsrOutcome",
    "AsrClient",
    "build_request",
    "transcribe",
    "read_capabilities",
]
