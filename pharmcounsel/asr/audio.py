"""音频规范化：ffmpeg 转 16k 单声道 s16le。

复刻 :mod:`github_ref` 中源服务的规范化路径（ffmpeg 转 16k 单声道），
但把「失败即显式报错」做成硬纪律：探测失败、文件损坏、扩展名与内容
不符三条路径统一报 :class:`~pharmcounsel.errors.AsrAudioInvalid`。

产物写到临时目录，转写后清理；原文件不动。台账与导出包只保留
``source_path`` / ``source_sha256`` 与产物 sha256，不复制音频本体。

``subprocess.run`` 与 ``shutil.which`` 都在模块层引用，测试可 monkeypatch
成 fake probe，无需真装 ffmpeg；但生产路径是完整的 ffmpeg 调用。
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from ..errors import AsrAudioInvalid

#: 支持的投递格式与规范化目标参数
SUPPORTED_EXTENSIONS = ("wav", "mp3", "m4a")
TARGET_SAMPLE_RATE = 16000
TARGET_CHANNELS = 1
TARGET_CODEC = "pcm_s16le"
NORMALIZED_FILENAME = "normalized.wav"

#: ffprobe 的 format_name 与扩展名的对应关系（容器家族）
_FORMAT_HINTS: dict[str, tuple[str, ...]] = {
    "wav": ("wav",),
    "mp3": ("mp3",),
    "m4a": ("mov,mp4,m4a", "mp4", "m4a", "aac"),
}

_FFPROBE_ENTRY = (
    "format=format_name,duration:stream=codec_name,sample_rate,channels"
)


def sha256_file(path: str | Path) -> str:
    """流式 sha256，与客户端产物指纹算法一致。"""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass
class NormalizedAudio:
    """规范化产物：只留路径与指纹，原文件不复制进台账。"""

    path: Path
    sha256: str
    source_path: str
    source_sha256: str
    duration_s: Optional[float] = None
    work_dir: Optional[Path] = None

    def cleanup(self) -> None:
        """删除临时目录；重复调用安全。"""
        if self.work_dir is None:
            return
        target = Path(self.work_dir)
        if target.exists():
            for child in sorted(target.iterdir(), reverse=True):
                if child.is_file():
                    child.unlink()
            try:
                target.rmdir()
            except OSError:
                pass
        self.work_dir = None

    def ledger_fields(self) -> dict:
        """允许进要素台账/导出包的字段：只有路径与 sha256。"""
        return {
            "audio_path": self.source_path,
            "audio_sha256": self.source_sha256,
            "normalized_sha256": self.sha256,
            "duration_s": self.duration_s,
        }


def ffmpeg_available(
    ffmpeg_bin: str = "ffmpeg", ffprobe_bin: str = "ffprobe"
) -> bool:
    """探测本机是否装了 ffmpeg / ffprobe。"""
    return (
        shutil.which(ffmpeg_bin) is not None
        and shutil.which(ffprobe_bin) is not None
    )


def probe_audio(
    path: str | Path,
    *,
    ffprobe_bin: str = "ffprobe",
    run: object = None,
) -> Dict[str, object]:
    """用 ffprobe 探测音频流与实际容器格式。

    ``run`` 可注入（默认 ``subprocess.run``），测试用 fake probe 覆盖，
    不依赖真实 ffmpeg 安装；生产路径使用真实 subprocess 调用。
    """
    runner = run if run is not None else subprocess.run
    target = Path(path)
    cmd = [
        ffprobe_bin,
        "-v",
        "error",
        "-show_entries",
        "format=format_name,duration:stream=codec_name,sample_rate,channels",
        "-of",
        "json",
        str(target),
    ]
    try:
        proc = runner(cmd, capture_output=True, text=True)  # type: ignore[operator]
    except OSError as exc:
        raise AsrAudioInvalid(
            f"ffprobe 探测失败：{exc}", path=str(target)
        ) from exc
    if getattr(proc, "returncode", 1) != 0:
        raise AsrAudioInvalid(
            "ffprobe 探测失败：文件损坏或不是音频",
            path=str(target),
            stderr=str(getattr(proc, "stderr", "")),
        )
    try:
        data = json.loads(getattr(proc, "stdout", "") or "{}")
    except (ValueError, TypeError) as exc:
        raise AsrAudioInvalid(
            "ffprobe 输出不是合法 JSON", path=str(target)
        ) from exc
    if not isinstance(data, dict):
        raise AsrAudioInvalid("ffprobe 输出结构异常", path=str(target))

    streams = data.get("streams") or []
    audio_streams = [
        s for s in streams if isinstance(s, dict) and s.get("codec_type", "audio") == "audio"
    ]
    if not audio_streams:
        # ffprobe 未显式给 codec_type 时，只要有 stream 就按音频算（测试替身常见）。
        audio_streams = [s for s in streams if isinstance(s, dict)]
    if not audio_streams:
        raise AsrAudioInvalid("探测不到音频流", path=str(target))

    stream = audio_streams[0]
    fmt = data.get("format") or {}
    duration_raw = fmt.get("duration") or stream.get("duration")
    try:
        duration_s = float(duration_raw) if duration_raw not in (None, "") else None
    except (TypeError, ValueError):
        duration_s = None
    try:
        sample_rate = int(stream.get("sample_rate") or 0)
    except (TypeError, ValueError):
        sample_rate = 0
    try:
        channels = int(stream.get("channels") or 0)
    except (TypeError, ValueError):
        channels = 0
    return {
        "format_name": str(fmt.get("format_name") or ""),
        "codec_name": str(stream.get("codec_name") or ""),
        "duration_s": duration_s,
        "sample_rate": sample_rate,
        "channels": channels,
    }


def _extension_matches(extension: str, format_name: str) -> bool:
    """校验扩展名与实际容器一致，避免「.wav 里装 mp3」静默通过。"""
    hints = _FORMAT_HINTS.get(extension, ())
    lowered = format_name.lower()
    return any(hint in lowered for hint in hints)


def normalize_audio(
    path: str | Path,
    *,
    work_dir: Optional[str | Path] = None,
    ffmpeg_bin: str = "ffmpeg",
    ffprobe_bin: str = "ffprobe",
    run: object = None,
    check_installed: bool = True,
) -> NormalizedAudio:
    """把投递录音规范化为 16k 单声道 s16le 的 wav 文件。

    支持 wav / mp3 / m4a。产物落到独立临时目录（``work_dir`` 可指定父目录），
    原文件保持不动。任何一步失败都报 :class:`AsrAudioInvalid`，不返回半成品。
    """
    runner = run if run is not None else subprocess.run
    source = Path(path)
    extension = source.suffix.lower().lstrip(".")
    if extension not in SUPPORTED_EXTENSIONS:
        raise AsrAudioInvalid(
            f"不支持的音频扩展名 .{extension}，仅支持 {'/'.join(SUPPORTED_EXTENSIONS)}",
            path=str(source),
            extension=extension,
        )
    if not source.is_file():
        raise AsrAudioInvalid("待规范化音频不存在", path=str(source))
    if check_installed and (
        shutil.which(ffmpeg_bin) is None or shutil.which(ffprobe_bin) is None
    ):
        raise AsrAudioInvalid(
            "ffmpeg / ffprobe 不可用：请在工位机安装 ffmpeg 后再转写",
            path=str(source),
            hint="安装 ffmpeg 并确认在 PATH 中",
        )

    info = probe_audio(source, ffprobe_bin=ffprobe_bin, run=runner)
    if not _extension_matches(extension, info["format_name"]):
        raise AsrAudioInvalid(
            f"扩展名 .{extension} 与文件内容（{info['format_name']}）不符",
            path=str(source),
            extension=extension,
            actual_format=info["format_name"],
        )

    source_sha = sha256_file(source)
    temp_root = (
        Path(work_dir) if work_dir is not None else Path(tempfile.mkdtemp(prefix="pharm-asr-"))
    )
    if work_dir is not None:
        temp_root.mkdir(parents=True, exist_ok=True)
    else:
        # mkdtemp 已建目录；避免重复 mkdir 报错。
        pass
    output = temp_root / NORMALIZED_FILENAME
    cmd = [
        ffmpeg_bin,
        "-nostdin",
        "-y",
        "-i",
        str(source),
        "-ac",
        str(TARGET_CHANNELS),
        "-ar",
        str(TARGET_SAMPLE_RATE),
        "-c:a",
        TARGET_CODEC,
        str(output),
    ]
    try:
        proc = runner(cmd, capture_output=True, text=True)  # type: ignore[operator]
    except OSError as exc:
        raise AsrAudioInvalid(
            f"ffmpeg 规范化失败：{exc}", path=str(source)
        ) from exc
    if getattr(proc, "returncode", 1) != 0 or not output.is_file() or output.stat().st_size == 0:
        raise AsrAudioInvalid(
            "ffmpeg 规范化失败或产物为空",
            path=str(source),
            stderr=str(getattr(proc, "stderr", "")),
        )

    out_info = probe_audio(output, ffprobe_bin=ffprobe_bin, run=runner)
    if out_info["sample_rate"] != TARGET_SAMPLE_RATE or out_info["channels"] != TARGET_CHANNELS:
        raise AsrAudioInvalid(
            "规范化产物不是 16k 单声道",
            path=str(source),
            sample_rate=out_info["sample_rate"],
            channels=out_info["channels"],
        )

    return NormalizedAudio(
        path=output,
        sha256=sha256_file(output),
        source_path=str(source),
        source_sha256=source_sha,
        duration_s=info["duration_s"],
        work_dir=temp_root,
    )


__all__ = [
    "SUPPORTED_EXTENSIONS",
    "TARGET_SAMPLE_RATE",
    "TARGET_CHANNELS",
    "TARGET_CODEC",
    "NORMALIZED_FILENAME",
    "NormalizedAudio",
    "sha256_file",
    "ffmpeg_available",
    "probe_audio",
    "normalize_audio",
]
