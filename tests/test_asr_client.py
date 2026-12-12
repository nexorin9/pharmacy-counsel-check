"""ASR 出站客户端单测：字段拼装 / bearer 头 / 错误码映射 / 缺配置。

fake session 只在本文件（测试数据层）出现；被测代码是真实发送路径。
"""

from __future__ import annotations

import json

import pytest
import requests

from pharmcounsel.asr.client import (
    CAPABILITIES_PATH,
    MULTIPART_FILE_FIELD,
    REQUEST_DATA_FIELDS,
    RESPONSE_FORMAT,
    SPK_FLAG,
    TRANSCRIPTIONS_PATH,
    AsrClient,
    build_request,
    read_capabilities,
    transcribe,
)
from pharmcounsel.config import Settings
from pharmcounsel.errors import (
    AsrAuthFailed,
    AsrBadResponse,
    AsrTimeout,
    AsrUnreachable,
    ConfigMissing,
)


def make_settings(**overrides):
    values = dict(
        asr_base_url="http://asr.test",
        asr_api_key="test-key",
        asr_model="sensevoice",
        asr_timeout=7.0,
    )
    values.update(overrides)
    return Settings(**values)


def make_audio(tmp_path):
    audio = tmp_path / "normalized.wav"
    audio.write_bytes(b"RIFF" + b"\x00" * 60)
    return audio


def verbose_payload(with_speaker=True):
    segment = {
        "id": 0,
        "start": 16.0,
        "end": 23.5,
        "text": "您好，这是阿莫西林胶囊。",
    }
    if with_speaker:
        segment["speaker"] = "SPK0"
    return {
        "task": "transcribe",
        "language": "zh",
        "duration": 290.0,
        "text": "您好，这是阿莫西林胶囊。",
        "segments": [segment],
    }


class FakeResponse:
    def __init__(self, status_code, payload=None, json_error=None):
        self.status_code = status_code
        self._payload = payload
        self._json_error = json_error

    def json(self):
        if self._json_error is not None:
            raise self._json_error
        return self._payload


class FakeSession:
    def __init__(self, response=None, post_error=None, capabilities=None):
        self.response = response
        self.post_error = post_error
        self.capabilities = capabilities
        self.post_calls = []
        self.get_calls = []
        self.closed = False

    def post(self, url, **kwargs):
        self.post_calls.append((url, kwargs))
        if self.post_error is not None:
            raise self.post_error
        return self.response

    def get(self, url, **kwargs):
        self.get_calls.append((url, kwargs))
        return FakeResponse(200, self.capabilities)

    def close(self):
        self.closed = True


def test_build_request_fields_exact(tmp_path):
    settings = make_settings()
    spec = build_request(settings, make_audio(tmp_path))
    assert spec.endpoint == "http://asr.test" + TRANSCRIPTIONS_PATH
    assert spec.field_names() == tuple(sorted(REQUEST_DATA_FIELDS))
    assert spec.data == {
        "model": "sensevoice",
        "response_format": RESPONSE_FORMAT,
        "spk": SPK_FLAG,
    }
    assert set(spec.files) == {MULTIPART_FILE_FIELD}
    assert spec.files[MULTIPART_FILE_FIELD][0] == "normalized.wav"
    assert spec.headers == {"Authorization": "Bearer test-key"}
    assert spec.timeout == 7.0
    assert len(spec.audio_sha256) == 64


def test_build_request_trailing_slash_normalized(tmp_path):
    spec = build_request(make_settings(asr_base_url="http://asr.test/"), make_audio(tmp_path))
    assert spec.endpoint == "http://asr.test/v1/audio/transcriptions"


def test_build_request_missing_config_reports_env_names(tmp_path):
    settings = make_settings(asr_base_url="", asr_api_key="")
    with pytest.raises(ConfigMissing) as exc:
        build_request(settings, make_audio(tmp_path))
    assert "ASR_BASE_URL" in exc.value.message
    assert "ASR_API_KEY" in exc.value.message


def test_transcribe_sends_real_field_shape_and_parses_verbose_json(tmp_path):
    session = FakeSession(response=FakeResponse(200, verbose_payload()))
    outcome = transcribe(make_audio(tmp_path), settings=make_settings(), session=session)

    url, kwargs = session.post_calls[0]
    assert url == "http://asr.test/v1/audio/transcriptions"
    assert kwargs["headers"] == {"Authorization": "Bearer test-key"}
    assert kwargs["data"]["response_format"] == "verbose_json"
    assert kwargs["data"]["spk"] == "true"
    assert "file" in kwargs["files"]
    assert kwargs["timeout"] == 7.0

    assert [t.spk for t in outcome.turns.turns] == ["SPK0"]
    assert outcome.turns.turns[0].start_ms == 16000
    assert outcome.turns.turns[0].end_ms == 23500
    assert outcome.turns.turns[0].text == "您好，这是阿莫西林胶囊。"
    assert outcome.turns.time_unit == "s"
    assert outcome.metadata["http_status"] == 200
    assert outcome.metadata["endpoint"] == url
    assert outcome.metadata["retries"] == 0


