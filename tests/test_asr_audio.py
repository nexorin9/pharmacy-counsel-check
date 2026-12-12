"""音频规范化单测：正常路径、三类错误路径、产物与原文件分离。

ffmpeg / ffprobe 用本文件内的 fake run 替代（测试数据层），不依赖真机安装；
被测的 normalize_audio / probe_audio 是真实路径代码。
"""

from __future__ import annotations

import json
import subprocess

import pytest

from pharmcounsel.asr import audio
from pharmcounsel.errors import AsrAudioInvalid


class FakeRun:
    """可配置的 ffprobe / ffmpeg 替身。"""

    def __init__(
        self,
        *,
        source_format="wav",
        probe_returncode=0,
        streams=None,
        ffmpeg_returncode=0,
        output_rate=16000,
        output_channels=1,
    ):
        self.source_format = source_format
        self.probe_returncode = probe_returncode
        self.streams = streams
        self.ffmpeg_returncode = ffmpeg_returncode
        self.output_rate = output_rate
        self.output_channels = output_channels
        self.calls = []

    def __call__(self, cmd, **kwargs):
        self.calls.append(list(cmd))
        binary = cmd[0]
        if binary.endswith("ffprobe"):
            target = cmd[-1]
            if str(target).endswith(audio.NORMALIZED_FILENAME):
                data = {
                    "format": {"format_name": "wav", "duration": "3.0"},
                    "streams": [
                        {
                            "codec_type": "audio",
                            "codec_name": audio.TARGET_CODEC,
                            "sample_rate": str(self.output_rate),
                            "channels": str(self.output_channels),
                        }
                    ],
                }
                return subprocess.CompletedProcess(cmd, 0, json.dumps(data), "")
            if self.probe_returncode != 0:
                return subprocess.CompletedProcess(cmd, self.probe_returncode, "", "bad file")
            streams = self.streams
            if streams is None:
                streams = [
                    {
                        "codec_type": "audio",
                        "codec_name": "pcm_s16le",
                        "sample_rate": "16000",
                        "channels": "1",
                    }
                ]
            data = {
                "format": {"format_name": self.source_format, "duration": "3.0"},
                "streams": streams,
            }
            return subprocess.CompletedProcess(cmd, 0, json.dumps(data), "")
        if binary.endswith("ffmpeg"):
            if self.ffmpeg_returncode == 0:
                target = cmd[-1]
                with open(target, "wb") as handle:
                    handle.write(b"RIFF" + b"\x11" * 128)
            return subprocess.CompletedProcess(cmd, self.ffmpeg_returncode, "", "")
        raise AssertionError(f"意外的命令：{binary}")


def make_source(tmp_path, suffix=".wav"):
    source = tmp_path / f"recording{suffix}"
    source.write_bytes(b"ORIGINAL-AUDIO-BYTES")
    return source


def test_normalize_wav_produces_16k_mono_in_temp_dir(tmp_path):
    source = make_source(tmp_path)
    original = source.read_bytes()
    runner = FakeRun()
    result = audio.normalize_audio(source, run=runner, check_installed=False)

    assert result.path.name == audio.NORMALIZED_FILENAME
    assert result.path.parent != tmp_path
    assert result.path.read_bytes().startswith(b"RIFF")
    assert result.duration_s == 3.0
    assert len(result.sha256) == 64
    assert result.source_path == str(source)
    assert result.source_sha256 == audio.sha256_file(source)
    assert source.read_bytes() == original  # 原文件不动
    assert any(cmd[0].endswith("ffmpeg") for cmd in runner.calls)
    ffmpeg_cmd = next(cmd for cmd in runner.calls if cmd[0].endswith("ffmpeg"))
    assert "-ac" in ffmpeg_cmd and "1" in ffmpeg_cmd
    assert "-ar" in ffmpeg_cmd and "16000" in ffmpeg_cmd
    assert audio.TARGET_CODEC in ffmpeg_cmd


def test_ledger_fields_only_path_and_hashes(tmp_path):
    result = audio.normalize_audio(make_source(tmp_path), run=FakeRun(), check_installed=False)
    fields = result.ledger_fields()
    assert set(fields) == {
        "audio_path",
        "audio_sha256",
        "normalized_sha256",
        "duration_s",
    }
    assert "audio_bytes" not in fields


def test_probe_failure_raises_audio_invalid(tmp_path):
    with pytest.raises(AsrAudioInvalid) as exc:
        audio.normalize_audio(
            make_source(tmp_path),
            run=FakeRun(probe_returncode=1),
            check_installed=False,
        )
    assert type(exc.value).code == "ASR_AUDIO_INVALID"
    assert "探测失败" in exc.value.message


def test_corrupted_no_audio_stream_raises(tmp_path):
    with pytest.raises(AsrAudioInvalid) as exc:
        audio.normalize_audio(
            make_source(tmp_path),
            run=FakeRun(streams=[]),
            check_installed=False,
        )
    assert "探测不到音频流" in exc.value.message


def test_extension_content_mismatch_raises(tmp_path):
    with pytest.raises(AsrAudioInvalid) as exc:
        audio.normalize_audio(
            make_source(tmp_path, ".wav"),
            run=FakeRun(source_format="mp3"),
            check_installed=False,
        )
    assert "不符" in exc.value.message
    assert exc.value.context["actual_format"] == "mp3"


def test_unsupported_extension_raises(tmp_path):
    with pytest.raises(AsrAudioInvalid) as exc:
        audio.normalize_audio(
            make_source(tmp_path, ".ogg"),
            run=FakeRun(),
            check_installed=False,
        )
    assert ".ogg" in exc.value.message


def test_ffmpeg_unavailable_gives_clear_downgrade(tmp_path, monkeypatch):
    monkeypatch.setattr(audio.shutil, "which", lambda name: None)
    with pytest.raises(AsrAudioInvalid) as exc:
        audio.normalize_audio(make_source(tmp_path), run=FakeRun(), check_installed=True)
    assert "ffmpeg" in exc.value.message
    assert exc.value.context["hint"]


def test_cleanup_removes_temp_dir(tmp_path):
    result = audio.normalize_audio(make_source(tmp_path), run=FakeRun(), check_installed=False)
    temp_dir = result.path.parent
    assert temp_dir.exists()
    result.cleanup()
    assert not temp_dir.exists()


def test_supported_formats_are_wav_mp3_m4a():
    assert set(audio.SUPPORTED_EXTENSIONS) == {"wav", "mp3", "m4a"}
