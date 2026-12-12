"""采集发布态真实运行截图（真 PySide6 离屏渲染）。

这些图不是设计稿：真令牌、真 theme.qss、真 PySide6、真判定结果 ——
判定值跑的是 ``pharmcounsel.pipeline.run_check``，输入是 ``tests/samples/``
的真实样例。截图前必须先跑判定回归全绿，否则截的是没跑通的界面。

采集清单（共 8 张）：

- 满数据主屏 / 空态 / 错态 / 加载态（1440×900 各一张）；
- 四档视口 1440×900 / 1280×800 / 1024×768 / 768×1024（满数据主屏各一张）。

用法::

    QT_QPA_PLATFORM=offscreen python3 scripts/capture_release_screens.py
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
from pharmcounsel.errors import AsrUnreachable  # noqa: E402
from pharmcounsel.ingest import load_sample_bundle  # noqa: E402
from pharmcounsel.pipeline import run_check  # noqa: E402
from pharmcounsel.role import apply_roles, attribute_roles  # noqa: E402
from pharmcounsel.ui import theme  # noqa: E402
from pharmcounsel.ui.main_window import MainWindow  # noqa: E402
from pharmcounsel.ui.models import ElementRow, TurnRow  # noqa: E402
from pharmcounsel.ui.polish import PolishController  # noqa: E402
from pharmcounsel.ui.states import STATE_EMPTY  # noqa: E402
from pharmcounsel.ui.wiring import WiringController  # noqa: E402

SHOTS_DIR = ROOT / "docs" / "screenshots"
SAMPLE_DIR = ROOT / "tests" / "samples"
VIEWPORTS = {
    "1440x900": (1440, 900),
    "1280x800": (1280, 800),
    "1024x768": (1024, 768),
    "768x1024": (768, 1024),
}


def build_rows(sample_dir: Path):
    """用真实判定结果与真实话轮填主屏（不另起判定逻辑）。"""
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

    by_dispense: dict = {}
    for verdict in result.verdicts:
        by_dispense.setdefault(verdict.dispense_no, []).append(verdict)
    dispense_no = sorted(by_dispense, key=lambda key: (-len(by_dispense[key]), key))[0]
    verdicts = {v.element_id: v for v in by_dispense[dispense_no]}
    rows = []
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
                confirmed=bool(verdict and verdict.verdict != "unknown"),
            )
        )
    return rows, turns, dispense_no, result


def render(window, path: Path, app: QApplication) -> tuple:
    """真渲染一帧并保存；返回 (绝对路径, 字节数, 宽, 高)。"""
    window.show()
    app.processEvents()
    pixmap = window.grab()
    path.parent.mkdir(parents=True, exist_ok=True)
    pixmap.save(str(path))
    window.hide()
    app.processEvents()
    return path, path.stat().st_size, pixmap.width(), pixmap.height()


def main() -> int:
    qt_messages = []

    def _handler(mode, context, message):
        qt_messages.append(str(message))

    qInstallMessageHandler(_handler)
    captured = []

    stderr_buffer = io.StringIO()
    with redirect_stderr(stderr_buffer):
        app = QApplication.instance() or QApplication([])
        theme.apply_theme(app)

        window = MainWindow()
        wiring = WiringController(window)
        polish = PolishController(window)
        rows, turns, dispense_no, result = build_rows(SAMPLE_DIR)
        wiring.load_case(
            "capture-case",
            rows,
            turns,
            call_ids={row.element_id: f"call-{row.element_id}" for row in rows},
        )
        window.set_context(
            window_id="3 号窗口", dispense_no=dispense_no, drug_name="头孢呋辛酯片"
        )
        window.set_state("ready")
        wiring.refresh_writeback_gating()

        def resize(label: str) -> None:
            width, height = VIEWPORTS[label]
            window.resize(width, height)
            app.processEvents()

        # 1) 满数据主屏（1440×900）
        resize("1440x900")
        captured.append(render(window, SHOTS_DIR / "main-full-1440x900.png", app))

        # 2) 空态：没有待核对笔，给下一步动作
        polish.show_empty()
        window.summary.set_counts({"hit": 0, "miss": 0, "unknown": 0, "conflict": 0})
        captured.append(render(window, SHOTS_DIR / "main-empty-1440x900.png", app))

        # 3) 错态：按真实错误码文案 + 一键复制诊断
        polish.show_error(
            AsrUnreachable(
                endpoint="http://127.0.0.1:8000/v1/audio/transcriptions",
                http_status=503,
            ),
            retries=2,
            elapsed_s=12.4,
        )
        captured.append(render(window, SHOTS_DIR / "main-error-1440x900.png", app))

        # 4) 加载态：真线程池任务 + 进度条 + 取消按钮
        worker = polish.show_loading(
            lambda report: (report(45), 45)[1],
            total=100,
        )
        app.processEvents()
        window.panel.progress.setValue(45)
        captured.append(render(window, SHOTS_DIR / "main-loading-1440x900.png", app))
        polish.cancel_loading()
        polish.loading.wait(3000)

        # 5-8) 四档视口：同一笔满数据主屏，回执条展开验证不塌
        wiring.load_case(
            "capture-case",
            rows,
            turns,
            call_ids={row.element_id: f"call-{row.element_id}" for row in rows},
        )
        window.set_context(
            window_id="3 号窗口", dispense_no=dispense_no, drug_name="头孢呋辛酯片"
        )
        window.set_state("ready")
        wiring.set_receipt(
            "SB20261210001", 7, "2026-12-10 15:04", ["逐条回执 7 项均已写入台账"]
        )
        polish.animate_receipt()
        for label, (width, height) in VIEWPORTS.items():
            window.resize(width, height)
            app.processEvents()
            captured.append(
                render(window, SHOTS_DIR / f"viewport-{label}.png", app)
            )

    suspicious = [
        msg
        for msg in qt_messages
        if "Unknown property" in msg or "Could not parse" in msg or "not supported" in msg
    ]
    if suspicious:
        print("Qt 样式解析告警：")
        for msg in suspicious:
            print("  " + msg)
        return 1

    print("已采集发布态真实截图：")
    for path, size, width, height in captured:
        print(
            f"  {path.relative_to(ROOT)}（{size} 字节，{width}×{height}）"
        )
    print(f"判定来源：tests/samples/ 真实样例，共 {len(result.verdicts)} 条要素判定")
    print(f"Qt 告警条数：{len(qt_messages)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
