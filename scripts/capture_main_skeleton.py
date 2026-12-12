"""采集主屏骨架的真实运行截图。

这些图是**产品主屏的真实渲染**：真令牌、真 ``theme.qss``、真 PySide6、
真判定结果（跑的是 ``pharmcounsel.pipeline.run_check``，输入是 ``tests/samples/``）。

四个状态各一张：满数据（ready）、加载中、空态、错态。

用法::

    python3 scripts/capture_main_skeleton.py
"""

from __future__ import annotations

import io
import os
import sys
from contextlib import redirect_stderr
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import qInstallMessageHandler  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pharmcounsel.elements import ELEMENTS  # noqa: E402
from pharmcounsel.ingest import load_sample_bundle  # noqa: E402
from pharmcounsel.pipeline import run_check  # noqa: E402
from pharmcounsel.role import apply_roles, attribute_roles  # noqa: E402
from pharmcounsel.ui import theme  # noqa: E402
from pharmcounsel.ui.main_window import MainWindow  # noqa: E402
from pharmcounsel.ui.models import ElementRow, TurnRow  # noqa: E402
from pharmcounsel.ui.states import STATE_EMPTY, STATE_LOADING  # noqa: E402

SHOTS_DIR = ROOT / "docs" / "screenshots"
SAMPLE_DIR = ROOT / "tests" / "samples"


def build_rows(sample_dir: Path):
    """用真实判定结果与真实话轮填主屏。"""
    bundle = load_sample_bundle(sample_dir)
    result = run_check(sample_dir)

    roles, _confidence, _note = attribute_roles(bundle.turns.turns)
    apply_roles(bundle.turns.turns, roles)

    turns = [
        TurnRow(
            turn_id=turn.turn_id,
            spk=turn.spk,
            text=turn.text,
            start_ms=turn.start_ms,
            end_ms=turn.end_ms,
            role=turn.role or "unknown",
        )
        for turn in bundle.turns.turns
    ]

    # 取判定结果最齐的一笔做主屏展示
    by_dispense = {}
    for verdict in result.verdicts:
        by_dispense.setdefault(verdict.dispense_no, []).append(verdict)
    dispense_no = ""
    rows = []
    if by_dispense:
        dispense_no = sorted(by_dispense, key=lambda key: (-len(by_dispense[key]), key))[0]
        verdicts = {verdict.element_id: verdict for verdict in by_dispense[dispense_no]}
        for spec in ELEMENTS:
            verdict = verdicts.get(spec.element_id)
            rows.append(
                ElementRow(
                    element_id=spec.element_id,
                    element_name=spec.name,
                    verdict=verdict.verdict if verdict else "unknown",
                    evidence_text=verdict.evidence_text if verdict else "",
                    evidence_start_ms=verdict.evidence_start_ms if verdict else None,
                    evidence_end_ms=verdict.evidence_end_ms if verdict else None,
                    basis_ref=verdict.basis_ref if verdict else "",
                    note=verdict.note if verdict else "",
                    applicable=verdict.applicable if verdict else True,
                )
            )
    return rows, turns, dispense_no, result


def render(window, path: Path, app: QApplication) -> None:
    window.show()
    app.processEvents()
    pixmap = window.grab()
    path.parent.mkdir(parents=True, exist_ok=True)
    pixmap.save(str(path))
    window.close()
    app.processEvents()


def main() -> int:
    qt_messages = []

    def _handler(mode, context, message):
        qt_messages.append(str(message))

    qInstallMessageHandler(_handler)

    stderr_buffer = io.StringIO()
    with redirect_stderr(stderr_buffer):
        app = QApplication.instance() or QApplication([])
        theme.apply_theme(app)

        window = MainWindow()
        rows, turns, dispense_no, result = build_rows(SAMPLE_DIR)

        # 满数据：真实判定结果 + 真实话轮
        window.set_context(window_id="3 号窗口", dispense_no=dispense_no, drug_name="阿莫西林胶囊")
        window.set_element_rows(rows)
        window.set_turn_rows(turns)
        window.set_state("ready")
        window.receipt.set_writeback_ready(
            not window.element_model.undecided_elements(),
            reason="存在未判定项，写回按钮不可用",
        )
        render(window, SHOTS_DIR / "main-skeleton-ready.png", app)

        # 加载态：转写中，还没出要素，汇总数字归零，写回不可用
        window.summary.set_counts({"hit": 0, "miss": 0, "unknown": 0, "conflict": 0})
        window.receipt.set_writeback_ready(False, reason="正在转写，还没有可写回的要素")
        window.set_state(STATE_LOADING)
        render(window, SHOTS_DIR / "main-skeleton-loading.png", app)

        # 空态：没有待核对的笔，标题栏与汇总数字一并归零
        window.set_context()
        window.summary.set_counts({"hit": 0, "miss": 0, "unknown": 0, "conflict": 0})
        window.receipt.set_writeback_ready(False, reason="当前没有待核对的笔")
        window.set_state(STATE_EMPTY)
        render(window, SHOTS_DIR / "main-skeleton-empty.png", app)

        # 错态：这一笔没跑完，不生成任何要素
        window.set_context(window_id="3 号窗口", dispense_no=dispense_no, drug_name="阿莫西林胶囊")
        window.summary.set_counts({"hit": 0, "miss": 0, "unknown": 0, "conflict": 0})
        window.receipt.set_writeback_ready(False, reason="这一笔没跑完，没有可写回的要素")
        window.set_error(
            "ASR_UNREACHABLE · 院内转写服务连不上",
            "端点 http://127.0.0.1:8000/v1/audio/transcriptions 无响应（已重试 2 次，共耗时 12.4 秒）。"
            "本笔未生成任何要素、未写回；请让信息科确认院内 ASR 服务是否在运行。",
        )
        render(window, SHOTS_DIR / "main-skeleton-error.png", app)

    suspicious = [
        msg for msg in qt_messages
        if "Unknown property" in msg or "Could not parse" in msg or "not supported" in msg
    ]
    if suspicious:
        print("Qt 样式解析告警：")
        for msg in suspicious:
            print("  " + msg)
        return 1

    print("已采集主屏骨架截图：")
    for name in ("main-skeleton-ready.png", "main-skeleton-loading.png", "main-skeleton-empty.png", "main-skeleton-error.png"):
        path = SHOTS_DIR / name
        print("  %s（%d 字节）" % (path.relative_to(ROOT), path.stat().st_size))
    print("判定来源：tests/samples/ 真实样例，共 %d 条要素判定" % len(result.verdicts))
    print("Qt 告警条数：%d" % len(qt_messages))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
