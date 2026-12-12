"""ASR 协议契约测试：本地 OpenAI 兼容替身只在测试层。

这里起一个 ``http.server`` 替身，用**真实客户端**（requests 真发 HTTP）
逐项断言 multipart 字段、bearer 头、verbose_json 解析与错误码映射。
替身不是最终集成面；默认启动路径仍是客户端里的真实出站调用。
"""

from __future__ import annotations

import json
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from pharmcounsel.asr.client import AsrClient, transcribe
from pharmcounsel.asr.probe import assert_speaker_available, probe_speaker
from pharmcounsel.asr.retry import (
    ERROR_SEMANTICS,
    ManualQueue,
    apply_failure,
    assert_zero_side_effects,
    mark_transcribing,
    transcribe_with_retry,
)
from pharmcounsel.config import Settings
from pharmcounsel.errors import (
    AsrAuthFailed,
    AsrNoSpeaker,
    AsrTimeout,
    AsrUnreachable,
)
from pharmcounsel.state import StateStore

DOCS = Path(__file__).resolve().parents[1] / "docs" / "asr-contract.md"


def verbose_payload(with_speaker=True):
    segment = {
        "id": 0,
        "start": 16.0,
        "end": 23.5,
        "text": "您好，这是阿莫西林胶囊，一天三次。",
    }
    if with_speaker:
        segment["speaker"] = "SPK0"
    return {
        "task": "transcribe",
        "language": "zh",
        "duration": 290.0,
        "text": "您好，这是阿莫西林胶囊，一天三次。",
        "segments": [segment],
    }


class StubState:
    def __init__(self):
        self.mode = "ok"
        self.delay = 0.0
        self.with_speaker = True
        self.declares_speaker = False
        self.posts = []
        self.gets = []


class StubHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # 静默，避免污染测试输出
        pass

    def _record(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length) if length else b""
        self.server.state.posts.append(
            {"path": self.path, "headers": dict(self.headers), "body": body}
        )
        return body

    def _send(self, status, payload):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_POST(self):
        self._record()
        state = self.server.state
        if state.mode == "timeout":
            time.sleep(state.delay)
            return
        if state.mode == "500":
            self._send(500, {"message": "internal error"})
            return
        if state.mode == "401":
            self._send(401, {"message": "unauthorized"})
            return
        if state.mode == "400":
            self._send(400, {"message": "bad request"})
            return
        if state.mode == "422":
            self._send(422, {"message": "unprocessable"})
            return
        self._send(200, verbose_payload(state.with_speaker))

    def do_GET(self):
        self.server.state.gets.append(self.path)
        payload = {"data": [{"id": "sensevoice"}]}
        if self.server.state.declares_speaker:
            payload["data"][0]["capabilities"] = {"speaker": True}
        self._send(200, payload)


@contextmanager
def running_stub(state):
    server = ThreadingHTTPServer(("127.0.0.1", 0), StubHandler)
    server.state = state
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server, f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def settings_from_env(monkeypatch, base, *, timeout=3.0):
    monkeypatch.setenv("ASR_BASE_URL", base)
    monkeypatch.setenv("ASR_API_KEY", "contract-key")
    monkeypatch.setenv("ASR_MODEL", "sensevoice")
    monkeypatch.setenv("ASR_TIMEOUT", str(timeout))
    return Settings.from_env()


def make_audio(tmp_path):
    audio = tmp_path / "normalized.wav"
    audio.write_bytes(b"RIFF" + b"\x00" * 64)
    return audio


def test_happy_path_request_fields_and_verbose_json_parsing(tmp_path, monkeypatch):
    state = StubState()
    with running_stub(state) as (_server, base):
        settings = settings_from_env(monkeypatch, base)
        client = AsrClient(settings=settings)
        outcome = client.transcribe(make_audio(tmp_path))

    assert len(state.posts) == 1
    post = state.posts[0]
    assert post["path"] == "/v1/audio/transcriptions"
    assert post["headers"]["Authorization"] == "Bearer contract-key"
    body = post["body"]
    for token in (
        b'name="model"',
        b"sensevoice",
        b'name="response_format"',
        b"verbose_json",
        b'name="spk"',
        b"true",
        b'name="file"',
        b'filename="normalized.wav"',
    ):
        assert token in body
    assert outcome.turns.turns[0].spk == "SPK0"
    assert outcome.turns.turns[0].start_ms == 16000
    assert outcome.raw["language"] == "zh"
    assert outcome.raw["duration"] == 290.0
    assert outcome.metadata["http_status"] == 200


