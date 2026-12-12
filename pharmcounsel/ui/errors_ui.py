"""错态文案与一键复制诊断：每个错误码有对应说法，不是一块红色空屏。

文案只在这里维护一份，界面与诊断文本共用；错误码取自
``pharmcounsel.errors``。任何错误码都能给出「发生了什么 / 影响 / 下一步」，
未收录的码走兜底文案，绝不把异常对象直接甩给药师。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Mapping, Optional

from ..errors import PharmCounselError


@dataclass(frozen=True)
class ErrorCopy:
    """一个错误码的界面文案。"""

    code: str
    title: str
    description: str
    action: str = "重试这一笔"


def _copy(code: str, title: str, description: str, action: str = "重试这一笔") -> ErrorCopy:
    return ErrorCopy(code=code, title=title, description=description, action=action)


#: 错误码 → 文案（覆盖 errors.py 全部产品级错误码）
ERROR_COPY: Dict[str, ErrorCopy] = {
    "INGEST_SCHEMA_ERROR": _copy(
        "INGEST_SCHEMA_ERROR",
        "发药明细读不出来",
        "缺了必需列或表头无法识别，已列出缺哪列与实际列名；本笔未生成任何要素。",
        "让信息科核对取数视图列定义",
    ),
    "CATALOG_UNAVAILABLE": _copy(
        "CATALOG_UNAVAILABLE",
        "院内药品目录取不到",
        "该笔药名在目录里没有唯一条目，同类药品信息判未判定，不猜同类。",
        "让药学部核对目录版本与别名",
    ),
    "COVERAGE_PARAM_MISSING": _copy(
        "COVERAGE_PARAM_MISSING",
        "医保支付参数缺失",
        "参数表里没有这个药的先行自付比例，该要素恒未判定并阻断写回；模型给的数值一律丢弃。",
        "让医保办下发该药参数",
    ),
    "COVERAGE_PARAM_NOT_EFFECTIVE": _copy(
        "COVERAGE_PARAM_NOT_EFFECTIVE",
        "医保支付参数未生效",
        "参数生效日期晚于本笔发药时间，按未生效处理，判未判定、不取值。",
        "让医保办核对参数生效日期",
    ),
    "DISPENSE_AMBIGUOUS": _copy(
        "DISPENSE_AMBIGUOUS",
        "时间窗重叠命中多笔发药",
        "同一窗口这段时间对应不止一笔发药，拒绝自动匹配，避免把 A 药的话算到 B 药。",
        "人工选择归属的发药单",
    ),
    "ASR_NO_SPEAKER": _copy(
        "ASR_NO_SPEAKER",
        "转写结果没有说话人",
        "无法区分药师侧与患者侧，本笔全部要素判未判定并阻断写回，不退化为「整段当药师说」。",
        "让信息科确认院内转写是否启用说话人分离",
    ),
    "ASR_UNREACHABLE": _copy(
        "ASR_UNREACHABLE",
        "院内转写服务连不上",
        "端点无响应，本笔退回待转写，未生成任何要素、未发写回。",
        "让信息科确认转写服务是否在运行",
    ),
    "ASR_TIMEOUT": _copy(
        "ASR_TIMEOUT",
        "转写服务读超时",
        "等待响应超过配置时限，本笔退回待转写，未生成任何要素、未发写回。",
        "让信息科检查转写服务负载",
    ),
    "ASR_BAD_RESPONSE": _copy(
        "ASR_BAD_RESPONSE",
        "转写响应不符合约定",
        "响应缺 segments 或字段类型不对，按降级规则处理，不静默补字段。",
        "让信息科核对转写接口字段规范",
    ),
    "ASR_AUTH_FAILED": _copy(
        "ASR_AUTH_FAILED",
        "转写服务鉴权失败",
        "凭据无效或过期，本笔未生成要素、未发写回。",
        "让信息科更新转写服务凭据",
    ),
    "ASR_AUDIO_INVALID": _copy(
        "ASR_AUDIO_INVALID",
        "录音文件不可用",
        "探测失败、文件损坏或扩展名与内容不符，本笔未开始转写。",
        "重投一段符合规范的录音",
    ),
    "CONFIG_MISSING": _copy(
        "CONFIG_MISSING",
        "缺少必需的环境变量",
        "端点或凭据未配置，禁止静默用默认值连错地址。",
        "让信息科补齐缺失的环境变量",
    ),
    "MODEL_TIMEOUT": _copy(
        "MODEL_TIMEOUT",
        "模型调用超时",
        "模型网关读超时，已退回确定性兜底，未命中一律未判定、不推进业务状态。",
        "让信息科检查模型网关负载",
    ),
    "MODEL_PROTOCOL_ERROR": _copy(
        "MODEL_PROTOCOL_ERROR",
        "模型网关协议错误",
        "5xx 或连接失败，已退回确定性兜底，要素结论不受影响。",
        "让信息科检查模型网关状态",
    ),
    "MODEL_UNPARSABLE": _copy(
        "MODEL_UNPARSABLE",
        "模型响应无法解析",
        "响应不满足结构化约定，按不可解析处理，不做静默修补。",
        "让信息科核对模型输出 schema",
    ),
    "ILLEGAL_TRANSITION": _copy(
        "ILLEGAL_TRANSITION",
        "状态迁移不合法",
        "这一笔当前状态不允许该操作，状态未被改动。",
        "让管理员核对这笔的状态轨迹",
    ),
    "WRITEBACK_RETRYABLE": _copy(
        "WRITEBACK_RETRYABLE",
        "写回暂时失败",
        "台账服务 5xx 或超时，已按退避重投；已成功的条目不会重复写。",
        "让信息科检查台账服务状态",
    ),
    "WRITEBACK_PARTIAL": _copy(
        "WRITEBACK_PARTIAL",
        "写回部分成功",
        "只有部分条目写入台账，未成功条目会按同一幂等键重投。",
        "查看回执逐条状态",
    ),
    "WRITEBACK_GATED": _copy(
        "WRITEBACK_GATED",
        "写回被闸门拦住",
        "本笔存在适用的未判定项，逐条确认前不得把草稿当成已生效事实。",
        "补齐未判定项并逐条确认",
    ),
}

#: 未知错误码的兜底文案（按未判定处理，绝不猜结论）
FALLBACK_COPY = _copy(
    "PHARM_COUNSEL_ERROR",
    "这一笔没能跑完",
    "失败原因已记入诊断，本笔未生成要素、未发写回；点「复制诊断」发给信息科。",
    "复制诊断并联系信息科",
)


def error_copy(code: str) -> ErrorCopy:
    """按错误码取文案；未收录的码走兜底。"""
    return ERROR_COPY.get(code, FALLBACK_COPY)


def copy_for(error: PharmCounselError | str) -> ErrorCopy:
    """接受错误对象或错误码字符串。"""
    code = error.code if isinstance(error, PharmCounselError) else str(error)
    return error_copy(code)


def format_diagnostic(
    error: PharmCounselError | str,
    context: Optional[Mapping[str, object]] = None,
    *,
    retries: int = 0,
    elapsed_s: float = 0.0,
) -> str:
    """组装可一键复制的诊断文本：错误码 / 说明 / 上下文 / 重试次数 / 耗时。

    只带端点、HTTP 状态、耗时、重试次数这类排障信息，不带患者可识别明细。
    """
    spec = copy_for(error)
    err = error if isinstance(error, PharmCounselError) else None
    merged: Dict[str, object] = {}
    if err is not None:
        merged.update(err.context)
    if context:
        merged.update(context)
    lines = [
        f"[诊断] {spec.code} {spec.title}",
        spec.description,
        f"重试次数：{retries}",
        f"耗时：{elapsed_s:.1f}s",
    ]
    if merged:
        lines.append("上下文：")
        for key in sorted(merged):
            lines.append(f"  {key} = {merged[key]}")
    return "\n".join(lines)