@pytest.mark.parametrize(
    "status,expected",
    [
        (400, AsrBadResponse),
        (422, AsrBadResponse),
        (401, AsrAuthFailed),
        (500, AsrUnreachable),
        (503, AsrUnreachable),
    ],
)
def test_error_code_mapping(tmp_path, status, expected):
    session = FakeSession(response=FakeResponse(status, {"message": "err"}))
    with pytest.raises(expected) as exc:
        transcribe(make_audio(tmp_path), settings=make_settings(), session=session)
    assert type(exc.value).code in (
        "ASR_BAD_RESPONSE",
        "ASR_AUTH_FAILED",
        "ASR_UNREACHABLE",
    )
    assert exc.value.context["http_status"] == status
    assert exc.value.context["endpoint"].endswith(TRANSCRIPTIONS_PATH)


def test_connection_failure_maps_unreachable(tmp_path):
    session = FakeSession(post_error=requests.exceptions.ConnectionError("no route"))
    with pytest.raises(AsrUnreachable) as exc:
        transcribe(make_audio(tmp_path), settings=make_settings(), session=session)
    assert type(exc.value).code == "ASR_UNREACHABLE"
    assert exc.value.context["http_status"] is None


def test_read_timeout_maps_timeout(tmp_path):
    session = FakeSession(post_error=requests.exceptions.ReadTimeout("slow"))
    with pytest.raises(AsrTimeout) as exc:
        transcribe(make_audio(tmp_path), settings=make_settings(), session=session)
    assert type(exc.value).code == "ASR_TIMEOUT"
    assert exc.value.context["timeout_s"] == 7.0


def test_invalid_json_maps_bad_response(tmp_path):
    session = FakeSession(
        response=FakeResponse(200, json_error=ValueError("not json"))
    )
    with pytest.raises(AsrBadResponse) as exc:
        transcribe(make_audio(tmp_path), settings=make_settings(), session=session)
    assert "合法 JSON" in exc.value.message


def test_bad_segments_shape_maps_bad_response(tmp_path):
    session = FakeSession(response=FakeResponse(200, {"segments": "not-a-list"}))
    with pytest.raises(AsrBadResponse):
        transcribe(make_audio(tmp_path), settings=make_settings(), session=session)


def test_hotwords_never_enter_openai_request(tmp_path):
    from pharmcounsel.asr.hotwords import (
        HotwordConfig,
        assert_openai_request_has_no_hotwords,
        native_hotword_params,
    )

    spec = build_request(make_settings(), make_audio(tmp_path))
    assert_openai_request_has_no_hotwords(spec.data)
    assert "hotwords" not in spec.data and "hotword" not in spec.data
    # 即使开启热词档，原生端点才有参数，OpenAI 请求体不变。
    words = ["阿莫西林", "YP0001"]
    assert native_hotword_params(words) == {"hotword": "阿莫西林 YP0001"}
    assert set(spec.data) == set(REQUEST_DATA_FIELDS)
    assert HotwordConfig().enabled is False


def test_read_capabilities_get(tmp_path):
    session = FakeSession(capabilities={"data": [{"id": "sensevoice"}]})
    payload = read_capabilities(settings=make_settings(), session=session)
    assert payload is not None
    url, _ = session.get_calls[0]
    assert url == "http://asr.test" + CAPABILITIES_PATH


def test_read_capabilities_unavailable_returns_none(tmp_path):
    session = FakeSession(post_error=requests.exceptions.ConnectionError("down"))
    session.get = lambda *a, **k: (_ for _ in ()).throw(
        requests.exceptions.ConnectionError("down")
    )
    assert read_capabilities(settings=make_settings(), session=session) is None


def test_asr_client_class_uses_injected_session(tmp_path):
    session = FakeSession(response=FakeResponse(200, verbose_payload()))
    client = AsrClient(settings=make_settings(), session=session)
    outcome = client.transcribe(make_audio(tmp_path))
    assert outcome.turns.turns[0].spk == "SPK0"
    assert len(session.post_calls) == 1
