"""运维通道：python -m pharmcounsel.cli

四个子命令，定位是排障与无人值守跑批，不是主界面（主界面是桌面常驻小工具）：

- ``check``  跑一次核对并落逐条核对表；
- ``retry``  把失败笔退回可重试状态（转写失败 → 待转写）；
- ``export`` 周度缺项汇总 CSV（UTF-8 BOM，按要素与品种两维度）；
- ``replay`` 端到端回放记录（逐步状态、耗时、错误码，脱敏）。

``check`` 的原有行为保持不变。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Optional

from .errors import PharmCounselError
from .models import STATE_PENDING_TRANSCRIBE, STATE_TRANSCRIBE_FAILED, STATE_WRITEBACK_RETRY
from .pipeline import DEFAULT_EXPECTATIONS, run_check
from .report import render_console, write_verdicts_csv
from .state import StateStore
from .weekly import export_weekly_csv


def _parse_date(value: Optional[str]) -> Optional[date]:
    if not value:
        return None
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise argparse.ArgumentTypeError(f"日期格式应为 YYYY-MM-DD：{value}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m pharmcounsel.cli",
        description="门诊药房用药交代要素核验 · 运维通道",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="跑一次要素核对并落核对表")
    check.add_argument(
        "--sample",
        required=True,
        help="样例输入目录（含发药明细 xlsx / 转写结果 JSON / 目录与参数 CSV）",
    )
    check.add_argument(
        "--out",
        default="out/verdicts.csv",
        help="核对表输出路径（默认 out/verdicts.csv，UTF-8 BOM 便于 Excel 打开）",
    )
    check.add_argument(
        "--expectations",
        default=None,
        help=f"院内品种交代要点配置（默认 {DEFAULT_EXPECTATIONS}）",
    )
    check.add_argument(
        "--quiet",
        action="store_true",
        help="只落盘，不打印摘要",
    )

    retry = sub.add_parser("retry", help="把失败笔退回可重试状态")
    retry.add_argument(
        "--db",
        default="~/.pharmcounsel/state.db",
        help="本机状态库路径（默认 ~/.pharmcounsel/state.db）",
    )
    retry.add_argument("--case-id", default=None, help="只重试指定 case_id；缺省重试全部失败笔")
    retry.add_argument("--quiet", action="store_true", help="不打印摘要")

    export = sub.add_parser("export", help="导出周度缺项汇总 CSV（按要素与品种）")
    export.add_argument("--sample", required=True, help="样例 / 投递输入目录")
    export.add_argument(
        "--out", default="out/weekly-summary.csv", help="汇总 CSV 输出路径"
    )
    export.add_argument("--since", type=_parse_date, default=None, help="起始日期 YYYY-MM-DD")
    export.add_argument("--until", type=_parse_date, default=None, help="结束日期 YYYY-MM-DD")
    export.add_argument("--expectations", default=None, help="院内品种交代要点配置")
    export.add_argument("--quiet", action="store_true", help="不打印摘要")

    replay = sub.add_parser("replay", help="端到端回放：逐步状态与耗时（脱敏）")
    replay.add_argument("--sample", required=True, help="样例 / 投递输入目录")
    replay.add_argument("--out", default="out/replay.json", help="回放记录输出路径")
    replay.add_argument("--dispense", default=None, help="只回放指定发药单号")
    replay.add_argument("--expectations", default=None, help="院内品种交代要点配置")
    replay.add_argument("--quiet", action="store_true", help="不打印摘要")

    return parser


# --------------------------------------------------------------------------- 子命令实现


def _cmd_check(args) -> int:
    try:
        result = run_check(args.sample, args.expectations)
    except PharmCounselError as exc:
        print(f"核对失败：{exc}", file=sys.stderr)
        return 2
    out_path = write_verdicts_csv(result.verdicts, args.out)
    if not args.quiet:
        print(render_console(result, out_path))
    return 0


def _cmd_retry(args) -> int:
    store = StateStore(args.db)
    try:
        candidates = [
            case
            for case in store.list_cases()
            if case.state in (STATE_TRANSCRIBE_FAILED, STATE_WRITEBACK_RETRY)
        ]
        if args.case_id:
            candidates = [case for case in candidates if case.case_id == args.case_id]
        reset: list[str] = []
        kept: list[str] = []
        for case in candidates:
            if case.state == STATE_TRANSCRIBE_FAILED:
                store.transition(
                    case.case_id,
                    STATE_PENDING_TRANSCRIBE,
                    actor="cli:retry",
                    detail="人工发起重试",
                )
                reset.append(case.case_id)
            else:
                # 写回失败待重投仍可重试：保持状态，由写回层按同一幂等键重投
                kept.append(case.case_id)
        if not args.quiet:
            print(
                f"重试：退回待转写 {len(reset)} 笔；写回待重投 {len(kept)} 笔"
            )
            for case_id in reset + kept:
                print(f"  {case_id}")
        return 0
    finally:
        store.close()


def _cmd_export(args) -> int:
    try:
        result = run_check(args.sample, args.expectations)
    except PharmCounselError as exc:
        print(f"汇总失败：{exc}", file=sys.stderr)
        return 2
    target = export_weekly_csv(
        result.verdicts, args.out, since=args.since, until=args.until
    )
    if not args.quiet:
        counts = result.counts()
        print(
            f"周度缺项汇总：漏项 {counts['miss']} 条 → {target}"
            "（UTF-8 BOM，按要素与品种两维度）"
        )
    return 0


def _cmd_replay(args) -> int:
    try:
        result = run_check(args.sample, args.expectations)
    except PharmCounselError as exc:
        print(f"回放失败：{exc}", file=sys.stderr)
        return 2

    started = datetime.now()
    steps: list[dict] = []
    for verdict in result.verdicts:
        if args.dispense and verdict.dispense_no != args.dispense:
            continue
        steps.append(
            {
                "dispense_no": verdict.dispense_no,
                "state": "pending_review",
                "element_id": verdict.element_id,
                "verdict": verdict.verdict,
                "basis_ref": verdict.basis_ref,
                "evidence_start_s": (
                    round(verdict.evidence_start_ms / 1000.0, 1)
                    if verdict.evidence_start_ms is not None
                    else None
                ),
                "error_code": "",
                "note": verdict.note,
            }
        )
    for skipped in result.skipped_rows if not args.dispense else ():
        steps.append(
            {
                "dispense_no": "",
                "state": "pending_transcribe",
                "element_id": "",
                "verdict": "",
                "basis_ref": "",
                "evidence_start_s": None,
                "error_code": skipped.reason,
                "note": skipped.detail,
            }
        )
    record = {
        "replayed_at": started.isoformat(timespec="seconds"),
        "elapsed_s": round((datetime.now() - started).total_seconds(), 3),
        "source_dir": result.source_dir,
        "steps": steps,
        "counts": result.counts(),
        "desensitized": True,
    }
    target = Path(args.out)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(record, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    if not args.quiet:
        print(f"回放记录：{len(steps)} 步 → {target}（不含音频本体与患者可识别明细）")
    return 0


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    handlers = {
        "check": _cmd_check,
        "retry": _cmd_retry,
        "export": _cmd_export,
        "replay": _cmd_replay,
    }
    handler = handlers.get(args.command)
    if handler is None:
        parser.error(f"未知子命令：{args.command}")
        return 2
    return handler(args)


if __name__ == "__main__":
    raise SystemExit(main())
