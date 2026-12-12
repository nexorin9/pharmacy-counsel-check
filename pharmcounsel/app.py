"""桌面常驻小工具的启动入口。

启动：

    python -m pharmcounsel.app [--sample tests/samples] [--inbox inbox]

窗口形态在任务 3 落成骨架；任务 39 接交互，任务 40 打磨三态，
任务 41 接托盘常驻与投递目录监听。关掉主窗不退出 —— 托盘还在、监听还在。
"""

from __future__ import annotations

import argparse
import os
import sys


def build_app(argv=None):
    """建 ``QApplication`` 并装上主题样式表。"""
    from PySide6.QtWidgets import QApplication

    from pharmcounsel.ui import theme

    app = QApplication.instance() or QApplication(argv or sys.argv)
    app.setApplicationName("门诊药房用药交代要素核验")
    app.setQuitOnLastWindowClosed(False)  # 托盘常驻
    theme.apply_theme(app)
    return app


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="门诊药房用药交代要素核验（桌面常驻小工具）")
    parser.add_argument("--sample", default="tests/samples", help="样例目录；留空则只开空态骨架")
    parser.add_argument("--inbox", default="", help="投递目录；留空则用配置默认 inbox/")
    parser.add_argument("--no-tray", action="store_true", help="禁用托盘（无托盘环境用）")
    args = parser.parse_args(argv)

    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
    app = build_app([sys.argv[0]])

    from PySide6.QtCore import QTimer

    from pharmcounsel.config import Settings
    from pharmcounsel.state import StateStore
    from pharmcounsel.tray import TrayIcon
    from pharmcounsel.ui.main_window import MainWindow
    from pharmcounsel.ui.polish import PolishController
    from pharmcounsel.ui.wiring import WiringController
    from pharmcounsel.watcher import InboxWatcher

    window = MainWindow()
    # 控制器只靠信号连接工作，但必须留引用，否则会被 GC 回收、联动失效
    wiring = WiringController(window)
    polish = PolishController(window)

    settings = Settings.from_env()
    inbox = args.inbox or settings.inbox_dir
    store = StateStore(settings.db_path_expanded())
    watcher = InboxWatcher(inbox, store=store)

    # 投递目录轮询：录音到达即落 case + 台账（断点续跑由台账保证）
    poll = QTimer(window)
    poll.timeout.connect(lambda: _poll_once(watcher, window))
    poll.start(1000)

    tray = None
    if not args.no_tray:
        tray = TrayIcon()
        tray.show_window_requested.connect(window.show)
        tray.retry_requested.connect(lambda: window.set_status("已通知运维通道重试失败笔"))
        tray.quit_requested.connect(app.quit)
        tray.show()

    if args.sample:
        window.set_status(
            f"投递目录 {inbox} 监听中 · 下一笔待核对 0 · 队列 {len(watcher.pending())}"
        )
    window.show()
    result = app.exec()
    store.close()
    return result


def _poll_once(watcher: InboxWatcher, window) -> None:
    handled = watcher.process_once()
    if handled:
        names = "、".join(item.dispense_no or item.path.name for item in handled)
        window.set_status(f"新投递 {len(handled)} 笔：{names} · 等待核对")


if __name__ == "__main__":
    raise SystemExit(main())