def test_no_speaker_response_triggers_no_speaker_and_blocks_writeback(tmp_path, monkeypatch):
    state = StubState()
    state.with_speaker = False
    with running_stub(state) as (_server, base):
        settings = settings_from_env(monkeypatch, base)
        client = AsrClient(settings=settings)
        probe = probe_speaker(client, sample_path=make_audio(tmp_path))
        assert probe.available is False
        with pytest.raises(AsrNoSpeaker):
            assert_speaker_available(probe)

    store = StateStore(":memory:")
    case = store.create_case("RX-CONTRACT-1", "sha-contract-1")
    mark_transcribing(store, case.case_id)
    from pharmcounsel.asr.retry import apply_no_speaker

    apply_no_speaker(store, case.case_id)
    verdicts = store.verdicts_for(case.case_id)
    assert len(verdicts) == 7
    assert all(v["verdict"] == "unknown" for v in verdicts)
    assert store.count_writeback_requests() == 0
    store.close()


@pytest.mark.parametrize(
    "mode,expected_code,expected_retries",
    [
        ("500", "ASR_UNREACHABLE", 2),
        ("401", "ASR_AUTH_FAILED", 0),
        ("400", "ASR_BAD_RESPONSE", 0),
        ("422", "ASR_BAD_RESPONSE", 0),
    ],
)
def test_error_semantics_linkage_status_state_and_verdicts(
    tmp_path, monkeypatch, mode, expected_code, expected_retries
):
    """错误码 → 状态迁移 → 是否生成要素，三者一起断言。"""
    state = StubState()
    state.mode = mode
    with running_stub(state) as (_server, base):
        settings = settings_from_env(monkeypatch, base)
        client = AsrClient(settings=settings)
        store = StateStore(":memory:")
        case = store.create_case(f"RX-{mode}", f"sha-{mode}")
        mark_transcribing(store, case.case_id)
        queue = ManualQueue()
        result = transcribe_with_retry(client, make_audio(tmp_path), sleep=lambda _: None)
        assert result.ok is False
        assert result.audit.final_error_code == expected_code
        assert result.audit.retries == expected_retries
        apply_failure(store, case.case_id, result, queue=queue)

        assert store.get_case(case.case_id).state == "pending_transcribe"
        assert_zero_side_effects(store, case.case_id)
        assert store.count_writeback_requests() == 0
        assert len(queue.items()) == 1
        assert ERROR_SEMANTICS[expected_code]["verdicts"] is False
        store.close()


def test_timeout_semantics_linkage(tmp_path, monkeypatch):
    state = StubState()
    state.mode = "timeout"
    state.delay = 0.3
    with running_stub(state) as (_server, base):
        settings = settings_from_env(monkeypatch, base, timeout=0.05)
        client = AsrClient(settings=settings)
        store = StateStore(":memory:")
        case = store.create_case("RX-TIMEOUT", "sha-timeout")
        mark_transcribing(store, case.case_id)
        result = transcribe_with_retry(client, make_audio(tmp_path), sleep=lambda _: None)
        assert result.ok is False
        assert type(result.error) is AsrTimeout
        assert result.audit.retries == 2
        assert result.audit.http_status is None
        apply_failure(store, case.case_id, result)
        assert store.get_case(case.case_id).state == "pending_transcribe"
        assert_zero_side_effects(store, case.case_id)
        store.close()


def test_capabilities_declaration_from_stub(monkeypatch):
    state = StubState()
    state.declares_speaker = True
    with running_stub(state) as (_server, base):
        settings = settings_from_env(monkeypatch, base)
        client = AsrClient(settings=settings)
        probe = probe_speaker(client)
    assert probe.available is True
    assert probe.source == "declaration"
    assert state.gets == ["/v1/models"]


def test_docs_contract_table_and_test_double_declaration():
    text = DOCS.read_text(encoding="utf-8")
    for code in ERROR_SEMANTICS:
        assert code in text
    assert "multipart" in text
    assert "response_format" in text
    assert "Bearer $ASR_API_KEY" in text
    assert "仅作测试数据层" in text
    assert "`tests/`" in text
    assert "本轮**不实连**" in text
    assert "原生" in text and "毫秒" in text and "秒" in text


def test_default_client_path_has_no_local_stub_reference():
    """默认启动路径不得指向本地替身：真实客户端源码不含 127.0.0.1 / localhost。"""
    from pharmcounsel.asr import client as client_module

    source = Path(client_module.__file__).read_text(encoding="utf-8")
    assert "127.0.0.1" not in source
    assert "localhost" not in source
    assert "requests.Session" in source
