"""主屏视觉骨架的守门测试。

骨架的验收口径是「状态齐不齐」而不是「业务判得准不准」——
业务判定在 ``tests/test_vertical_slice.py`` 里另行把关。
本文件守住四件事：

1. 七态齐备：交互五态 + 屏幕三态都在词表里，且界面都能走到；
2. 要素清单固定 7 行、行序与要素清单 DSL 一致；
3. 判定四值都有文案与图标（图标是真 SVG，不许 emoji 顶替）；
4. 空态 / 错态给得出下一步动作，禁用态说得出原因。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pharmcounsel.elements import ELEMENTS  # noqa: E402
from pharmcounsel.ui import theme  # noqa: E402
from pharmcounsel.ui.models import (  # noqa: E402
    ElementIdRole,
    ElementRow,
    ElementTableModel,
    TurnRow,
    TurnTimelineModel,
    VerdictRole,
    format_seconds,
)
from pharmcounsel.ui.states import (  # noqa: E402
    ALL_STATES,
    INTERACTION_STATES,
    SCREEN_PANELS,
    SCREEN_STATES,
    VERDICT_STYLES,
    panel_for,
)
from pharmcounsel.ui.widgets import StatePanel  # noqa: E402


@pytest.fixture(scope="session")
def app():
    instance = QApplication.instance() or QApplication([])
    theme.apply_theme(instance)
    return instance


@pytest.fixture(scope="session")
def window(app):
    from pharmcounsel.ui.main_window import MainWindow

    win = MainWindow()
    yield win
    win.close()


# --------------------------------------------------------------------------- 七态


def test_state_vocabulary_covers_interaction_and_screen_states():
    assert len(INTERACTION_STATES) == 5
    assert len(SCREEN_STATES) == 3
    assert set(ALL_STATES) == set(INTERACTION_STATES) | set(SCREEN_STATES)


def test_every_screen_state_has_panel_with_next_action():
    for state in SCREEN_STATES:
        spec = SCREEN_PANELS[state]
        assert spec.title, f"{state} 缺标题"
        assert spec.description, f"{state} 缺说明"
        assert spec.action, f"{state} 缺下一步动作"
        assert spec.icon, f"{state} 缺图标"


def test_panel_for_unknown_state_falls_back_to_empty():
    assert panel_for("不存在的状态").title == SCREEN_PANELS["empty"].title


def test_interaction_states_are_covered_by_stylesheet():
    """交互五态由样式表承担：hover / pressed / focus / disabled 规则都在。"""
    qss = (ROOT / "theme.qss").read_text(encoding="utf-8")
    for pseudo in (":hover", ":pressed", ":focus", ":disabled"):
        assert pseudo in qss, f"theme.qss 缺 {pseudo} 状态"


def test_window_can_reach_every_screen_state(window, app):
    for state in ("ready",) + SCREEN_STATES:
        window.set_state(state)
        app.processEvents()
        expected = 0 if state == "ready" else 1
        assert window.body.currentIndex() == expected, f"{state} 状态没切过去"


def test_loading_state_shows_progress_and_others_do_not(window, app):
    window.set_state("loading")
    app.processEvents()
    assert not window.panel.progress.isHidden()
    window.set_state("empty")
    app.processEvents()
    assert window.panel.progress.isHidden()


# --------------------------------------------------------------------------- 要素清单


def test_element_table_has_seven_rows_in_dsl_order():
    model = ElementTableModel()
    assert model.rowCount() == 7
    assert model.columnCount() == 5
    assert [model.data(model.index(i, 1)) for i in range(7)] == [spec.name for spec in ELEMENTS]
    assert [model.data(model.index(i, 1), ElementIdRole) for i in range(7)] == [
        spec.element_id for spec in ELEMENTS
    ]


def test_element_table_columns_are_confirm_element_verdict_seconds_basis():
    assert ElementTableModel.HEADERS == ("已确认", "交代要素", "判定", "原话秒数", "依据")


def test_verdict_column_carries_value_and_label():
    model = ElementTableModel()
    index = model.index(0, ElementTableModel.COL_VERDICT)
    assert model.data(index, VerdictRole) == "unknown"
    assert model.data(index) == "未判定"


def test_seconds_column_is_right_aligned_and_mono():
    model = ElementTableModel()
    index = model.index(0, ElementTableModel.COL_SECONDS)
    assert model.data(index, Qt.TextAlignmentRole) == int(Qt.AlignRight | Qt.AlignVCenter)
    font = model.data(index, Qt.FontRole)
    assert font is not None, "秒数列必须用等宽字体，避免跳字"


def test_confirm_column_is_checkable_and_records_state():
    model = ElementTableModel()
    index = model.index(0, ElementTableModel.COL_CONFIRM)
    assert model.flags(index) & Qt.ItemIsUserCheckable
    assert model.data(index, Qt.CheckStateRole) == Qt.Unchecked
    model.setData(index, Qt.Checked, Qt.CheckStateRole)
    assert model.data(index, Qt.CheckStateRole) == Qt.Checked


def test_seconds_formatting():
    assert format_seconds(0) == "00:00"
    assert format_seconds(12000) == "00:12"
    assert format_seconds(95000) == "01:35"
    assert format_seconds(None) == ""


def test_verdict_counts_ignore_not_applicable_elements():
    rows = [
        ElementRow(element_id="dose", element_name="剂量/用量", verdict="hit"),
        ElementRow(element_id="frequency", element_name="用法与频次", verdict="miss"),
        ElementRow(element_id="course", element_name="疗程", verdict="unknown", applicable=False),
    ]
    model = ElementTableModel(rows)
    counts = model.verdict_counts()
    assert counts["hit"] == 1
    assert counts["miss"] == 1
    assert counts["unknown"] == 0, "不适用的要素不计入未判定"
    assert counts["total"] == 2
    assert model.undecided_elements() == []


def test_undecided_elements_lists_names_for_gating():
    model = ElementTableModel()
    assert len(model.undecided_elements()) == 7
    model.set_rows([ElementRow(element_id="dose", element_name="剂量/用量", verdict="hit")])
    assert model.undecided_elements() == []


# --------------------------------------------------------------------------- 判定四值


def test_four_verdicts_each_have_copy_and_icon():
    assert set(VERDICT_STYLES) == {"hit", "miss", "unknown", "conflict"}
    for key, style in VERDICT_STYLES.items():
        assert style.label, f"{key} 缺判定文案"
        assert style.hint, f"{key} 缺说明"
        icon_path = ROOT / "assets" / "icons" / (style.icon + ".svg")
        assert icon_path.exists(), f"{key} 的图标不存在：{icon_path}"
        body = icon_path.read_text(encoding="utf-8")
        assert body.startswith("<svg"), "图标必须是 SVG"
        assert "emoji" not in body


def test_verdict_colors_come_from_tokens_not_bare_values():
    for style in VERDICT_STYLES.values():
        assert style.foreground_token in theme.tokens(), style.foreground_token
        assert style.background_token in theme.tokens(), style.background_token


# --------------------------------------------------------------------------- 话轮时间轴


def test_timeline_splits_turns_by_role():
    model = TurnTimelineModel([
        TurnRow(turn_id="t1", spk="SPK0", text="一天三次", start_ms=1000, end_ms=2500, role="pharmacist"),
        TurnRow(turn_id="t2", spk="SPK1", text="要吃几天", start_ms=3000, end_ms=4200, role="patient"),
    ])
    assert model.rowCount() == 2
    assert model.data(model.index(0, TurnTimelineModel.COL_PHARMACIST)) == "一天三次"
    assert model.data(model.index(0, TurnTimelineModel.COL_PATIENT)) == ""
    assert model.data(model.index(1, TurnTimelineModel.COL_PATIENT)) == "要吃几天"
    assert model.data(model.index(1, TurnTimelineModel.COL_PHARMACIST)) == ""


def test_timeline_keeps_undetermined_role_in_its_own_column():
    model = TurnTimelineModel([
        TurnRow(turn_id="t1", spk="SPK0", text="听不清", start_ms=1000, end_ms=2000, role="unknown"),
    ])
    assert model.data(model.index(0, TurnTimelineModel.COL_UNRESOLVED)) == "听不清"
    assert model.data(model.index(0, TurnTimelineModel.COL_PHARMACIST)) == ""
    assert model.data(model.index(0, TurnTimelineModel.COL_PATIENT)) == ""


def test_timeline_orders_rows_by_start_time():
    model = TurnTimelineModel([
        TurnRow(turn_id="t2", spk="SPK0", text="第二句", start_ms=5000, end_ms=6000, role="pharmacist"),
        TurnRow(turn_id="t1", spk="SPK0", text="第一句", start_ms=1000, end_ms=2000, role="pharmacist"),
    ])
    assert [row.turn_id for row in model.rows()] == ["t1", "t2"]


# --------------------------------------------------------------------------- 界面层


def test_main_window_has_the_four_regions(window):
    assert window.summary is not None
    assert window.timeline_view is not None
    assert window.checklist_view is not None
    assert window.receipt is not None


def test_checklist_uses_table_view_with_model_not_item_widgets(window):
    from PySide6.QtWidgets import QTableWidget

    assert isinstance(window.checklist_view.model(), ElementTableModel)
    assert not isinstance(window.checklist_view, QTableWidget)


def test_writeback_button_is_disabled_with_reason_by_default(window):
    assert window.receipt.writeback.isEnabled() is False
    window.receipt.set_writeback_ready(False, reason="存在未判定项，写回按钮不可用")
    assert window.receipt.writeback.isEnabled() is False
    assert "未判定" in window.receipt.summary_detail.text()
    window.receipt.set_writeback_ready(True)
    assert window.receipt.writeback.isEnabled() is True


def test_receipt_shows_receipt_number_count_and_time(window):
    window.receipt.set_receipt("SB20261121001", 7, "2026-11-21 15:04")
    text = window.receipt.summary_detail.text()
    assert "SB20261121001" in text
    assert "7" in text
    assert "2026-11-21 15:04" in text


def test_receipt_expands_and_collapses(window):
    assert window.receipt.expanded is False
    window.receipt.set_expanded(True)
    assert window.receipt.expanded is True
    window.receipt.set_expanded(False)
    assert window.receipt.expanded is False


def test_state_panel_description_is_not_clipped(app):
    """多行说明按固定宽度回算高度，不能被压成两行截断。"""
    panel = StatePanel()
    panel.show_spec(panel_for("error"))
    app.processEvents()
    assert panel.description.minimumHeight() > panel.description.fontMetrics().height()


def test_error_state_can_carry_error_code_copy(window, app):
    window.set_error("ASR_UNREACHABLE · 院内转写服务连不上", "端点无响应")
    app.processEvents()
    assert window.body.currentIndex() == 1
    assert "ASR_UNREACHABLE" in window.panel.title.text()


def test_window_context_line_shows_current_dispense(window):
    window.set_context(window_id="3 号窗口", dispense_no="FY20261120001", drug_name="阿莫西林胶囊")
    text = window.window_label.text()
    assert "3 号窗口" in text
    assert "FY20261120001" in text


# --------------------------------------------------------------------------- 令牌纪律


def test_ui_code_contains_no_bare_hex_or_emoji():
    import re

    hex_re = re.compile(r"#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b")
    emoji_re = re.compile(
        "[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF\U00002B00-\U00002BFF]"
    )
    offenders = []
    for path in sorted((ROOT / "pharmcounsel" / "ui").rglob("*.py")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if hex_re.search(line) or emoji_re.search(line):
                offenders.append("%s:%d" % (path.relative_to(ROOT), number))
    assert not offenders, "界面代码里出现裸色值或 emoji：" + ", ".join(offenders)


def test_reduced_motion_fallback_is_zero():
    assert theme.reduced_motion_ms() == 0
    assert theme.duration_ms("1") == 120
    assert theme.duration_ms("4") == 320


def test_numeric_font_is_monospaced():
    font = theme.numeric_font()
    assert font.families(), "数值列字体没设字体族"
    assert "Menlo" in font.families()
