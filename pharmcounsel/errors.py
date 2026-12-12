"""产品级错误码。

每个错误码对应一条可观测的降级路径：报错时绝不静默改数据，
要素结论保持「未判定」，写回动作被阻断。
"""


class PharmCounselError(Exception):
    """本产品所有业务错误的基类。"""

    code = "PHARM_COUNSEL_ERROR"

    def __init__(self, message: str = "", **context: object) -> None:
        super().__init__(message or self.code)
        self.message = message or self.code
        self.context = context

    def __str__(self) -> str:  # pragma: no cover - 仅用于日志可读性
        if not self.context:
            return f"[{self.code}] {self.message}"
        detail = ", ".join(f"{k}={v}" for k, v in sorted(self.context.items()))
        return f"[{self.code}] {self.message} ({detail})"


class IngestSchemaError(PharmCounselError):
    """取数失败：缺列、表头无法识别、文件不可读。"""

    code = "INGEST_SCHEMA_ERROR"


class CatalogUnavailable(PharmCounselError):
    """院内药品目录取不到，或该笔药名在目录里没有唯一条目。"""

    code = "CATALOG_UNAVAILABLE"


class CoverageParamMissing(PharmCounselError):
    """医保支付参数表里没有该 drug_code 的乙类先行自付比例。"""

    code = "COVERAGE_PARAM_MISSING"


class CoverageParamNotEffective(PharmCounselError):
    """医保支付参数存在，但生效日期晚于本笔发药时间。"""

    code = "COVERAGE_PARAM_NOT_EFFECTIVE"


class DispenseAmbiguous(PharmCounselError):
    """时间窗重叠命中多笔发药，拒绝自动匹配。"""

    code = "DISPENSE_AMBIGUOUS"


class AsrNoSpeaker(PharmCounselError):
    """转写响应不带说话人，无法区分药师侧与患者侧。"""

    code = "ASR_NO_SPEAKER"


class AsrUnreachable(PharmCounselError):
    """转写服务不可达。"""

    code = "ASR_UNREACHABLE"


class AsrTimeout(PharmCounselError):
    """转写服务读超时。"""

    code = "ASR_TIMEOUT"


class AsrBadResponse(PharmCounselError):
    """转写响应字段不符合约定。"""

    code = "ASR_BAD_RESPONSE"


class AsrAuthFailed(PharmCounselError):
    """转写服务鉴权失败（401）。"""

    code = "ASR_AUTH_FAILED"


class AsrAudioInvalid(PharmCounselError):
    """音频探测失败、损坏或扩展名与内容不符。"""

    code = "ASR_AUDIO_INVALID"


class ConfigMissing(PharmCounselError):
    """外发端点的环境变量缺失，禁止静默用默认值连错地址。"""

    code = "CONFIG_MISSING"


class ModelTimeout(PharmCounselError):
    """模型网关读超时。"""

    code = "MODEL_TIMEOUT"


class ModelProtocolError(PharmCounselError):
    """模型网关 5xx 或连接失败。"""

    code = "MODEL_PROTOCOL_ERROR"


class ModelUnparsable(PharmCounselError):
    """模型响应不满足结构化 schema。"""

    code = "MODEL_UNPARSABLE"


class IllegalTransition(PharmCounselError):
    """状态机非法迁移，绝不静默改状态。"""

    code = "ILLEGAL_TRANSITION"


class WritebackRetryable(PharmCounselError):
    """写回 5xx / 超时，可退避重投。"""

    code = "WRITEBACK_RETRYABLE"


class WritebackPartial(PharmCounselError):
    """写回部分成功，只重投未成功条目。"""

    code = "WRITEBACK_PARTIAL"


class WritebackGated(PharmCounselError):
    """存在未判定项，写回动作被门控拒绝。"""

    code = "WRITEBACK_GATED"
