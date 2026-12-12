"""托盘常驻与投递目录监听的守门测试。

验的是行为不是壳：同一段录音换名字不重复处理、重启后未处理的继续跑、
状态库幂等键兜底、托盘在无系统托盘环境也能构造且菜单可点。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from pharmcounsel.state import StateStore, idempotency_key  # noqa: E402
from pharmcounsel.tray import TrayIcon  # noqa: E402
from pharmcounsel.watcher import (  # noqa: E402
    AUDIO_SUFFIXES,
    InboxWatcher,
    guess_dispense_no,
    guess_window_id,
    sha256_file,
)


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def inbox(tmp_path):
    batch = tmp_path / "inbox" / "W03"
    batch.mkdir(parents=True)
    return tmp_path / "inbox", batch


def _audio(path: Path, payload: bytes = b"RIFF-fake-audio") -> Path:
    path.write_bytes(payload)
    return path


# --------------------------------------------------------------------------- 投递监听


def test_scan_finds_audio_in_nested_batches(inbox):
    root, batch = inbox
    _audio(batch / "FY20261210001.wav")
    _audio(batch / "note.txt", b"ignore")
    watcher = InboxWatcher(root)
    found = watcher.scan()
    assert len(found) == 1
    assert found[0].path.suffix.lower() in AUDIO_SUFFIXES
    assert found[0].dispense_no == "FY20261210001"
    assert found[0].window_id == "W03"


def test_guess_helpers_are_defensive(inbox):
    _root, batch = inbox
    assert guess_dispense_no(batch / "random_name.wav") == ""
    assert guess_window_id(batch / "x.wav") == "W03"
    assert guess_window_id(Path("/tmp/x.wav")) == ""


def test_duplicate_delivery_with_different_name_is_skipped(inbox):
    root, batch = inbox
    payload = b"same-audio-content"
    _audio(batch / "FY20261210001.wav", payload)
    watcher = InboxWatcher(root)
    assert len(watcher.process_once()) == 1
    # 同一段录音换个文件名，内容 hash 不变 → 不重复处理
    _audio(batch / "FY20261210001_renamed.wav", payload)
    handled = watcher.process_once()
    assert handled == []
    assert watcher.stats()["processed"] == 1


def test_restart_resumes_from_ledger(inbox):
    root, batch = inbox
    _audio(batch / "FY20261210002.wav", b"first")
    watcher1 = InboxWatcher(root)
    watcher1.process_once()
    # 新投递在新进程启动后到达
    _audio(batch / "FY20261210003.wav", b"second")
    watcher2 = InboxWatcher(root)  # 重新加载台账
    handled = watcher2.process_once()
    assert len(handled) == 1
    assert handled[0].dispense_no == "FY20261210003"
    assert watcher2.stats()["ledger_entries"] == 2


def test_pending_after_restart_is_empty_when_all_done(inbox):
    root, batch = inbox
    _audio(batch / "FY20261210004.wav", b"third")
    InboxWatcher(root).process_once()
    restarted = InboxWatcher(root)
    assert restarted.pending() == []


def test_state_idempotency_prevents_duplicate_processing(inbox):
    root, batch = inbox
    path = _audio(batch / "FY20261210005.wav", b"fourth")
    digest = sha256_file(path)
    store = StateStore(":memory:")
    try:
        store.create_case(
            dispense_no="FY20261210005", audio_sha256=digest, audio_path=str(path)
        )
        assert store.find_by_idempotency("FY20261210005", digest) is not None
        watcher = InboxWatcher(root, store=store)
        # 状态库里已有，连台账都没记就跳过
        assert watcher.pending() == []
        assert idempotency_key("FY20261210005", digest) == store.list_cases()[0].case_id
    finally:
        store.close()


def test_handler_gets_delivery_and_case_id(inbox):
    root, batch = inbox
    _audio(batch / "FY20261210006.wav", b"fifth")
    store = StateStore(":memory:")
    seen = []
    try:
        watcher = InboxWatcher(root, store=store)
        watcher.process_once(handler=lambda delivery: seen.append(delivery) or "case-x")
        assert len(seen) == 1
        assert seen[0].dispense_no == "FY20261210006"
        digest = sha256_file(batch / "FY20261210006.wav")
        assert watcher.ledger.processed[digest]["case_id"] == "case-x"
    finally:
        store.close()


def test_ledger_only_stores_path_and_hash_not_audio(inbox):
    root, batch = inbox
    _audio(batch / "FY20261210007.wav", b"sixth-secret-audio")
    watcher = InboxWatcher(root)
    watcher.process_once()
    text = (root / "delivery-ledger.json").read_text(encoding="utf-8")
    assert "sixth-secret-audio" not in text
    assert "FY20261210007.wav" in text


def test_polling_processes_once_per_round(inbox):
    root, batch = inbox
    _audio(batch / "FY20261210008.wav", b"seventh")
    watcher = InboxWatcher(root)
    assert watcher.run_polling(handler=None, interval_s=0.01, max_rounds=2) == 1


# --------------------------------------------------------------------------- 托盘


def test_tray_constructs_without_system_tray(app):
    tray = TrayIcon()
    assert isinstance(tray.available, bool)
    assert tray.menu is not None


def test_tray_menu_actions_exist(app):
    tray = TrayIcon()
    actions = tray.menu.actions()
    labels = [action.text() for action in actions if action.text()]
    assert "打开主屏" in labels
    assert "重新核对失败笔" in labels
    assert "退出" in labels


def test_tray_menu_emits_signals(app):
    tray = TrayIcon()
    seen = []
    tray.show_window_requested.connect(lambda: seen.append("show"))
    tray.retry_requested.connect(lambda: seen.append("retry"))
    tray.quit_requested.connect(lambda: seen.append("quit"))
    tray.action_show.trigger()
    tray.action_retry.trigger()
    tray.action_quit.trigger()
    assert seen == ["show", "retry", "quit"]


def test_tray_degrades_gracefully_without_system_tray(app):
    tray = TrayIcon()
    if not tray.available:
        assert tray.show() is False
        assert tray.notify("t", "m") is False
    tray.hide()  # 无托盘环境也不抛错
