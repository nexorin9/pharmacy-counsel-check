"""设计令牌与样式表的守门测试。

守住四件事：

1. 令牌真源齐全（语义四色、字号阶梯、间距栅格、圆角、阴影、动效四档）；
2. 生成物（tokens.css / theme.qss / 图标）与令牌一致 —— 改令牌忘了重跑生成脚本要失败；
3. theme.qss 覆盖十二类以上控件，且可交互控件都有焦点态；
4. 对比度达 WCAG 2.2 要求；业务代码里不出现裸色值与 emoji 图标。
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from build_theme import ICON_PATHS, load_tokens, render_css, render_icons, render_qss  # noqa: E402

#: 任务要求的控件覆盖清单（十二类）
REQUIRED_WIDGETS = (
    "QLineEdit",
    "QPushButton",
    "QTableView",
    "QListWidget",
    "QTabWidget",
    "QComboBox",
    "QCheckBox",
    "QLabel",
    "QGroupBox",
    "QStatusBar",
    "QToolTip",
    "QMenu",
)

#: 可交互控件：每个都要有焦点态
INTERACTIVE_WIDGETS = (
    "QPushButton",
    "QLineEdit",
    "QComboBox",
    "QCheckBox",
    "QTableView",
    "QListWidget",
)

HEX_RE = re.compile(r"#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b")
EMOJI_RE = re.compile(
    "[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF\U00002B00-\U00002BFF]"
)


# --------------------------------------------------------------------------- 颜色工具


def _rgb(value: str) -> tuple:
    value = value.lstrip("#")
    return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))


def _luminance(value: str) -> float:
    channels = []
    for raw in _rgb(value):
        channel = raw / 255
        channels.append(channel / 12.92 if channel <= 0.03928 else ((channel + 0.055) / 1.055) ** 2.4)
    red, green, blue = channels
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(fg: str, bg: str) -> float:
    light, dark = sorted((_luminance(fg), _luminance(bg)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


@pytest.fixture(scope="module")
def tokens() -> dict:
    return load_tokens()


# --------------------------------------------------------------------------- 令牌完整性


def test_tokens_have_required_groups(tokens):
    for group in ("color", "verdict", "font", "fontSize", "fontWeight", "space", "radius", "size", "duration", "easing", "opacity", "motion"):
        assert any(key.startswith(group + ".") for key in tokens), f"缺少令牌分组：{group}"


def test_semantic_four_colors_present(tokens):
    for key in ("success", "warning", "danger", "info"):
        assert tokens["color." + key].startswith("#"), f"语义色 {key} 不是色值"
        assert len(tokens["color." + key]) == 7, f"语义色 {key} 不是 6 位色值"


def test_verdict_states_map_to_four_colors(tokens):
    for key in ("hit", "miss", "conflict", "unknown"):
        assert tokens["verdict." + key].startswith("#")


def test_font_scale_has_eight_steps(tokens):
    sizes = [tokens["fontSize." + k] for k in ("2xs", "xs", "sm", "base", "lg", "xl", "2xl", "3xl")]
    assert len(sizes) == 8
    assert all(value.endswith("pt") for value in sizes)


def test_spacing_scale_follows_eight_grid(tokens):
    expected = {"space.1": "4px", "space.2": "8px", "space.3": "12px", "space.4": "16px", "space.6": "24px", "space.8": "32px"}
    for key, value in expected.items():
        assert tokens[key] == value


def test_radius_and_shadow_tokens_exist(tokens):
    for key in ("radius.xs", "radius.md", "radius.lg", "radius.xl"):
        assert tokens[key].endswith("px")
    assert "shadow-card" in tokens["color.shadow-card"] or tokens["color.shadow-card"].startswith("0 ")


def test_motion_has_four_durations_and_reduced_fallback(tokens):
    assert [tokens["duration." + k] for k in ("1", "2", "3", "4")] == ["120ms", "180ms", "240ms", "320ms"]
    assert tokens["motion.reduced"] == "0ms"


# --------------------------------------------------------------------------- 对比度


def test_body_text_contrast_on_card(tokens):
    assert contrast(tokens["color.text-primary"], tokens["color.bg-card"]) >= 4.5
    assert contrast(tokens["color.text-secondary"], tokens["color.bg-card"]) >= 4.5


def test_primary_button_text_contrast(tokens):
    assert contrast(tokens["color.on-primary"], tokens["color.primary"]) >= 4.5


@pytest.mark.parametrize("semantic", ["success", "warning", "danger", "info"])
def test_semantic_color_contrast_on_card(tokens, semantic):
    assert contrast(tokens["color." + semantic], tokens["color.bg-card"]) >= 4.5


def test_focus_ring_contrast(tokens):
    assert contrast(tokens["color.ring"], tokens["color.bg-page"]) >= 3.0
    assert contrast(tokens["color.ring-on-primary"], tokens["color.primary"]) >= 3.0


# --------------------------------------------------------------------------- 生成物一致性


def test_generated_artifacts_match_tokens(tokens):
    assert (ROOT / "design-system" / "default" / "tokens.css").read_text(encoding="utf-8") == render_css(tokens)
    assert (ROOT / "theme.qss").read_text(encoding="utf-8") == render_qss(tokens)


def test_generated_icons_match_tokens(tokens):
    for relative, body in render_icons(tokens).items():
        path = ROOT / relative
        assert path.exists(), f"缺少图标：{relative}"
        assert path.read_text(encoding="utf-8") == body


def test_icon_stroke_uses_token_color(tokens):
    for name, spec in ICON_PATHS.items():
        body = (ROOT / "assets" / "icons" / (name + ".svg")).read_text(encoding="utf-8")
        assert tokens[spec["color"]] in body, f"图标 {name} 的描边色没有取自令牌"


def test_css_mirror_uses_rem_for_font_size(tokens):
    css = (ROOT / "design-system" / "default" / "tokens.css").read_text(encoding="utf-8")
    assert not re.search(r"font-size\s*:\s*\d+px", css), "CSS 镜像里字号必须用 rem"
    assert "@media (prefers-reduced-motion: reduce)" in css


# --------------------------------------------------------------------------- 样式表覆盖


def test_qss_covers_required_widgets():
    qss = (ROOT / "theme.qss").read_text(encoding="utf-8")
    for widget in REQUIRED_WIDGETS:
        assert re.search(r"^%s\b" % re.escape(widget), qss, re.M), f"theme.qss 未覆盖 {widget}"


def test_qss_has_focus_state_for_interactive_widgets():
    qss = (ROOT / "theme.qss").read_text(encoding="utf-8")
    for widget in INTERACTIVE_WIDGETS:
        assert re.search(r"%s[^\n]*:focus" % re.escape(widget), qss), f"{widget} 缺少焦点态"


def test_qss_has_no_outline_none():
    qss = (ROOT / "theme.qss").read_text(encoding="utf-8")
    assert "outline: none" not in qss and "outline:none" not in qss


def test_qss_mentions_reduced_motion_and_numeric_font():
    qss = (ROOT / "theme.qss").read_text(encoding="utf-8")
    assert "prefers-reduced-motion" in qss
    assert "tabular-nums" in qss


# --------------------------------------------------------------------------- 源码纪律


def _python_sources() -> list:
    sources = []
    for path in ROOT.rglob("*.py"):
        parts = set(path.parts)
        if parts & {".venv", "venv", "__pycache__", ".pytest_cache", "build", "dist"}:
            continue
        sources.append(path)
    return sources


def test_python_sources_have_no_bare_color_values():
    offenders = []
    for path in _python_sources():
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if HEX_RE.search(line):
                offenders.append("%s:%d" % (path.relative_to(ROOT), number))
    assert not offenders, "业务代码里出现裸色值，请收进 design-system/default/tokens.json：" + ", ".join(offenders)


def test_ui_sources_have_no_emoji():
    offenders = []
    for path in list(_python_sources()) + [ROOT / "theme.qss"]:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if EMOJI_RE.search(line):
                offenders.append("%s:%d" % (path.relative_to(ROOT), number))
    assert not offenders, "emoji 不能当图标：" + ", ".join(offenders)


# --------------------------------------------------------------------------- 真机加载


@pytest.mark.skipif(os.environ.get("QT_QPA_PLATFORM") != "offscreen" and not os.environ.get("CI"), reason="需要离屏渲染环境")
def test_qt_loads_theme_without_parse_warnings():
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtCore import qInstallMessageHandler
    from PySide6.QtWidgets import QApplication

    from capture_theme_specimen import resolve_icon_urls

    messages = []
    qInstallMessageHandler(lambda mode, context, message: messages.append(str(message)))

    app = QApplication.instance() or QApplication([])
    qss = (ROOT / "theme.qss").read_text(encoding="utf-8")
    app.setStyleSheet(resolve_icon_urls(qss))
    assert app.styleSheet(), "样式表没有加载成功"

    suspicious = [m for m in messages if "Unknown property" in m or "Could not parse" in m]
    assert not suspicious, "样式表有 Qt 不认识的属性：" + "; ".join(suspicious)
