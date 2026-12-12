"""ASR 出站适配包。

这里的代码是**真实外发通路**：:mod:`pharmcounsel.asr.client` 用 ``requests``
向院内 OpenAI 兼容转写端点发 multipart 请求，凭据只从环境变量读。
测试替身（本地 HTTP stub / fake session）只存在于 ``tests/`` 数据层，
不是默认启动路径。

模块分工：

- ``client``：协议客户端、字段规范、错误码映射、能力声明读取；
- ``audio``：ffmpeg 规范化为 16k 单声道 s16le，坏文件显式报错；
- ``probe``：说话人能力探测，探测不到即 ``ASR_NO_SPEAKER``；
- ``turns``：话轮中间层，薄封装 ``ingest.turns_json.parse_turns``；
- ``retry``：退避重试、人工队列、零副作用与审计元数据；
- ``hotwords``：可选热词档，OpenAI 兼容端点请求体永远不带热词。
"""

from __future__ import annotations

from .client import AsrClient, AsrOutcome, RequestSpec, build_request, read_capabilities, transcribe
from .audio import NormalizedAudio, normalize_audio, probe_audio
from .hotwords import (
    HotwordConfig,
    assert_openai_request_has_no_hotwords,
    load_hotwords,
    native_hotword_params,
)
from .probe import SpeakerProbe, assert_speaker_available, probe_speaker
from .retry import (
    ERROR_SEMANTICS,
    ManualQueue,
    RetryAudit,
    RetryResult,
    apply_failure,
    assert_zero_side_effects,
    transcribe_with_retry,
)
from .turns import TurnsConversion, convert_response

__all__ = [
    "AsrOutcome",
    "AsrClient",
    "RequestSpec",
    "build_request",
    "read_capabilities",
    "transcribe",
    "NormalizedAudio",
    "normalize_audio",
    "probe_audio",
    "SpeakerProbe",
    "assert_speaker_available",
    "probe_speaker",
    "TurnsConversion",
    "convert_response",
    "ERROR_SEMANTICS",
    "ManualQueue",
    "RetryAudit",
    "RetryResult",
    "apply_failure",
    "assert_zero_side_effects",
    "transcribe_with_retry",
    "HotwordConfig",
    "assert_openai_request_has_no_hotwords",
    "load_hotwords",
    "native_hotword_params",
]
