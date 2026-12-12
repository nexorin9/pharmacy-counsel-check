"""UI 状态打磨的守门测试：加载 / 空 / 错三态、焦点、禁用按压、三处动效。

不靠「看起来对」：进度推进、取消生效、错误码文案、剪贴板内容、
动效条数与降级时长都逐条断言。动效与异步任务都不阻塞主线程。
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pharmcounsel.errors import (  # noqa: E402
    AsrNoSpeaker,
    AsrUnreachable,
    ConfigMissing,
    PharmCounselError,
)
from pharmcounsel.ui import theme  # noqa: E402
from pharmcounsel.ui.errors_ui import (  # noqa: E402
    ERROR_COPY,
    copy_for,
    error_copy,
    format_diagnostic,
)
from pharmcounsel.ui.main_window import MainWindow  # noqa: E402
from pharmcounsel.ui.motion import (  # noqa: E402
    MOTION_SLOTS,
    SLOT_DURATION_LEVEL,
    MotionController,
    system_prefers_reduced_motion,
)
from pharmcounsel.ui.polish import PolishController  # noqa: E402
from pharmcounsel.ui.workers import CancelableTask, steady_task  # noqa: E402


@pytest.fixture(scope="session")
def app():
    instance = QApplication.instance() or QApplication([])
    theme.apply_theme(instance)
    return instance


@pytest.fixture()
def window(app):
    win = MainWindow()
    yield win
    win.close()


@pytest.fixture()
def polish(window):
    return PolishController(window)


# --------------------------------------------------------------------------- 错态文案


def test_all_product_error_codes_have_ui_copy():
    """errors.py 里每个产品级错误码都有对应文案。"""
    from pharmcounsel import errors

    codes = {
        value.code
        for value in vars(errors).values()
        if isinstance(value, type)
        and issubclass(value, PharmCounselError)
        and value is not PharmCounselError
    }
    missing = sorted(code for code in codes if code not in ERROR_COPY)
    assert not missing, "缺文案的错误码：" + ", ".join(missing)


def test_error_copy_has_title_description_and_action():
    for code, spec in ERROR_COPY.items():
        assert spec.title and spec.description and spec.action, code
    assert "ASR_NO_SPEAKER" in ERROR_COPY


def test_unknown_error_code_falls_back_without_guessing():
    spec = error_copy("SOME_NEW_CODE")
    assert spec.code == "PHARM_COUNSEL_ERROR"
    assert "诊断" in spec.description


def test_copy_for_accepts_error_object():
    assert copy_for(AsrNoSpeaker()).code == "ASR_NO_SPEAKER"
    assert copy_for("ASR_UNREACHABLE").code == "ASR_UNREACHABLE"


def test_diagnostic_has_code_context_retries_and_elapsed():
    err = AsrUnreachable(endpoint="http://127.0.0.1:8000/v1/audio/transcriptions", http_status=503)
    text = format_diagnostic(err, {"window": "W03"}, retries=2, elapsed_s=12.4)
    assert "ASR_UNREACHABLE" in text
    assert "http_status = 503" in text
    assert "window = W03" in text
    assert "重试次数：2" in text
    assert "12.4s" in text


def test_diagnostic_has_no_patient_identifiable_fields():
    err = ConfigMissing(missing="ASR_API_KEY")
    text = format_diagnostic(err)
    for sensitive in ("姓名", "证件号", "住院号"):
        assert sensitive not in text


def test_show_error_binds_copy_and_diagnostic(window, polish, app):
    polish.show_error(
        AsrNoSpeaker(endpoint="asr", http_status=200), retries=1, elapsed_s=3.2
    )
    app.processEvents()
    assert "没有说话人" in window.panel.title.text()
    assert not window.panel.diagnose.isHidden()
    assert "ASR_NO_SPEAKER" in polish.last_diagnostic


def test_copy_diagnostic_writes_clipboard(polish, app):
    polish.show_error(ConfigMissing(missing="ASR_API_KEY"))
    app.processEvents()
    text = polish.copy_diagnostic()
    assert text == polish.last_diagnostic
    assert QGuiApplication.clipboard().text() == text


# --------------------------------------------------------------------------- 加载态


def test_loading_shows_progress_and_is_not_blocking(window, polish, app):
    t0 = time.monotonic()
    worker = polish.show_loading(steady_task(step_ms=0.01, steps=8), total=8)
    app.processEvents()
    # 主线程没被任务占住：能在任务跑完前返回
    assert time.monotonic() - t0 < 0.5
    polish.loading.wait(3000)
    app.processEvents()
    assert polish.loading.last_progress == 8
    assert polish.loading.finished_ok is True
    assert not window.panel.progress.isHidden()


def test_loading_can_be_cancelled(window, polish, app):
    worker = polish.show_loading(steady_task(step_ms=0.05, steps=40), total=40)
    app.processEvents()
    assert polish.cancel_loading() is True
    polish.loading.wait(3000)
    app.processEvents()
    assert worker.cancelled is True
    assert polish.loading.cancel_count == 1


def test_cancel_without_task_is_noop(polish):
    assert polish.cancel_loading() is False


def test_task_failure_becomes_finished_signal_not_exception(polish, app):
    def failing(report):
        raise RuntimeError("转写失败")

    polish.show_loading(failing)
    polish.loading.wait(3000)
    app.processEvents()
    assert polish.loading.finished_ok is False


# --------------------------------------------------------------------------- 空态


def test_empty_state_has_next_action(window, polish, app):
    called = []
    polish.show_empty(action=lambda: called.append("open-inbox"))
    app.processEvents()
    assert not window.panel.action.isHidden()
    assert "投递目录" in window.panel.action.text()
    window.panel.action_clicked.emit()
    assert called == ["open-inbox"]


# --------------------------------------------------------------------------- 焦点 / 禁用 / 按压


def test_focus_pressed_disabled_states_in_stylesheet(polish):
    contract = polish.focus_contract()
    assert contract["focus"] is True
    assert contract["pressed"] is True
    assert contract["disabled"] is True


def test_interactive_widgets_accept_focus(window):
    for widget in (
        window.timeline_view,
        window.checklist_view,
        window.receipt.writeback,
        window.panel.action,
        window.panel.diagnose,
    ):
        assert widget.focusPolicy() != Qt.NoFocus, type(widget).__name__


def test_disabled_writeback_does_not_emit(window, polish):
    from pharmcounsel.ui.wiring import WiringController

    wiring = WiringController(window)
    seen = []
    wiring.writeback_requested.connect(seen.append)
    window.receipt.writeback.setEnabled(False)
    window.receipt.writeback_clicked.emit()
    assert seen == []


# --------------------------------------------------------------------------- 动效三处


def test_motion_has_exactly_three_slots():
    assert MOTION_SLOTS == ("receipt_expand", "panel_switch", "summary_refresh")
    assert set(SLOT_DURATION_LEVEL) == set(MOTION_SLOTS)


def test_motion_durations_come_from_tokens():
    controller = MotionController()
    controller.reduced = False
    assert controller.duration("receipt_expand") == theme.duration_ms("2")
    assert controller.duration("panel_switch") == theme.duration_ms("3")
    assert controller.duration("summary_refresh") == theme.duration_ms("1")


def test_reduced_motion_zeroes_all_durations():
    controller = MotionController()
    controller.reduced = True
    for slot in MOTION_SLOTS:
        assert controller.duration(slot) == 0


def test_unknown_motion_slot_is_rejected():
    with pytest.raises(KeyError):
        MotionController().duration("decorative_loop")


def test_fade_in_creates_animation_and_can_stop(window):
    controller = MotionController(window)
    controller.reduced = True
    animation = controller.fade_in(window.receipt.detail, "receipt_expand")
    assert animation.duration() == 0
    assert len(controller.active_animations()) == 1
    controller.stop_all()
    assert controller.active_animations() == []


def test_system_reduced_motion_switch(monkeypatch):
    monkeypatch.setenv("PHARMCOUNSEL_REDUCED_MOTION", "1")
    assert system_prefers_reduced_motion() is True
    monkeypatch.setenv("PHARMCOUNSEL_REDUCED_MOTION", "0")
    assert system_prefers_reduced_motion() is False


# --------------------------------------------------------------------------- 令牌纪律


def test_no_bare_hex_or_emoji_in_new_ui_modules():
    import re

    hex_re = re.compile(r"#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b")
    emoji_re = re.compile(
        "[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF\U00002B00-\U00002BFF]"
    )
    for name in ("errors_ui.py", "motion.py", "polish.py", "workers.py", "wiring.py"):
        path = ROOT / "pharmcounsel" / "ui" / name
        text = path.read_text(encoding="utf-8")
        assert not hex_re.search(text), name
        assert not emoji_re.search(text), name
