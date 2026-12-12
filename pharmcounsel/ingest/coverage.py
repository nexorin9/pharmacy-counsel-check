"""医保支付参数 adapter：取不到即未判定并阻断写回。

乙类先行自付比例只认医保办外生参数表，发药明细里那一列与模型给的数值都不算数。
本仓没有该表，因此「缺失」是产品行为而不是异常插曲：

    缺该 drug_code      -> COVERAGE_PARAM_MISSING -> 该要素恒未判定、阻断写回
    effective_date 晚于发药时间 -> COVERAGE_PARAM_NOT_EFFECTIVE -> 参数不可用

取值与版本快照（param_version / effective_date）随 :class:`CoverageParam`
返回，可进审计链。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, Mapping, Optional

from ..errors import CoverageParamMissing, CoverageParamNotEffective
from ..models import VERDICT_UNKNOWN, CoverageParam, DispenseRecord
from .csv_tables import load_coverage_params


@dataclass(frozen=True)
class CoverageResolution:
    """给判定层的结论：取到参数 / 恒未判定（阻断写回）。"""

    verdict: str
    param: Optional[CoverageParam]
    writeback_blocked: bool
    reason: str = ""
    discarded_model_ratio: Optional[float] = None


class CoverageAdapter:
    """按 drug_code 索引医保支付参数。"""

    def __init__(self, params: Optional[Mapping[str, CoverageParam]] = None) -> None:
        self._params: Dict[str, CoverageParam] = dict(params or {})

    @classmethod
    def from_csv(cls, path: str | Path) -> "CoverageAdapter":
        return cls(load_coverage_params(path))

    def get(
        self,
        drug_code: str,
        dispense_time: datetime | str,
        *,
        model_ratio: Optional[float] = None,
    ) -> CoverageParam:
        """取该药的参数。``model_ratio`` 仅用于记录被丢弃的模型数值。"""
        param = self._params.get(drug_code)
        if param is None:
            raise CoverageParamMissing(
                f"医保参数表缺 drug_code={drug_code}：该要素恒未判定并阻断写回",
                drug_code=drug_code,
                discarded_model_ratio=model_ratio,
            )

        dispense_date = dispense_time.date() if isinstance(dispense_time, datetime) else (
            datetime.strptime(str(dispense_time)[:10], "%Y-%m-%d").date()
            if isinstance(dispense_time, str)
            else dispense_time
        )
        if param.effective_date and param.effective_date > dispense_date:
            raise CoverageParamNotEffective(
                f"医保参数 {drug_code} 生效日期 {param.effective_date} 晚于发药时间 {dispense_date}",
                drug_code=drug_code,
                effective_date=param.effective_date.isoformat(),
                dispense_date=dispense_date.isoformat(),
                param_version=param.param_version,
                discarded_model_ratio=model_ratio,
            )
        return param

    def resolve(
        self,
        drug_code: str,
        dispense_time: datetime | str,
        *,
        model_ratio: Optional[float] = None,
    ) -> CoverageResolution:
        """把失败路径显式编码为「未判定 + 阻断写回」，供判定层直接消费。"""
        try:
            param = self.get(drug_code, dispense_time, model_ratio=model_ratio)
        except CoverageParamMissing as exc:
            return CoverageResolution(
                verdict=VERDICT_UNKNOWN,
                param=None,
                writeback_blocked=True,
                reason=exc.code,
                discarded_model_ratio=model_ratio,
            )
        except CoverageParamNotEffective as exc:
            return CoverageResolution(
                verdict=VERDICT_UNKNOWN,
                param=None,
                writeback_blocked=True,
                reason=exc.code,
                discarded_model_ratio=model_ratio,
            )
        return CoverageResolution(
            verdict="ok",
            param=param,
            writeback_blocked=False,
            reason="",
            discarded_model_ratio=model_ratio,
        )

    def resolve_for_record(
        self,
        record: DispenseRecord,
        *,
        model_ratio: Optional[float] = None,
    ) -> CoverageResolution:
        return self.resolve(record.drug_code, record.dispense_time, model_ratio=model_ratio)


__all__ = ["CoverageResolution", "CoverageAdapter"]
